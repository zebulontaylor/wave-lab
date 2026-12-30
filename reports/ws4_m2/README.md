# Optimized Shared-Generator `M = 2` PVT-Tracking Hybrid Surfing Macros & Systolic Arrays (`ws4_m2`)

The [fast 4×4 variant](fast4/README.md) keeps the shared replica and local pulses. Its comparison includes both capture slots and the read selector through the shell register for both designs.

This experiment optimizes the standalone DC-to-$f_{\max}$ PVT-tracking macro ([ws4_pvt](../ws4_pvt/README.md), `4,585.65 µm²`, `+29.92%` vs `macro_v6`) by removing DC (0 Hz) operation and implementing four architectural optimizations across SKY130 HD:

1. **Shared timing & 1-bit pointer generator (`ws4_m2_gen`)**: One centrally placed `18.40 × 95.20 µm` generator (`70` cells, `551.78 µm²`) amortized across `4` (or `8`) `ws4_m2_dot` macros. Distributes only **4 wires** (`wave0`, `wave1` 50%-duty edges + slow 1-bit `wtog`, `rtog` pointers). Narrow `E0`/`E1` pulses stay strictly inside each dot macro via local 3-stage pure 2-stack choppers (`xnor2_1 → a22oi_1 → o22ai_1 → nand2_2`).
2. **`M = 2` static capture bank at `DOT_CYCLES = 3` (macro-internal)**: Replaces the 3-slot (`30 × dlxtp_1` + 3:1 mux) bank with a 2-slot (`20 × dlxtp_1` + 2:1 `a22oi_1 + inv_2` mux) bank driven by 1-bit `wtog` and `rtog`. Gives a continuous **`~1.6–1.8×` OpenSTA OCV** (`2.00×–2.30×` empirical transistor-level) frequency window `[T_lo(PVT), T_hi(PVT)]` at every PVT corner and between corners.
3. **Drop redundant output `dq_*` FFs (`−200.2 µm²/dot`, `−10` FFs off macro `clk_root`)**: Static Bank 1 latches drive the downstream `ws4_fast_csa_acc` / `ws8_pair_add` directly through the `2:1` mux. This also recovers **`DOT_CYCLES = 2` array-level latency** (identical to `ws4_macro_array #(.DOT_CYCLES(2))`) while keeping the `M = 2, k = 3` capture window inside each dot macro.
4. **Shared `w_load` inverter** in the 16-bit stationary weight shift mux (`1 × inv_2` instead of 16 redundant inverters).

## Source & verification artifacts

- RTL: [ws4_m2_macro.sv](../../../wave-array/rtl/ws4/ws4_m2_macro.sv), [ws4_m2_array.sv](../../../wave-array/rtl/ws4/ws4_m2_array.sv)
- Formal proofs: [check_m2.ys](../../../wave-array/formal/ws4/check_m2.ys) (4-macro cluster, Yosys SAT 14 cycles — PASS), [check_m2_array.ys](../../../wave-array/formal/ws4/check_m2_array.ys) (full 4×4 array vs `ws4_macro_array #(.DOT_CYCLES(2))`, Yosys SAT 20 cycles, `536,381` vars, `1.57 s` — PASS), ABC CEC on mapped `ws4_m2_dot` P30 combinational datapath (`0` errors — PASS)
- Physical build & verification scripts: [build.py](../../../wave-physical/ws4_m2/build.py), [sta_cluster.py](../../../wave-physical/ws4_m2/sta_cluster.py), [spice_cluster.py](../../../wave-physical/ws4_m2/spice_cluster.py), [run_suite.py](../../../wave-physical/ws4_m2/run_suite.py), [cluster8.py](../../../wave-physical/ws4_m2/cluster8.py), [build_array.py](../../../wave-physical/ws4_m2/build_array.py), [sta_array.py](../../../wave-physical/ws4_m2/sta_array.py), [stress_suite.py](../../../wave-physical/ws4_m2/stress_suite.py)
- Archived verification data: [area_summary.json](area_summary.json), [sta_ocv5.json](sta_ocv5.json), [sta_nom.json](sta_nom.json), [sta8_ocv5.json](sta8_ocv5.json), [sta8_nom.json](sta8_nom.json), [suite_cluster4.json](suite_cluster4.json), [suite_cluster8.json](suite_cluster8.json), [stress_cluster4.json](stress_cluster4.json), [array4_summary.json](array4_summary.json), [array4_sta_ocv5.json](array4_sta_ocv5.json), [array8_summary.json](array8_summary.json), [array8_sta_ocv5.json](array8_sta_ocv5.json)

