# Self-tracked PVT-continuous Weight-Stationary hybrid surfing macro (`ws4_pvt_macro`)

This experiment converts the [P30 single-rail hybrid surfing macro](../ws4_macro/README.md)
from an open-loop, two-sided (bandpass) circuit into a **self-tracked, one-sided
(low-pass, $T \ge T_{\min}(\text{PVT})$, zero upper bound on $T$)** hard macro
([ws4_pvt_macro.sv](../../../wave-array/rtl/ws4/ws4_pvt_macro.sv)) that operates
continuously across **and between** PVT corners with **zero external pulse ports,
zero sensors, zero LUTs, and zero trim bits**.

## Architecture (`v6`, `515` cells, `4,585.6 µm²`, `78.20 × 114.24 µm` die)

1. **Boundary isolation & zero external pulse ports:** Keeps the same `78.20 µm`
   column pitch, `met1–met4` routing, and `met4` PDN stripes (leaving `met5` open)
   as `ws4_dot_macro`, exposing only ordinary synchronous ports `(clk, rst, w_load,
   w_in[3:0], a[15:0]) -> (w_out[3:0], dot_q[9:0])` (`DOT_CYCLES = 3`).
2. **Alternating-stage matched replica spine + local stacked pulse choppers:**
   Glitch-free ICG (`clk_n`-latched `~rst` gating `clk_int`) launches `clk_int`
   into a 34-stage alternating-polarity stacked-gate spine (`S0 = 16` pure stacked
   `xnor2_1`/`a22oi_1`/`o22ai_1`, `S1 = 12` stacked + `4 nand2_1` + `2 inv_2`).
   Each bank generates its local strobe via a 3-stage pure stacked chopper
   (`xnor2_1 + a22oi_1 + o22ai_1 -> nand2_2 -> clkinv_4`), matching P30's 2-stack
   $V_{DD}/V_{th}$ slope from `ff_100C_1v95` down to `ss_n40C_1v28` and eliminating
   both `clkbuf` rise/fall duty collapse and SS pulse swallowing.
3. **Static Bank 0 latches (`15 × dlxtp_1`):** Replaces Bank 0's dynamic
   `pulse_relay` cells and `FAST0` tree on the exact proved P30 cut, eliminating
   `FAST0` static bias current, return-to-zero reset dead time, and dynamic node
   leakage while restoring full 16-corner Liberty characterization.
4. **3-slot ($M = \text{DOT\_CYCLES} = 3$) `E1`-strobed capture bank:** Replaces
   Bank 1's `10 × pulse_relay` + `40 × inv_2` alignment chain with `30 × dlxtp_1`
   arranged as three static slots, a glitch-free 6-latch master-slave `wslot` ring
   reset during `rst_drain` (while the spine is quiet), and a 1-hot `3:1` mux
   (`10 × a22oi_1` + `20 × nand2_1`) into `10 × dfxtp_1` (`dq_*`). With $M = k = 3$,
   capture hold is $E_{1,\text{open}}(\text{PVT}) \ge t_h$ — unconditionally satisfied
   at every period from $T_{\min}(\text{PVT})$ down to DC.

## Verification summary

- **Formal proofs:** Yosys SAT ([check_pvt.ys](../../../wave-array/formal/ws4/check_pvt.ys))
  proved `ws4_pvt_macro` equivalent to golden `ws4_dot_macro #(.DOT_CYCLES(3))` over
  4 reset/weight-load cycles + 10 streaming cycles with arbitrary activations and
  weight loads. Yosys + ABC CEC proved the mapped combinational P30 datapath
  (treating Bank 0 latches as wires) equivalent to `dot4compact` over all $2^{32}$ inputs.
- **Physical routing (`build/ws4_pvt/v6`):** OpenROAD routed all 515 cells
  (`4,585.6 µm²`, `58%` utilization, `7,907.6 µm²` core) with **0 DRC violations,
  0 antennas, connected `VDD`/`VSS`**, and full coupled SPEF extraction
  (`1,807` resistors, `2,072` ground caps = `769.8 fF`, `2,655` coupling caps = `270.4 fF`).
- **48/48 Multi-corner OpenSTA (`sta_pvt.py`):** Passed **all 16 SKY130 HD Liberty
  corners** (`ff_100C_1v65`..`ff_n40C_1v95`, `tt_025C_1v80`, `tt_100C_1v80`,
  `ss_100C_1v40`..`ss_n40C_1v28`) × **3 wire RC scales** (`0.8×, 1.0×, 1.2×`) under
  **±5% differential OCV** ([sta_ocv5.json](sta_ocv5.json)) and **16/16 nominal**
  ([sta_nom.json](sta_nom.json)).
- **15/15 Full-macro coupled-RC ngspice (`run_suite.py`):** Simulated all 515 routed
  cells + full coupled SPEF interconnect with zero external pulse sources on an
  8-word directed stress burst (`0`, `615`, `511 → 512`, `512 → 511`, repeats,
  random) plus `w_out`, `E0/E1` rail peaks, and zero-glitch `g1` pulse counts
  ([suite.json](suite.json)).

## Multi-corner OpenSTA summary (`v6`, `RC = 1.0×`)

