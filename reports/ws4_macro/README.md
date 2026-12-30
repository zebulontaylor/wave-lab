# Hard-macro WS systolic array (`ws4_dot_macro`, 4×4 and 8×8)

This experiment encapsulates the [P30 single-rail 2-bank surfing dot](../../../wave-physical/surfing/single_rail/RESULTS.md)
together with its local launch, stationary weight-shift, and capture registers
into a reusable SKY130 HD TT (1.8 V, 25 °C) hard macro (`ws4_dot_macro`,
`78.20 × 95.20 µm` die, `3,529.6 µm²` cells) and integrates it into matched
**4×4 (`16 MACs/cycle`, 4 macros)** and **8×8 (`64 MACs/cycle`, 16 macros)**
Weight-Stationary systolic arrays ([ws4_macro.sv](../../../wave-array/rtl/ws4/ws4_macro.sv)).

## Hard macro (`ws4_dot_macro`, `macro_v6`)

- **Boundary isolation:** Contains `16 × dfxtp_2` activation launch FFs (`aq_*`),
  `16 × dfxtp_2` stationary 4-row weight shift FFs (`wq_*`, exposing `w_in[3:0]` on
  the top edge and `w_out[3:0]` on the bottom edge for vertical chaining), the
  proved 298-cell 2-bank P30 surfing dot (`15 + 10` pulse relays), a 4-stage `inv_2`
  output capture alignment chain (`~220 ps` total, `~55 ps`/stage, zero pulse
  attenuation), `10 × dfxtp_1` capture FFs (`dq_*`), and a single explicit
  `sky130_fd_sc_hd__clkbuf_16` (`clk_root`, `25.0 µm²`, `128.7 fF` load, `141.8 ps`
  rise slew, 0 slew/cap violations, `216.4–226.1 ps` insertion, **`9.67 ps` skew**,
  zero dummy loads).
- **Metal stack & abstraction:** Internal routing is restricted to `met1–met4`
  with vertical `met4` `VDD`/`VSS` stripes (`27.14 µm` pitch), leaving `met5`
  completely open so top-level `sky130hd.pdn.tcl` (`CORE_macro_grid_1`) connects
  `met5` stripes directly onto the macro's `met4` power pins. Exported via
  OpenROAD `write_abstract_lef` + `write_timing_model`
  ([build_macro.py](../../../wave-physical/ws4_macro/build_macro.py)).