## Physical area & energy comparison (`v4`)

All routed blocks (`ws4_m2_gen`, `ws4_m2_dot`, `ws4_m2_cluster`, `ws4_m2_cluster8`, `ws4_m2_array4`, `ws4_m2_array8`) closed OpenROAD with **0 DRC violations, 0 antennas, connected VDD/VSS, and full coupled SPEF extraction**.

### Macro-level amortized comparison (SKY130 HD TT, 1.80 V, 25 °C)

| Design | PVT tracking | Cells / dot | Amortized cell area (µm²/dot) | vs `macro_v6` | TT 2.4 ns energy (pJ/dot) | pJ/MAC |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `ws4_dot_macro` (`macro_v6`) | TT-only (ext. `fast`/`eval`) | 421 | 3,529.64 | baseline | — (`6.35` region-only @ 1.35 ns) | — |
| `ws4_pvt_macro` (`v6`, DC-to-$f_{\max}$) | 16 corners × 3 RC, DC–$f_{\max}$ | 515 | 4,585.65 | `+29.92%` | 10.323 | 2.581 |
| **`ws4_m2` 4-macro cluster (`v4`)** | **16 corners × 3 RC (`48/48` OCV)** | **406 + 70/4** | **3,718.25** *(incl. top CTS)* | **`+5.34%`** | **8.402** *(8.626 all-5-macro)* | **2.100** *(2.157)* |
| **`ws4_m2` 8-macro cluster (`v4`)** | **16 corners × 3 RC (`47/48` OCV, `16/16` nom.)** | **406 + 70/8** | **3,643.65** *(excl. top CTS)* | **`+3.23%`** | **7.970** *(incl. top CTS)* | **1.993** |

- `ws4_m2_dot` fits in the exact `78.20 × 95.20 µm` die of `macro_v6` (`406` cells vs `421`, `3,574.68 µm²`).
- `ws4_m2_gen` is `18.40 × 95.20 µm` (`70` cells, `551.78 µm²`); `S0 = 16` pure 2-stack stages (`xnor2_1`/`a22oi_1`/`o22ai_1`), `S1 = 12` pure 2-stack + `6 nand2_1`, `chopg` tapped directly from `wave1` + `2`-stage stacked `wtog` post-delay for guaranteed glitch-free slot switching across all corners.
- Top-level `cluster4` CTS uses only `3 × clkbuf_4` (`22.52 µm²`, 100% SPICE-cached).

### Full routed WS systolic array comparison (`4×4` and `8×8`)

| Design | Array / Macros | External pulse ports | Latency (`DOT_CYCLES`) | Die (µm) | Total cell area (µm²) | µm²/MAC | vs `ws4_macro` | Shell `ff_max` TT (ps) | 16-corner OCV STA |
| --- | --- | --- | ---: | --- | ---: | ---: | ---: | ---: | --- |
| `ws4_v3/pipe2` | 4×4 flat | none | 2 | — | 29,025.3 | 1,814 | `-1.74%` | — | TT only |
| `ws4_v3/pipe4` | 4×4 flat | none | 4 | — | 33,158.1 | 2,072 | `+12.25%` | — | TT only |
| `ws4_macro` (`DC=2`) | 4×4 · 4 dots | `16` (`fast`/`eval`) | 2 | `408.2 × 267.5` | 29,539.6 | 1,846 | baseline | ~1,227 | TT only |
| **`ws4_m2_array4` (`v4`)** | **4×4 · 4 dots + 1 gen** | **0** | **2** | **`420.2 × 267.5`** | **30,264.0** | **1,892** | **`+2.45%`** | **1,808** | **16/16 PASS (`1.76–1.87×` band)** |
| `ws8_macro` (`DC=2`) | 8×8 · 16 dots | `64` (`fast`/`eval`) | 2 | `783.6 × 455.2` | 97,159.4 | 1,518 | baseline | ~1,259 | TT only |
| **`ws4_m2_array8` (`v4`)** | **8×8 · 16 dots + 4 gens** | **0** | **2** | **`821.3 × 455.2`** | **101,267.1** | **1,582** | **`+4.23%`** | **1,825** | **16/16 PASS (`1.72–1.84×` band)** |

## Hierarchical multi-corner OpenSTA (`v4`)

All 16 SKY130 HD Liberty corners (`ff_100C_1v95` through `ss_n40C_1v28`):

