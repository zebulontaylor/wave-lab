# 4×4 weight-stationary systolic array

Each of the 16 processing elements (PEs) holds a 4-bit weight and adds one
product to a column sum. All variants accept four new activations per clock.
The [RTL guide](../../../wave-array/README.md#weight-stationary-array)
describes loading, streaming and draining the array.

## Where to put registers

The three `group` variants use the same [MAC mesh](../../../wave-array/rtl/ws4/ws4_array.sv).
Activations travel east and partial sums travel south. Each hop between
groups costs one clock. Inside a group the multipliers and adders are
combinational. The stationary weight registers store operands. They add
no pipeline stage to a MAC.

| Variant | Group boundaries | Dot capture | First output | Array flip-flops | Minimum TT period |
| --- | --- | ---: | ---: | ---: | ---: |
| `group1` | Every PE | 7 cycles | 12 cycles | 819 | 3,757 ps |
| `group2` | Four 2×2 groups | 3 cycles | 8 cycles | 595 | 3,566 ps |
| `group4` | One 4×4 group | 1 cycle | 6 cycles | 483 | 5,280 ps |

With `N` groups per side, the last group starts after `2 × (N − 1)` hops.
One more edge captures all four aligned dots. The four 16-bit carry-save
accumulators and shared four-stage drain add five cycles from dot capture
to the first output. Latency starts at the last valid launch of a matrix.
Columns 1–3 follow column 0 at one per clock.

On these routes, **2×2 groups** gave the highest throughput of the three
meshes. They removed 224 flip-flops and reduced first-output latency from
45.6 to 28.8 ns compared with registering every PE. The 4×4 group used
the least cell area and energy of the meshes. Its longer combinational
path raised first-output latency to 31.8 ns even though it used two fewer
cycles than the 2×2 groups.

The `pipe` variants map the same four products per column onto the compact
dot graph. `pipe1` keeps only launch and capture registers around each dot.
`pipe2` inserts 26 midpoint registers per column and `pipe4` inserts 84.
Compare the three meshes to isolate group size. Comparing `group4` with
`pipe1` also changes the reduction circuit and input register placement.
The `surf` variant uses two [P30 relay banks](../../../wave-physical/surfing/single_rail/RESULTS.md)
with 15 internal and 10 output relays per column.

## Verification summary

- [Yosys SAT](../../../wave-array/formal/ws4/check.ys) checks the accumulator
  and the array at dot latencies of one, two and four cycles. For each
  group size the [mesh checks](../../../wave-array/formal/ws4/mesh.sh)
  trace the registers at all 16 MACs and compare the four dots with an
  independent weight bank for 17 steps, including arbitrary weight reloads.
  The [RTL bench](../../../wave-array/tb/ws4_tb.sv) checks 4,004 outputs per
  variant, including overflow, bubbles, concurrent loads and reset.
  ABC checks the mapped column arithmetic against `dot4compact`. The
  [builder](../../../wave-physical/ws4/build.py) also checks the register
  depth at every gate and output of the compact dot variants.
- The three meshes and `pipe1` use flat placement in `wave-physical/build/ws4_groups/`.
  The original `pipe2`, `pipe4` and `surf` results use `ws4_v3/`. Both sets
  use a 280 × 280 µm die. The newer shell resets the drain column counter so
  its feedback starts from a known value in gate simulation. All routes
  passed DRC, antenna, power connectivity and parasitic annotation checks.
- Each VCS SDF run checks 628 consecutive matrices of 16 launches
  (160,768 MACs) with no SDF warnings or timing violations.
  [Power estimates](../../../wave-physical/ws4/power.py)
  use OpenSTA Liberty models and per-pin VCS activity over the middle
  626 matrices. The surfing estimate includes relay bias and intrinsic charge.
- **Transistor-level ngspice (`col0`):** Coupled-RC extraction of `ws4_v3/surf`
  column 0 (`col0`, 298 cells + receiver D loads) tested 8 directed words
  including `0 → 900` and `511 → 512` ([transient.py](../../../wave-physical/ws4/transient.py)).

## Routed PPA comparison (SKY130 HD TT, 1.8 V, 25 °C)

| Variant | Qualification | Period (ps) | GMAC/s | Cell area (µm²) | GMAC/s/mm² | mW | pJ/MAC | Latency (cyc / ns) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `group1` | STA + VCS SDF | 3,800 | 4.21 | 35,576.6 | 118.4 | 21.21 | 5.038 | 12 / 45.6 |
| `group2` | STA + VCS SDF | 3,600 | 4.44 | 31,700.4 | 140.2 | 19.21 | 4.321 | 8 / 28.8 |
| `group4` | STA + VCS SDF | 5,300 | 3.02 | 28,071.9 | 107.5 | 12.40 | 4.108 | 6 / 31.8 |
| `pipe1` | STA + VCS SDF | 4,100 | 3.90 | 26,442.9 | 147.6 | 14.00 | **3.588** | 6 / 24.6 |
| `pipe2` | STA + VCS SDF | 2,400 | 6.67 | 29,025.3 | 229.7 | 26.65 | 3.998 | 7 / 16.8 |
| `pipe4` (matched) | STA + VCS SDF | 2,500 | 6.40 | 33,158.1 | 193.0 | 30.83 | 4.817 | 9 / 22.5 |
| `pipe4` (peak) | STA + VCS SDF | **1,800** | **8.89** | 33,158.1 | 268.1 | 42.82 | 4.817 | 9 / 16.2 |
| `surf` (OpenSTA) | STA + VCS SDF + col0 SPICE | 2,500 | 6.40 | 29,489.5 | 217.0 | 28.89 | 4.514 | 7 / 17.5 |
| `surf` (col0 SPICE)* | Shell STA (1,757 ps) + col0 SPICE | **1,900** | **8.42** | 29,489.5 | **285.6** | ~36.9* | ~4.38* | **7 / 13.3** |

*\*Notes on `surf` at 1,900 ps:*
1. The `ws4_v3/surf` shell meets static timing down to **1,757 ps** (`ff_max = 1,757 ps`,
   `in_min = 1,330 ps`, `clk_pw = 714 ps`). On extracted `col0` in ngspice at
   **1,900 ps** (`phases=[1375, 2594]`, `eval=[1612, 2883]`, `widths=[1540, 1106]`,
   `E=150 ps`, `n+2` read `3,418 ps`), all 8/8 words (80/80 bits) passed with zero
   `d`/`window`/`read` errors, `[+69.0, +433.4] ps` read margin, `+191.6 ps` Stage-0
   D margin, and `+56.1 ps` Stage-1 D margin (`occupied_pj = 8.34 pJ/col`, vs `9.04 pJ/col` at 2,500 ps).
2. Both 2,500 ps and 1,900 ps ngspice runs reported 2 `pulse` threshold warnings
   on `l1_34/X` (`sum0`): its zero-slot assist voltage peaked at `0.187 V`
   (`7 mV` above the `0.180 V` 10% check limit) due to a `19.96 fF` routed wire
   from unconstrained placement (`col0` spanned 203.8 µm).
3. Full-array VCS SDF only qualifies 2,500 ps (OpenSTA's static 180 ps pulse
   bound is `2,434 ps`; `intrinsic = 2,370 ps`). The `~4.38 pJ/MAC` energy at
   1,900 ps adjusts the measured 2,500 ps energy (`4.514 pJ/MAC`) for the shorter
   `FAST0` bias window (`1,540` vs `2,172 ps`) and was not measured in a separate VCS run.

## Energy and area breakdown for the original layouts

| Component (per 16-MAC cycle) | `surf` @ 2,500 ps | `pipe2` @ 2,400 ps | `pipe4` @ 1,800 ps |
| --- | ---: | ---: | ---: |
| Sequential energy (pJ) | **27.50** | 33.09 | 45.75 |
| Clock tree energy (pJ) | **13.79** | 15.88 | 17.85 |
| Combinational + pulse/delay energy (pJ) | 23.42 | 14.99 | 13.47 |
| Relay bias + intrinsic (pJ) | 7.51 (0.427 bias/MAC) | — | — |
| **Total (pJ / 16 MACs)** | **72.22 (4.514/MAC)** | **63.96 (3.998/MAC)** | **77.07 (4.817/MAC)** |
| Clock tree load (fF) | **2,503** | 2,815 | 3,325 |
| Shell + clock area (µm²) | 20,275 (68.8%) | 20,092 (69.2%) | 19,580 (59.0%) |
| Dot columns area (µm²) | 9,214 (31.2%) | 8,934 (30.8%) | 13,578 (41.0%) |

Compared to the earlier 2×2 OS INT8 array (`fast24`: `331` FFs/MAC, `3.30 pJ/MAC`
relay bias), the WS + CSA architecture reduced FFs/MAC by `9.5×` (`34.8` FFs/MAC)
and relay bias/MAC by `7.7×` (`0.427 pJ/MAC`). Unrounded values are saved in
[comparison.json](comparison.json).

## Reproduce the register comparisons

From `wave-lab`, run `make ws4-check` with Python 3, Yosys, `yosys-smtbmc`
and Bitwuzla. Run `make ws4-vcs` for all six conventional RTL variants
on [CAE](../../README.md#run-vcs-on-cae), or `./scripts/cae.sh wave-ws4 group2`
for the 2×2 groups alone.

For a new route, configure [OpenROAD and SKY130](../../../wave-physical/route/README.md)
and use an unused build directory. The compact dot variants also need
the [mapped compact1 kernel](../../../wave-physical/pareto/pipeline/README.md#reproduce-the-maps).
Run these commands from `wave-physical` with SciPy, Yosys, ABC and OpenSTA.

```sh
out=build/ws4_example
python3 -B -m ws4.build "$out" --flat --variants group1 group2 group4 pipe1
python3 -B -m ws4.timing "$out"/route/*
```

For the gate test, round the selected route's `static.min_period_ps`
in `timing.json` up to the next 100 ps grid point. The example uses the
saved 2×2 period. Choose a new trial name for each run. The WS4 power bench
uses the lab's shared `wave-int8-gate` launcher.

```sh
route="$out/route/group2"
period=3600
trial=ws4_example_group2
python3 -B -m ws4.power prepare "$trial" "$route" --period-ps "$period"
../wave-lab/scripts/cae.sh wave-int8-gate "$trial"
```

Set `logs` to the directory printed by the launcher. Run
`python3 -B -m ws4.power analyze "$logs" "$out/power/group2" "$route" --period-ps "$period"`
to check the matrix results and read the energy estimate in
`$out/power/group2/energy.json`.
