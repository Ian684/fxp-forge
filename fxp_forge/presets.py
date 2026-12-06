"""Built-in math/NN activation samplers and JSON/CSV vector loaders."""

from __future__ import annotations

import json
import math
from pathlib import Path

from .quant import FormatError

VALID_PRESETS = ("sin", "cos", "sigmoid", "tanh", "gelu", "exp")


def sample_preset(name: str, samples: int = 64) -> tuple[list[float], str]:
    """Sample a built-in function over its standard FPGA LUT domain."""
    if samples < 2:
        raise FormatError("samples must be >= 2")
    key = name.strip().lower()
    if key not in VALID_PRESETS:
        raise FormatError(f"Unknown preset {name!r}; expected one of {VALID_PRESETS}")

    vals: list[float] = []
    if key in ("sin", "cos"):
        fn = math.sin if key == "sin" else math.cos
        for i in range(samples):
            vals.append(fn(2.0 * math.pi * i / samples))
        return vals, f"{key}(2*pi*i/{samples})"

    # Activation / exponential presets over [-4.0, 4.0]
    for i in range(samples):
        x = -4.0 + (8.0 * i) / (samples - 1)
        if key == "sigmoid":
            vals.append(1.0 / (1.0 + math.exp(-x)))
        elif key == "tanh":
            vals.append(math.tanh(x))
        elif key == "gelu":
            vals.append(0.5 * x * (1.0 + math.erf(x / math.sqrt(2.0))))
        elif key == "exp":
            vals.append(math.exp(x))
    return vals, f"{key}(x) over [-4, 4]"


def load_values_file(path: Path) -> tuple[list[float], str]:
    """Load float coefficients from a JSON list/object or CSV/text file."""
    if not path.exists():
        raise FormatError(f"Input file not found: {path}")
    text = path.read_text(encoding="utf-8")

    if path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise FormatError(f"Invalid JSON {path}: {exc}") from exc
        if isinstance(data, dict):
            data = data.get("values") or data.get("coefficients") or data.get("taps")
        if not isinstance(data, list) or not data:
            raise FormatError(f"JSON {path} must be a non-empty list or contain 'values'")
        try:
            return [float(v) for v in data], path.name
        except (TypeError, ValueError) as exc:
            raise FormatError(f"Non-numeric value in {path}: {exc}") from exc

    # CSV or whitespace/newline separated floats
    vals: list[float] = []
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        for token in line.replace(",", " ").split():
            try:
                vals.append(float(token))
            except ValueError as exc:
                raise FormatError(f"Non-numeric token {token!r} in {path}") from exc
    if not vals:
        raise FormatError(f"No numeric values found in {path}")
    return vals, path.name