- **`ws4_m2_cluster` (4-macro, `16 × {0.8, 1.0, 1.2}×` RC, `±5%` OCV)**: **48/48 PASS** (`16/16 PASS` nominal).
  - Worst margins across all 48 cases: `S0su = +18 ps`, `S1su = +175 ps`, `pw_m = +95 ps`, `wt_m = +230 ps` (zero `wtog` glitch race at any corner).
  - Capture band `[T_lo, T_hi]`: **`1.57×–1.67×`** (`±5%` OCV), **`1.74×–1.82×`** (nominal).
  - Key corners (`RC=1.0×`, `±5%` OCV): `ff_n40C_1v95` `[1,762 .. 2,780 ps]` (`1.58×`), `tt_025C_1v80` `[3,028 .. 4,871 ps]` (`1.61×`), `ss_n40C_1v40` `[11,721 .. 19,165 ps]` (`1.64×`), `ss_n40C_1v28` `[20,245 .. 33,077 ps]` (`1.63×`).
- **`ws4_m2_cluster8` (8-macro, `~700 µm` span, `16 × {0.8, 1.0, 1.2}×` RC)**: **47/48 PASS** (`±5%` OCV; single miss `-7 ps` on `S0su` at `ff_100C_1v95` RC=1.2), **16/16 PASS** nominal (`1.77×–1.83×` band, `3.1–6.5 ps` inter-macro wave skew across all 8 macros).
- **`ws4_m2_array4` (routed 4×4 array, `RC=1.0×`, `±5%` OCV)**: **16/16 PASS** (`1.76×–1.87×` band; `tt_025C_1v80`: `[2,682 .. 4,835 ps]`, `1.80×`, `ckSkw = 24.2 ps`, `shell_ff_max = 1,808 ps`).
- **`ws4_m2_array8` (routed 8×8 array, `RC=1.0×`, `±5%` OCV)**: **16/16 PASS** (`1.72×–1.84×` band; `tt_025C_1v80`: `[2,705 .. 4,782 ps]`, `1.77×`, `ckSkw = 54.4 ps`, `shell_ff_max = 1,825 ps`).

## Coupled-RC ngspice transistor-level verification (`v4`)

All simulations use real BSIM4 SKY130 HD transistors + full extracted coupled SPEFs (`gen/routed.spef`, `dot/routed.spef`, and `cluster4`/`cluster8` `routed.spef`), driven solely by `(clk, rst, w_load, w_in, a)` with zero external pulse sources, verifying FF-free `dot_q[9:0]` at **both setup (`t_cap − 100 ps`) and hold (`t_cap + 80 ps`)** relative to the real clock edge `n + 3`.

### 1. Across-corner & between-corner 15-point suite (`suite_cluster4.json`)

**14/15 PASS** (every point inside `[T_min, T_max]` passed `8/8` setup & hold with zero `g1` glitches and full-rail `E0`/`E1` peaks):

| Case | Corner / Supply / Temp / RC | OCV $\Delta V_{th}$ | Period (ps) | Verdict | CSA setup slack (ps) | Amort. pJ/dot (4-mac) | pJ/MAC |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: |
| `ff_fast` | FF 1.95 V, −40 °C, 0.8× | 0 mV | 1,500 | **PASS** | 728 | 9.196 | 2.299 |
| `tt_fast` | TT 1.80 V, 25 °C, 1.0× | 0 mV | 1,800 | FAIL *(bit-0 hold)* | 0 | 8.499 | 2.125 |
| `tt_sta` | TT 1.80 V, 25 °C, 1.0× | 0 mV | 2,400 | **PASS** | 1,033 | 8.402 | 2.100 |
| `tt_slow` | TT 1.80 V, 25 °C, 1.0× | 0 mV | 3,600 | **PASS** | 2,235 | 8.235 | 2.059 |
| `ss_fast` | SS 1.40 V, −40 °C, 1.2× | 0 mV | 12,000 | **PASS** | 4,692 | 4.978 | 1.244 |
| `tt_1v75` | TT 1.75 V, 25 °C, 1.0× | 0 mV | 2,400 | **PASS** | 934 | 7.922 | 1.981 |
| `tt_1v85` | TT 1.85 V, 25 °C, 1.0× | 0 mV | 2,400 | **PASS** | 1,120 | 8.840 | 2.210 |
| `tt_100c` | TT 1.80 V, 100 °C, 1.0× | 0 mV | 2,400 | **PASS** | 1,088 | 8.614 | 2.153 |
| `ff_1v85` | FF 1.85 V, −40 °C, 1.0× | 0 mV | 1,800 | **PASS** | 858 | 8.501 | 2.125 |
| `ss_1v52` | SS 1.52 V, −40 °C, 1.0× | 0 mV | 7,200 | **PASS** | 2,903 | 5.758 | 1.440 |
| `fs_skew` | FS (FF N / SS P) 1.80 V | 0 mV | 2,400 | **PASS** | 789 | 8.520 | 2.130 |
| `sf_skew` | SF (SS N / FF P) 1.80 V | 0 mV | 2,400 | **PASS** | 1,133 | 8.146 | 2.036 |
| `ocv_setup` | TT 1.80 V, 25 °C, 1.0× | +25 mV | 2,400 | **PASS** | 1,071 | 8.355 | 2.089 |
| `ocv_hold` | TT 1.80 V, 25 °C, 1.0× | −25 mV | 2,600 | **PASS** | 1,210 | 8.377 | 2.094 |
| `tt_varfreq` | TT 1.80 V, 25 °C, 1.0× | 0 mV | 2,000 ↔ 3,600 | **PASS** | 724 | 7.970 | 1.992 |