- **Transistor-level ngspice (`macro_v6`):** Coupled-RC extraction of all 338
  region cells (`298` P30 + `40` `inv_2`) + `dq_*/D` receiver loads passed at
  **`1,350 ps` (`DOT_CYCLES = 3`, `E = 120 ps`, `phases = [1510, 2429]`,
  `eval = [1595, 2514]`, `widths = [1020, 1005]`, `read = 3,660 ps`)** with
  **0 errors and 0 pulse warnings** on both the 8-word directed burst
  (`read_margin = [+687.5, +122.5] ps`, `stage_d = [+33.6, +65.6] ps`,
  `occupied_pj = 7.04 pJ/dot`) and the 12-word stress burst (`0 → 900`,
  `511 ↔ 512`, repeats, pseudorandom: `read_margin = [+692.5, +122.5] ps`,
  `stage_d = [+33.9, +108.4] ps`, `occupied_pj = 6.35 pJ/dot`, matching
  standalone P30's `6.37 pJ/dot`). Stage-1 relay output loads are tightly
  bounded at `5.04–6.20 fF` (vs `19.96 fF` and 2 `pulse` warnings in flat `ws4_v3/surf`).
- **OpenSTA static timing (`macro_v6`):** `intrinsic = 2,023 ps` (vs `2,370 ps`
  in flat `ws4_v3/surf`), `n+2 = 2,210 ps` (vs `2,434 ps` in `ws4_v3/surf`),
  enabling OpenSTA-qualified `2,300 ps` hierarchical VCS SDF operation.

## Verification summary

- **Formal proofs:** Yosys SAT ([check_macro.ys](../../../wave-array/formal/ws4/check_macro.ys))
  proved `ws4_fast_csa_acc` (11-bit term), `ws8_pair_add` (5-stage 2-bit pair
  adder), `ws4_macro_array` at both `DOT_CYCLES = 2` and `3`, and
  `ws8_macro_array` (16 macros, 8-row weight chaining, 8-col drain) at
  `DOT_CYCLES = 3`. ABC CEC proved the 338-cell macro region equivalent to
  `dot4compact`.
- **Physical routing:** OpenROAD routed `macro_v6`, `array4x4_dc2_v2`,
  `array4x4_v5`, `array8x8_dc2_v2`, and `array8x8_v4` in
  `wave-physical/build/ws4_macro/` with **0 DRC violations, 0 antennas,
  connected `VDD`/`VSS`, and 100% SPEF annotation** (excluding only macro power
  pins and unused bottom-row `w_out` pins; `-dont_use_dummy_load` removed all
  dummy clock loads).
- **Hierarchical CAE VCS SDF + matched-activity power:** Both `ws4_macro_v6_2300`
  (4×4, 4 macros, `160,768` MACs, `9,207` probes, `run.bFbDIRh0`) and
  `ws8_macro_v6_2300` (8×8, 16 macros, `643,072` MACs, `31,618` probes,
  `run.TeZC67m5`) merged top-level shell SDF with per-macro internal SDFs and
  passed 628 back-to-back `L = 16` matrices at `2,300 ps` with **0 SDF warnings
  and 0 timing violations**.

## Routed PPA comparison (SKY130 HD TT, 1.8 V, 25 °C)

| Design | Array / Macros | Qualification | Period (ps) | GMAC/s | Cell area (µm²) | µm²/MAC | GMAC/s/mm² (cell) | mW | pJ/MAC | Macro clk / pulse skew (ps) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ws4_v3/pipe2` | 4×4 flat | STA + VCS SDF | 2,400 | 6.67 | 29,025.3 | 1,814 | 229.7 | 26.65 | 3.998 | — |
| `ws4_v3/pipe4` (peak) | 4×4 flat | STA + VCS SDF | 1,800 | 8.89 | 33,158.1 | 2,072 | 268.1 | 42.82 | 4.817 | — |
| `ws4_v3/surf` | 4×4 flat | STA + VCS SDF + col0 SPICE | 2,500 | 6.40 | 29,489.5 | 1,843 | 217.0 | 28.89 | 4.514 | — |
| `ws4_v3/surf` (SPICE) | 4×4 flat | Shell STA (1,757) + col0 SPICE | 1,900 | 8.42 | 29,489.5 | 1,843 | 285.6 | ~36.9* | ~4.38* | — |
| `ws4_macro` (`DC=2`) | 4×4 · 4 macros | Hier. STA + VCS SDF | 2,300 | 6.96 | 29,539.6 | 1,846 | 235.5 | 32.97 | 4.739 | 1.3 / 1.3 |
| **`ws4_macro` (`DC=3`)** | **4×4 · 4 macros** | **Shell FF STA (1,227) + macro SPICE** | **1,350** | **11.85** | **29,751.0** | **1,859** | **398.4** | ~54.9* | ~4.629* | **6.4 / 6.5** |
| `ws8_macro` (`DC=2`) | 8×8 · 16 macros | Hier. STA + VCS SDF | 2,300 | 27.83 | 97,159.4 | 1,518 | 286.4 | 107.14 | **3.850** | 14.3 / 19.0 |
| **`ws8_macro` (`DC=3`)** | **8×8 · 16 macros** | **Shell FF STA (1,259) + macro SPICE** | **1,350** | **47.41** | **97,522.3** | **1,524** | **486.1** | ~177.2* | **~3.738*** | **6.3 / 10.6** |

## Clock-tree optimization impact (`macro_v3` → `macro_v6`)

Replacing TritonCTS inside `ws4_dot_macro` (`5 × clkbuf_16` + `3` dummy loads = `193.9 µm²`) with a single explicit `clkbuf_16` (`25.0 µm²`, 0 dummy loads) and disabling dummy loads in top-level CTS reduced:
- **4×4 macro clock energy:** `8.34 → 2.40 pJ/cycle` (`−71.2%`); total 4×4 clock energy (`13.20 pJ/cycle`) is now lower than flat `ws4_v3/surf` (`13.79 pJ/cycle`) despite `+120` extra shell FFs for the 1.2 ns 8-stage 2-bit drain CPA.
- **4×4 total energy @ OpenSTA VCS SDF:** `5.213 → 4.739 pJ/MAC` (`−0.474 pJ/MAC`, beating `ws4_v3/pipe4`'s `4.817 pJ/MAC`) while speeding up the OpenSTA-qualified clock from `2,400` to `2,300 ps`.
- **8×8 total energy @ OpenSTA VCS SDF:** `4.313 → 3.850 pJ/MAC` (`−0.463 pJ/MAC`, beating `ws4_v3/pipe2`'s `3.998 pJ/MAC`, flat `ws4_v3/surf`'s `4.514 pJ/MAC`, and `ws4_v3/pipe4`'s `4.817 pJ/MAC`).
- **8×8 `DC=3` shell `ff_max` and skew:** `ff_max` dropped `1,401 → 1,259 ps`, inter-macro clock skew dropped `22.9 → 6.3 ps`, and pulse-to-clock skew dropped `24.2 → 10.6 ps`, enabling full `1,350 ps` operation (`47.41 GMAC/s`) across all 16 macros.

*\*Notes and caveats:*
1. **Input-timing contract:** `array4x4_v5` (`4×4`, core `94,929 µm²`) and `array8x8_v4` (`8×8`, core `330,043 µm²`) close shell `ff_max` at `1,227` and `1,259 ps` (`clk_pw = 694` / `819 ps`). Under the falling-edge half-cycle external input contract (`set_input_delay -clock clk -clock_fall 0`), clock-tree insertion latency sets `in_min = 1,431 ps` (`4×4`) and `1,871 ps` (`8×8`); operating at `1,350 ps` assumes a synchronous rising-edge or source-synchronous top-level input interface.
2. **Energy estimates at 1,350 ps:** Full-array hierarchical VCS SDF ran at the OpenSTA-qualified `2,300 ps` (`DC=2`) point (`4.739 pJ/MAC` on `4×4`, `3.850 pJ/MAC` on `8×8`). The `~4.629` / `~3.738 pJ/MAC` values adjust only the measured `2,300 ps` `FAST0/1` relay bias window (`1,924 + 912 = 2,836 ps` → `1,020 + 1,005 = 2,025 ps`, saving `0.110` / `0.113 pJ/MAC`); they were not measured in a separate 1.35 ns VCS run. Unrounded values are saved in [comparison.json](comparison.json).
