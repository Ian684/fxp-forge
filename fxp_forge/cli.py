"""Command-line interface for fxp-forge."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Sequence

from .gen import write_targets
from .presets import VALID_PRESETS, load_values_file, sample_preset
from .quant import (
    FormatError,
    QuantReport,
    analyze_quantization,
    parse_qformat,
    sweep_widths,
)


def _load_inputs(preset: str | None, input_path: Path | None, samples: int) -> tuple[list[float], str]:
    if preset and input_path:
        raise FormatError("Specify either --preset or --input, not both")
    if preset:
        return sample_preset(preset, samples=samples)
    if input_path:
        return load_values_file(input_path)
    raise FormatError("Either --preset or --input is required")


def _fmt_sqnr(sqnr: float) -> str:
    return "inf" if math.isinf(sqnr) else f"{sqnr:.2f} dB"


def _render_analyze(rep: QuantReport, source_label: str, fmt: str) -> str:
    if fmt == "json":
        return json.dumps(
            {
                "source": source_label,
                "format": rep.qfmt.label,
                "total_bits": rep.qfmt.total_bits,
                "rounding": rep.rounding,
                "samples": len(rep.samples),
                "range": [rep.qfmt.real_min, rep.qfmt.real_max],
                "sqnr_db": None if math.isinf(rep.sqnr_db) else round(rep.sqnr_db, 4),
                "mse": rep.mse,
                "max_abs_error": rep.max_abs_error,
                "saturations": rep.saturations,
            },
            indent=2,
        )

    status = "CLEAN" if rep.saturations == 0 else f"OVERFLOW ({rep.saturations} saturated)"
    lines = [
        f"FXP Analyze [{rep.qfmt.label} | {rep.qfmt.total_bits}-bit | {rep.rounding}] — Status: {status}",
        f"Source: {source_label} ({len(rep.samples)} samples) | Range: [{rep.qfmt.real_min:.6g}, {rep.qfmt.real_max:.6g}]",
        f"Metrics: SQNR={_fmt_sqnr(rep.sqnr_db)} | MSE={rep.mse:.3e} | MaxErr={rep.max_abs_error:.3e} | Saturations={rep.saturations}",
        "",
        f"  {'IDX':>3}  {'FLOAT':>11}  {'QUANTIZED':>11}  {'HEX':>10}  {'ERROR':>11}",
        "  " + "-" * 54,
    ]
    for s in rep.samples[:6]:
        sat = " *" if s.saturated else ""
        lines.append(
            f"  {s.index:>3}  {s.original:>+11.6f}  {s.quantized:>+11.6f}  "
            f"0x{s.hex_word:<8}  {s.error:>+11.2e}{sat}"
        )
    if len(rep.samples) > 6:
        lines.append(f"  ... ({len(rep.samples) - 6} more samples)")
    return "\n".join(lines)


def _render_sweep(
    reports: list[QuantReport],
    rec: QuantReport | None,
    source_label: str,
    min_sqnr: float,
    fmt: str,
) -> str:
    if fmt == "json":
        return json.dumps(
            {
                "source": source_label,
                "min_sqnr_db": min_sqnr,
                "recommended": rec.qfmt.label if rec else None,
                "results": [
                    {
                        "format": r.qfmt.label,
                        "total_bits": r.qfmt.total_bits,
                        "sqnr_db": None if math.isinf(r.sqnr_db) else round(r.sqnr_db, 2),
                        "max_abs_error": r.max_abs_error,
                        "saturations": r.saturations,
                    }
                    for r in reports
                ],
            },
            indent=2,
        )

    rec_str = f"{rec.qfmt.label} ({rec.qfmt.total_bits}-bit, {_fmt_sqnr(rec.sqnr_db)})" if rec else "NONE MET TARGET"
    lines = [
        f"FXP Width Sweep [{source_label}] — Target SQNR >= {min_sqnr:.1f} dB | Recommended: {rec_str}",
        "",
        f"  {'FORMAT':<8}  {'BITS':>4}  {'SQNR':>10}  {'MAX_ERR':>11}  {'SAT':>4}  {'PASS'}",
        "  " + "-" * 52,
    ]
    for r in reports:
        ok = "YES" if (r.saturations == 0 and r.sqnr_db >= min_sqnr) else "no"
        mark = " <-" if rec is not None and r.qfmt == rec.qfmt else ""
        lines.append(
            f"  {r.qfmt.label:<8}  {r.qfmt.total_bits:>4}  {_fmt_sqnr(r.sqnr_db):>10}  "
            f"{r.max_abs_error:>11.3e}  {r.saturations:>4}  {ok}{mark}"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fxp-forge",
        description="Fixed-point Qm.n quantization analyzer, bit-width sweeper, and Verilog LUT generator.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_source_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--preset", choices=VALID_PRESETS, default=None, help="Built-in math/NN curve")
        p.add_argument("--input", type=Path, default=None, help="JSON or CSV float coefficient file")
        p.add_argument("--samples", type=int, default=64, help="Sample count for --preset (default: 64)")
        p.add_argument("--rounding", choices=("round", "trunc"), default="round")

    p_ana = sub.add_parser("analyze", help="Analyze quantization error for a Qm.n format")
    add_source_args(p_ana)
    p_ana.add_argument("--qfmt", required=True, help="Fixed-point format, e.g. SQ1.14 or UQ0.8")
    p_ana.add_argument("--format", dest="fmt", choices=("text", "json"), default="text")
    p_ana.add_argument("--strict", action="store_true", help="Exit 1 if any saturation occurs")

    p_swp = sub.add_parser("sweep", help="Find minimum bit-width meeting target SQNR")
    add_source_args(p_swp)
    p_swp.add_argument("--unsigned", action="store_true", help="Prefer unsigned UQm.n if values >= 0")
    p_swp.add_argument("--min-bits", type=int, default=6)
    p_swp.add_argument("--max-bits", type=int, default=18)
    p_swp.add_argument("--min-sqnr", type=float, default=40.0, help="Target SQNR in dB (default: 40)")
    p_swp.add_argument("--format", dest="fmt", choices=("text", "json"), default="text")
    p_swp.add_argument("--strict", action="store_true", help="Exit 1 if no width meets target")

    p_gen = sub.add_parser("gen", help="Generate .mem, Verilog LUT, and C header")
    add_source_args(p_gen)
    p_gen.add_argument("--qfmt", required=True, help="Fixed-point format, e.g. SQ1.14")
    p_gen.add_argument("--name", default="fxp", help="Output module/table base name (default: fxp)")
    p_gen.add_argument("-o", "--out-dir", type=Path, default=Path("build"))
    p_gen.add_argument("--comb", action="store_true", help="Emit combinational instead of registered LUT")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        values, label = _load_inputs(args.preset, args.input, args.samples)
        if args.command == "analyze":
            qfmt = parse_qformat(args.qfmt)
            rep = analyze_quantization(values, qfmt, rounding=args.rounding)
            print(_render_analyze(rep, label, fmt=args.fmt))
            if args.strict and rep.saturations > 0:
                return 1
            return 0

        if args.command == "sweep":
            reports, rec = sweep_widths(
                values,
                signed=not args.unsigned,
                min_bits=args.min_bits,
                max_bits=args.max_bits,
                min_sqnr=args.min_sqnr,
                rounding=args.rounding,
            )
            print(_render_sweep(reports, rec, label, args.min_sqnr, fmt=args.fmt))
            if args.strict and rec is None:
                return 1
            return 0

        if args.command == "gen":
            qfmt = parse_qformat(args.qfmt)
            rep = analyze_quantization(values, qfmt, rounding=args.rounding)
            written = write_targets(
                rep,
                name=args.name,
                out_dir=args.out_dir,
                label=label,
                registered=not args.comb,
            )
            for path in written:
                print(f"Generated: {path}")
            return 0
    except FormatError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0