### 2. Empirical Shmoo operating windows (`stress_cluster4.json`)

| Corner | OpenSTA OCV `[T_lo .. T_hi]` | Empirical ngspice `[T_min .. T_max]` | Empirical band | First fail (low / high) |
| --- | --- | --- | ---: | --- |
| **FF 1.95 V, −40 °C, 0.8×** | `[1,703 .. 2,708 ps]` (`1.59×`) | **`[1,200 .. 2,500 ps]`** | **`2.08×`** | `1,100 ps` / `2,800 ps` |
| **TT 1.80 V, 25 °C, 1.0×** | `[3,028 .. 4,871 ps]` (`1.61×`) | **`[2,000 .. 4,600 ps]`** | **`2.30×`** | `1,900 ps` / `4,800 ps` |
| **SS 1.40 V, −40 °C, 1.2×** | `[12,171 .. 19,674 ps]` (`1.62×`) | **`[10,000 .. 20,000 ps]`** | **`2.00×`** | `9,000 ps` / `22,000 ps` |

### 3. Additional stress verification (`stress_cluster4.json`, `suite_cluster8.json`)

- **Differential $V_{th}$ OCV cliff (`TT 2,400 ps`)**: Passes `±25 mV`, `±35 mV`, **`±50 mV`**, and **`+65 mV`** (`952 .. 1,103 ps` CSA slack); breaks hold at `-65 mV` (`130 mV` differential spread).
- **28-cycle multi-reset + mid-run weight reload (`W1=0x1AFF → rst → W2=0xF953`)**: **3/3 PASS** (`TT 2,000 ps`: `612 ps` slack; `FF 1,500 ps`: `728 ps` slack; `SS 12,000 ps`: `4,709 ps` slack).
- **Full all-5-macro (`1,697`-cell) simultaneous cluster ngspice** (all 4 `u_dot_0..3` active simultaneously with distinct weights `0x1AFF`, `0xF953`, `0xA7C2`, `0x5E8D` on complete `cluster4/routed.spef` across both CTS leaves):
  - **`TT 2,400 ps`**: **32/32 PASS** (`8/8` on every macro), **`8.626 pJ/dot` (`2.157 pJ/MAC`)**.
  - **`TT 2,000 ps`**: **32/32 PASS** (`8/8` on every macro), **`8.555 pJ/dot` (`2.139 pJ/MAC`)**.
- **Physical 8-macro cluster (`ws4_m2_cluster8`) coupled-RC ngspice (`u_dot_0` + `7` BSIM4 sibling receivers)**: **4/4 PASS**:
  - `TT 2,400 ps`: `442 ps` CSA slack, **`7.970 pJ/dot` (`1.993 pJ/MAC`)**
  - `TT 3,600 ps`: `1,693 ps` CSA slack, **`7.925 pJ/dot` (`1.981 pJ/MAC`)**
  - `FF 1.95 V −40 °C 0.8×, 1,500 ps`: `416 ps` CSA slack, **`8.777 pJ/dot` (`2.194 pJ/MAC`)**
  - `SS 1.40 V −40 °C 1.2×, 12,000 ps`: `1,321 ps` CSA slack, **`4.783 pJ/dot` (`1.196 pJ/MAC`)**