| SKY130 HD corner | `S0_max` (ps) | `E0_c` (ps) | `W_E` (ps) | Nominal `T_min` (ps) | Nom `/pipe2` | `±5%` OCV `S0su / S1su / pw_m` (ps) | `±5%` OCV `T_min` (ps) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ff_100C_1v95` | 1,536 | 1,879 | 152 | 1,382 | 0.888 | +73 / +240 / +91 | 1,483 |
| `ff_n40C_1v95` | 1,528 | 1,886 | 150 | 1,383 | 0.893 | +87 / +236 / +100 | 1,529 |
| `ff_n40C_1v56` | 2,495 | 3,032 | 264 | 2,183 | 0.868 | +160 / +461 / +183 | 2,423 |
| `tt_025C_1v80` | 2,521 | 3,314 | 302 | 2,380 | 0.937 | +402 / +505 / +122 | 2,681 |
| `tt_100C_1v80` | 2,467 | 3,265 | 299 | 2,350 | 0.945 | +412 / +503 / +118 | 2,617 |
| `ss_100C_1v40` | 6,945 | 8,995 | 820 | 6,362 | 0.913 | +1,153 / +1,490 / +180 | 7,034 |
| `ss_n40C_1v60` | 5,711 | 7,258 | 736 | 5,108 | 0.891 | +798 / +1,227 / +275 | 5,857 |
| `ss_n40C_1v40` | 10,487 | 12,963 | 1,365 | 9,171 | 0.873 | +1,203 / +2,268 / +444 | 10,343 |
| `ss_n40C_1v28` | 19,182 | 22,456 | 2,420 | 16,160 | 0.842 | +1,093 / +4,064 / +680 | 17,732 |

All 16 corners pass at `0.8×`, `1.0×`, and `1.2×` wire RC under `±5%` OCV (`48/48` PASS).

## Full-macro coupled-RC ngspice transistor suite (`v6`, 15/15 PASS)

| Case | N/P | $V_{DD}$ (V) | Temp (°C) | RC | OCV $\Delta V_{th}$ (V) | Period (ps) | `E0 / E1` width (ps) | Dots | pJ/dot | pJ/MAC |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ff_fast` | ff/ff | 1.95 | −40 | 0.8 | 0.000 | 1,500 | 140.5 / 152.5 | 8/8 | 11.429 | 2.857 |
| `tt_sta` | tt/tt | 1.80 | 25 | 1.0 | 0.000 | 2,400 | 231.2 / 255.0 | 8/8 | 10.319 | 2.580 |
| `tt_fast` | tt/tt | 1.80 | 25 | 1.0 | 0.000 | **1,800** | 229.2 / 254.3 | 8/8 | 10.538 | 2.634 |
| `ss_fast` | ss/ss | 1.40 | −40 | 1.2 | 0.000 | 10,000 | 1,311.5 / 1,137.3 | 8/8 | 6.146 | 1.537 |
| `tt_1v75` | tt/tt | 1.75 | 25 | 1.0 | 0.000 | 2,400 | 249.5 / 270.6 | 8/8 | 9.796 | 2.449 |
| `tt_1v85` | tt/tt | 1.85 | 25 | 1.0 | 0.000 | 2,400 | 215.1 / 241.2 | 8/8 | 10.891 | 2.723 |
| `tt_100c` | tt/tt | 1.80 | 100 | 1.0 | 0.000 | 2,400 | 208.6 / 257.6 | 8/8 | 10.599 | 2.650 |
| `ff_1v85` | ff/ff | 1.85 | −40 | 1.0 | 0.000 | 1,800 | 163.8 / 172.8 | 8/8 | 10.491 | 2.623 |
| `ss_1v52` | ss/ss | 1.52 | −40 | 1.0 | 0.000 | 7,200 | 801.6 / 725.3 | 8/8 | 7.047 | 1.762 |
| `fs_skew` | ff/ss | 1.80 | 25 | 1.0 | 0.000 | 2,400 | 276.9 / 280.4 | 8/8 | 10.625 | 2.656 |
| `sf_skew` | ss/ff | 1.80 | 25 | 1.0 | 0.000 | 2,400 | 205.5 / 256.4 | 8/8 | 9.997 | 2.499 |
| `ocv_setup` | tt/tt | 1.80 | 25 | 1.0 | +0.025 | 2,400 | 218.0 / 244.5 | 8/8 | 10.270 | 2.567 |
| `ocv_hold` | tt/tt | 1.80 | 25 | 1.0 | −0.025 | 2,600 | 245.0 / 266.6 | 8/8 | 10.298 | 2.575 |
| `ff_fixed10ns` | ff/ff | 1.95 | −40 | 0.8 | 0.000 | **10,000** | 137.0 / 151.9 | 8/8 | 11.603 | 2.901 |
| `tt_varfreq` | tt/tt | 1.80 | 25 | 1.0 | 0.000 | **2,400 ↔ 7,200** | 231.2 / 255.0 | 8/8 | 9.786 | 2.447 |

Every run passed `8/8` dots, `w_out`, `>90% VDD` pulse peaks, and zero glitches on disabled `g1` slots.
Total self-contained macro energy includes all 48 FFs, `clk_root`, replica spine, choppers, 52 latches, and 3-slot mux.

## Reproduce

```sh
# 1. Formal RTL equivalence proof (Yosys SAT)
cd wave-array && yosys -s formal/ws4/check_pvt.ys

# 2. Build, prove (ABC CEC), route, and extract ws4_pvt_macro
cd ../wave-physical
python3 -B -m ws4_pvt.build_macro build/ws4_pvt/repro

# 3. 48-case multi-corner OpenSTA verification (16 corners x 3 RC scales, +-5% OCV)
python3 -B -m ws4_pvt.sta_pvt build/ws4_pvt/repro --ocv 0.05 --rc 0.8 1.0 1.2

# 4. 15-point full-macro coupled-RC ngspice transistor suite
python3 -B -m ws4_pvt.run_suite build/ws4_pvt/repro build/ws4_pvt/repro_suite
```
