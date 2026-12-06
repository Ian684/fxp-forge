<!-- banner:start -->
<p align="center"><img src="docs/images/banner.png" alt="fxp-forge" width="100%"></p>
<!-- banner:end -->

# fxp-forge

`fxp-forge` is a zero-dependency Python CLI for FPGA fixed-point (`Qm.n`) engineering. It analyzes quantization error (SQNR, MSE, max error, overflow saturations), sweeps bit-widths to find the smallest DSP/BRAM-friendly format meeting your accuracy target, and generates synchronized `$readmemh` ROM files, synthesizable Verilog-2001 LUT modules, and C99 headers.

## At a glance

![fxp-forge terminal demo](docs/images/demo.gif)

### Quick start

```sh
git clone https://github.com/Ian684/fxp-forge.git
cd fxp-forge

# 1. Sweep bit-widths to find the smallest format meeting 45 dB SQNR
python -m fxp_forge sweep --preset sin --samples 64 --min-sqnr 45

# 2. Analyze FIR filter coefficients in SQ0.15 (--strict fails on saturation)
python -m fxp_forge analyze --input examples/fir_lowpass.json --qfmt SQ0.15 --strict

# 3. Generate .mem ROM, synthesizable Verilog LUT, and C99 header
python -m fxp_forge gen --input examples/fir_lowpass.json --qfmt SQ0.15 --name fir -o build
```

## Features

- **`SQm.n` / `UQm.n` Quantization Analyzer (`analyze`)**
  - Supports signed (`SQm.n`) and unsigned (`UQm.n`) formats up to 32 bits, with hardware `round` (half away from zero) or `trunc` modes.
  - Reports **SQNR (dB)**, **MSE**, **Max Absolute Error**, and **Saturation** counts.
- **Automatic Bit-Width Sweeper (`sweep`)**
  - Sweeps `6..18` bits (configurable) and recommends the smallest format with zero saturations meeting `--min-sqnr`.
- **Built-in Curves & Custom Vectors**
  - Presets: `sin`, `cos`, `sigmoid`, `tanh`, `gelu`, `exp`, plus `.json` / `.csv` float coefficient loaders.
- **Multi-Target Hardware Output (`gen`)**
  - `<name>_rom.mem` (`$readmemh` two's-complement hex words)
  - `<name>_lut.v` (registered or `--comb` Verilog-2001 LUT module)
  - `<name>_fxp.h` (C99 header with scale shift and coefficient array)

## Development

Requires Python 3.10 or later; the implementation uses only the Python standard library.

```sh
python -m unittest discover -s tests -v
python -m compileall -q fxp_forge tests
```

## License

Copyright © 2026 Ian684. Licensed under the MIT License; see [LICENSE](LICENSE).
