# `fxp-forge` 開發規劃書

> **定位**：零外部依賴的 FPGA 定點數（`Qm.n`）量化誤差分析、位寬搜尋與 Verilog ROM / 常數表產生器（Python 3.10+）。

## 1. 為什麼選這個工具？

在 FPGA DSP（FIR 濾波器、DDS 弦波、PID 控制器）與邊緣 AI 硬體加速器（如你的 `fault-v` 量化神經網路）開發中，工程師最常遇到的問題是：
1. **位寬該開幾 bit 才夠？**（開太寬浪費 DSP / BRAM，開太窄精度崩潰或溢位）
2. **浮點數轉定點數十六進位常數**手算容易出錯，還得同步生成 `$readmemh` 初始化檔與 Verilog 查詢模組

`fxp-forge` 用純 Python 標準函式庫完成離線量化誤差分析（SQNR / MSE / Max Error / 溢位檢查）並一鍵產出硬體可合成檔案。

---

## 2. 核心功能（MVP）

### 2.1 `Qm.n` 量化分析與位寬掃描（`analyze` / `sweep`）
- 支援有號（`SQm.n`）與無號（`UQm.n`）定點格式，以及兩種捨入模式：`round`（四捨五入）與 `trunc`（無條件捨去）
- 輸入支援：
  - 內建常用函數表產生器（`sin`、`cos`、`sigmoid`、`tanh`、`gelu`、`exp`）
  - 或自訂 JSON / CSV 浮點係數檔（例如 FIR filter taps 或 NN weight）
- 輸出關鍵指標：
  - **SQNR (dB)**、**MSE**、**Max Absolute Error**、**Saturation / Overflow 次數**
- **`sweep` 自動尋優**：針對目標精度（例如 `--min-sqnr 45`），自動從小到大掃描 `total_bits`（預設 6..18 bit），推薦最小不溢位且達標的 `Qm.n` 格式

### 2.2 硬體目標產出（`gen`）
一次從同一組浮點規格與選定 `Qm.n` 產出：
1. **`<name>_rom.mem`**：標準 `$readmemh` 十六進位初始化檔（支援任意位寬 2 的補數編碼）
2. **`<name>_lut.v`**：可合成 Verilog-2001 組合 / 同步查表模組（含 `localparam` 參數化介面與正確 2's complement 輸出）
3. **`<name>_fxp.h`**：對應的 C Header（含 `SCALE_SHIFT`、係數陣列與量化範圍註解）

### 2.3 CLI 與 CI 整合
- `python -m fxp_forge analyze --preset sin --samples 64 --format SQ1.14`
- `python -m fxp_forge sweep --preset sigmoid --samples 256 --min-sqnr 40`
- `python -m fxp_forge gen --preset sin --samples 64 --format SQ1.14 --name sin_lut -o build/`

---

## 3. 專案結構（相容 Python 3.10+）

```text
fxp-forge/
├── PLAN.md
├── pyproject.toml
├── README.md
├── LICENSE
├── .gitignore
├── .github/workflows/ci.yml   # Python 3.10 & 3.13 × Ubuntu/Windows/macOS
├── docs/images/               # banner.png, social-preview.png, demo.gif
├── examples/
│   └── fir_lowpass.json       # 15-tap 低通濾波器係數範例
├── fxp_forge/
│   ├── __init__.py
│   ├── __main__.py
│   ├── quant.py               # Qm.n 格式解析、量化/反量化、SQNR/MSE 與 sweep
│   ├── presets.py             # 內建數學/AI 函數取樣器與 JSON/CSV 載入
│   ├── gen.py                 # .mem / Verilog LUT 模組 / C Header 產生器
│   └── cli.py                 # argparse CLI
└── tests/
    └── test_fxp_forge.py
```
