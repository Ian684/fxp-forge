"""Fixed-point Qm.n format parser, quantizer, error metrics, and bit-width sweeper."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

_QFMT_RE = re.compile(r"^\s*([SUsu])?[Qq](\d+)\.(\d+)\s*$")


class FormatError(ValueError):
    """Raised on invalid Qm.n specification or input values."""


@dataclass(frozen=True)
class QFormat:
    signed: bool
    int_bits: int
    frac_bits: int

    @property
    def total_bits(self) -> int:
        return (1 if self.signed else 0) + self.int_bits + self.frac_bits

    @property
    def raw_min(self) -> int:
        if self.signed:
            return -(1 << (self.total_bits - 1))
        return 0

    @property
    def raw_max(self) -> int:
        if self.signed:
            return (1 << (self.total_bits - 1)) - 1
        return (1 << self.total_bits) - 1

    @property
    def real_min(self) -> float:
        return self.raw_min / (1 << self.frac_bits)

    @property
    def real_max(self) -> float:
        return self.raw_max / (1 << self.frac_bits)

    @property
    def lsb_step(self) -> float:
        return 1.0 / (1 << self.frac_bits)

    @property
    def label(self) -> str:
        prefix = "SQ" if self.signed else "UQ"
        return f"{prefix}{self.int_bits}.{self.frac_bits}"


@dataclass(frozen=True)
class QuantSample:
    index: int
    original: float
    quantized: float
    raw_int: int
    hex_word: str
    error: float
    saturated: bool


@dataclass(frozen=True)
class QuantReport:
    qfmt: QFormat
    rounding: str
    samples: tuple[QuantSample, ...]
    mse: float
    rmse: float
    max_abs_error: float
    sqnr_db: float
    saturations: int


def parse_qformat(spec: str) -> QFormat:
    """Parse strings like 'SQ1.14', 'UQ0.8', or 'Q1.14' (defaults to signed)."""
    m = _QFMT_RE.match(spec)
    if not m:
        raise FormatError(f"Invalid Qm.n format {spec!r}; expected e.g. 'SQ1.14' or 'UQ0.8'")
    sign_ch = (m.group(1) or "S").upper()
    signed = sign_ch == "S"
    int_bits = int(m.group(2))
    frac_bits = int(m.group(3))
    qfmt = QFormat(signed=signed, int_bits=int_bits, frac_bits=frac_bits)
    if qfmt.total_bits < 2 or qfmt.total_bits > 32:
        raise FormatError(f"Total bit-width must be in [2, 32], got {qfmt.total_bits} for {spec!r}")
    return qfmt


def _round_hw(val: float, rounding: str) -> int:
    if rounding == "round":
        return int(math.floor(val + 0.5)) if val >= 0.0 else int(math.ceil(val - 0.5))
    if rounding == "trunc":
        return int(math.floor(val))
    raise FormatError(f"Unsupported rounding {rounding!r}; expected 'round' or 'trunc'")


def analyze_quantization(
    values: list[float],
    qfmt: QFormat,
    rounding: str = "round",
) -> QuantReport:
    """Quantize a sequence of floats and compute SQNR, MSE, max error, and saturations."""
    if not values:
        raise FormatError("Input sample list is empty")

    scale = 1 << qfmt.frac_bits
    mask = (1 << qfmt.total_bits) - 1
    hex_digits = (qfmt.total_bits + 3) // 4

    samples: list[QuantSample] = []
    sq_err_sum = 0.0
    sq_sig_sum = 0.0
    max_abs_err = 0.0
    saturations = 0

    for idx, val in enumerate(values):
        if not math.isfinite(val):
            raise FormatError(f"Sample[{idx}] is not finite: {val!r}")
        raw = _round_hw(val * scale, rounding)
        saturated = False
        if raw < qfmt.raw_min:
            raw = qfmt.raw_min
            saturated = True
        elif raw > qfmt.raw_max:
            raw = qfmt.raw_max
            saturated = True
        if saturated:
            saturations += 1

        quantized = raw / scale
        err = quantized - val
        abs_err = abs(err)
        sq_err_sum += err * err
        sq_sig_sum += val * val
        if abs_err > max_abs_err:
            max_abs_err = abs_err

        hex_word = f"{raw & mask:0{hex_digits}X}"
        samples.append(
            QuantSample(
                index=idx,
                original=val,
                quantized=quantized,
                raw_int=raw,
                hex_word=hex_word,
                error=err,
                saturated=saturated,
            )
        )

    n = len(values)
    mse = sq_err_sum / n
    rmse = math.sqrt(mse)
    if mse == 0.0:
        sqnr_db = float("inf")
    elif sq_sig_sum == 0.0:
        sqnr_db = 0.0
    else:
        sqnr_db = 10.0 * math.log10((sq_sig_sum / n) / mse)

    return QuantReport(
        qfmt=qfmt,
        rounding=rounding,
        samples=tuple(samples),
        mse=mse,
        rmse=rmse,
        max_abs_error=max_abs_err,
        sqnr_db=sqnr_db,
        saturations=saturations,
    )


def min_int_bits_for_values(values: list[float], signed: bool) -> int:
    """Determine minimum integer bits needed to avoid overflow (with small rounding margin)."""
    if not signed and min(values) < 0.0:
        raise FormatError("Unsigned format cannot represent negative input values without saturation")

    max_pos = max((v for v in values if v >= 0.0), default=0.0)
    max_neg_mag = max((-v for v in values if v < 0.0), default=0.0)

    for int_bits in range(0, 24):
        # Upper limit for positive numbers is ~ 2**int_bits - lsb; require strict < 2**int_bits
        # and negative magnitude <= 2**int_bits (for signed 2's complement)
        pos_limit = float(1 << int_bits)
        if max_pos < pos_limit and max_neg_mag <= pos_limit:
            return int_bits
    return 24


def sweep_widths(
    values: list[float],
    signed: bool = True,
    min_bits: int = 6,
    max_bits: int = 18,
    min_sqnr: float = 40.0,
    rounding: str = "round",
) -> tuple[list[QuantReport], QuantReport | None]:
    """Sweep total bit-widths and return (all_reports, smallest_meeting_target)."""
    if not signed and min(values) < 0.0:
        signed = True

    int_bits = min_int_bits_for_values(values, signed=signed)
    reports: list[QuantReport] = []
    recommended: QuantReport | None = None

    for total_bits in range(min_bits, max_bits + 1):
        frac_bits = total_bits - (1 if signed else 0) - int_bits
        if frac_bits < 0:
            continue
        qfmt = QFormat(signed=signed, int_bits=int_bits, frac_bits=frac_bits)
        rep = analyze_quantization(values, qfmt, rounding=rounding)
        # If edge sample barely saturated (e.g. +1.0 in SQ0.n), retry with int_bits + 1
        if rep.saturations > 0 and frac_bits >= 1:
            qfmt = QFormat(signed=signed, int_bits=int_bits + 1, frac_bits=frac_bits - 1)
            rep = analyze_quantization(values, qfmt, rounding=rounding)
        reports.append(rep)
        if recommended is None and rep.saturations == 0 and rep.sqnr_db >= min_sqnr:
            recommended = rep

    return reports, recommended
