# Balance a registered block from RTL

Run these commands from `wave-lab` with the sibling checkouts in place.
Waveflow maps the logic, inserts delay cells, routes the data and clocks,
selects a period per sensor reading and checks two-cycle capture in VCS.

```sh
python3 -B scripts/waveflow.py --rtl examples/binary_dot/binary_dot.sv
```

The first line prints a fresh directory under `build/waveflow_*`. Open
`design/comparison.json` there. A verified run ends with `verified` set to
`true`. Use `design/selected/route/routed.v`, `routed.spef`, the DEF and ODB
together with `design/selected/settings.json`. The route is a link into the
build. Follow links when copying the design. A repaired design also has
`selected/plan.json` bound to the original mapping.

## Set up and check the inputs

Use Python 3.10+, Yosys with ABC, OpenSTA, OpenROAD, SKY130 HD, the
GPURTL SDF and Liberty readers, a C++17 compiler, Make, Bash,
`flock` and [CAE access](../../README.md#run-vcs-on-cae).
Set [the physical tool paths](../../README.md#rebuild-the-arithmetic-experiment).
This flow runs on the CPU. Install the solver in a compatible environment
or isolate its dependencies inside the lab build.

```sh
python3 -m pip install --target build/waveflow-deps ortools==9.14.6206 protobuf==6.31.1
python3 -B scripts/waveflow.py --rtl examples/binary_dot/binary_dot.sv --check-only
```

Use one SystemVerilog file with a `*_wave` top, one rising-edge `clk`, a
launch register bank, combinational logic and a capture bank. Each bank
can have 1–64 bits. Select a particular module with `--top NAME`.
[The frontend](../../scripts/wave_inputs.py) checks the register boundaries
and computes answers for 10,000 directed and seeded launches from Yosys
logic. This catches timing and mapping errors. To check the function
against an independent model, supply both `--manifest FILE` and
`--vectors FILE` in the [custom gate format](../../examples/binary_dot/README.md).

Use `--prepare-only` for local routing and timing. Resume the printed design
with `python3 -B scripts/waveflow.py --verify build/waveflow_ID/design`.
A failed gate check preserves the evidence. On a launch mismatch the driver
tries a measured setting with more margin on the failing corner, then
ranks the remaining options again. Each new choice needs all three gate
checks. Tool and connection failures stop the run and preserve the error.
A failed search leaves its measurements in the run directory.

## Optimize with local variation

Add `--robust` to search for one route that tolerates ±5% local delay
variation at TT, FF and SS. Each corner gets its own clock program.
For a [compact dot comparison](variation/README.md) with independent
arithmetic answers, run

```sh
python3 -B scripts/waveflow.py --benchmark dot4compact --robust --margin-ps 50
```

The robust defaults are a 10 ps period grid, 25 ps minimum remaining slack
and `--objective tt`. This objective prefers the shortest TT period, then
the smallest product of all three periods, then area. Set `--ocv-ppm` to
change the symmetric bound. For example, `--ocv-ppm 20000` selects ±2%.
The [variation model](../../../wave-eda/variation/README.md) includes
20 ps of additional differential skew, 5 ps jitter and 1000 ppm drift.
The [joint clock analysis](../../../wave-physical/strobe/integrate/README.md)
also varies the launch and capture strobe branches independently.

The robust search uses the incremental solver from the first proposal.
It varies the extra allowance for placement error and feeds measured
clock arrivals back into the next proposal. Every candidate faces the
same final timing checks. A [CPU stress replay](../../../wave-eda/width/STRESS.md)
checks the full input stream across all corners before CAE, including
when `--skip-width` or a width corner filter is present. Inspect
`selected/stress.json` for sample errors and receiver setup and hold
violations. The VCS regression uses nominal SDF for each corner.

To compare clock settings without another placement or route, give
`--retime` an existing design directory. It enables the robust defaults
and writes a separate run with links to the original physical files.
Keep the original run until you have copied the selected design.

```sh
python3 -B scripts/waveflow.py --retime build/waveflow_ID/design --margin-ps 50 --prepare-only
```

An unsuccessful sweep exits 1 and records the failed corners in
`design/comparison.json`. Open the layout's `fixed.json` or
`joint/integrated_ocv.json` and inspect each scenario's `closest` point.
A negative hold margin means the next word can overwrite the result.
Increasing the period can make that failure worse.

## Screen wave width locally

The driver simulates the selected design and any passing fixed benchmark
control before submitting to CAE. Use `--prepare-only` to stop locally.
Run just the [width simulator](../../../wave-eda/width/README.md) on an
existing design with the printed directory in place of `ID`.

```sh
python3 -B scripts/waveflow.py --width build/waveflow_ID/design --corner tt --corner ss
```

Omit `--corner` for TT, FF and SS. By default the simulator tries four
additional batches of 4096 input transitions per corner. Set `--explore N`
to change the batch count, or `--explore 0` to use only the supplied words.
It enumerates every ordered pair when they fit in the budget. Larger
designs use seeded mutations of wide, early and late pairs. Use the
`search` section for the best results across the original and extra pairs.
Use `--skip-width` on a new search to skip
the width simulation. The corner filter only changes width simulation. Timing
selection and gate verification still require all three corners.

Open `selected/wave_width.json` for the input pairs and transition times.
Compare the span from first to last D transition for a single launch
with the pooled span across all tested launches. A glitch counts even
when consecutive output words agree. Use the widest pairs and the
earliest and latest events to choose cases for transistor simulation.
A narrow wave can still miss its capture edge. The local simulator checks
the original stream continuously at the selected period. A wrong sample
during a fresh search triggers the same recovery as a gate mismatch.
Running `--width` separately only records diagnostics.

`selected/spice_pairs.csv` lists the eight widest distinct pairs per
corner plus the earliest and latest edge pairs. Initialize the first
word and let it settle before launching the second. The hex words use
the launch packing in the gate manifest. For analog validation, also
include representative quiet and ordinary patterns. The
[matched ngspice comparison](../wave_width/README.md) shows a pulse
missed by the digital model.

## How Waveflow chooses a design

1. Route the unedited block. In nominal mode, if the clock policy fails, keep the
   existing one-pass mixed-cell solver in the search as an alternative.
2. Use the [incremental planner](../../../wave-eda/balance/incremental.md)
   to explore phase-aware and fixed-clock plans. Every fourth attempt
   can repair private receiver chains. Reopen the preceding
   [routed database](../../../wave-physical/route/README.md), apply the
   revised plan and extract the result. Each plan refers to the original
   mapping. The physical reports count retained placements and routes.
3. Evaluate fixed capture and estimate the eight programmable delay codes.
   Route the [strobe and data together](../../../wave-physical/strobe/integrate/README.md)
   in a separate physical implementation. Extract both propagated clock
   trees and all eight codes at each corner, including cases where the
   standalone estimate missed a corner. Only fixed and jointly routed
   implementations can win.
4. Choose a single implementation for TT, FF and SS. The default
   `--objective throughput` minimizes the geometric mean period with area
   as the first tie-breaker. `area` minimizes cell area first.
   `efficiency` minimizes area times geometric mean period. Run the
   selected code-specific SDF on CAE through the lab launcher.

By default Waveflow tries up to three incremental plans, grants each
solver call 12 seconds, uses a 130 µm core and sweeps periods on a 100 ps
grid up to 25,600 ps. Change these with `--iterations`, `--time-limit`,
`--core-um` and `--step-ps`. Set `--margin-ps` to require additional timing
reserve. The period sweep is exhaustive on this grid for each measured
code. The physical search is bounded and can return different plans on
different runs.

A programmable winner includes `wave_strobe_presets.sv`, the controller RTL
and `interface.json` with input, output and drain timing relative to the raw
clock. Connect the [two-tap sensor and external clock source](../../../wave-array/calibration/strobe/README.md).
Hold the code stable throughout a burst. Drain and park the source low
before changing it. The controller requests the period and code together.
A fixed winner only needs the period presets and a single clock tree.

## Reproduce the comparison

```sh
make waveflow-check
python3 -B scripts/waveflow.py --benchmark
python3 -B scripts/waveflow.py --benchmark binary_dot --replay
```

The first command runs local tests and [checks the saved evidence](check.py).
The second searches all three blocks with independent answers. The third
rebuilds the control and a [saved winning plan](plans/) without solving
again. Omit the block name to replay all three. Each benchmark has a
directory named after the block in place of `design`.

The control rebuilds the existing delay plans for
[Hamming distance](../../examples/small_hd/results/plan.json),
[binary dot](../../examples/binary_dot/results/plan.json) and
[carry-save dot](../arithmetic/plans/csa5.json). These plans are excluded
from the new search. Both sides use the fastest passing period on the
same grid. The earlier interior-point policy chose 900/600/3500,
2900/1900/11300 and 3400/2100/12900 ps respectively. The table uses
TT/FF/SS order and computes throughput as one launch per period.

| Block | Fixed control (ps) | Selected (ps) | Capture codes | TT throughput change | Cell area (µm²) |
| --- | --- | --- | --- | ---: | ---: |
| Hamming distance | 800/600/3500 | 800/600/3500 | Fixed | 0% | 1071 → 1042 |
| Binary dot | 2700/1800/11000 | 2100/1300/9900 | 4/5/1 | +28.6% | 1167 → 1359 |
| Carry-save dot | 3100/2000/12500 | 2600/1600/12200 | 6/7/0 | +19.2% | 5087 → 4398 |

Rerouting the existing data plans with just the programmable clock gave
2300/1600/10400 ps on binary dot and 2800/1800/12000 ps on carry-save dot.
The combined search improved both typical periods further. At SS the
clock-only carry-save plan was 200 ps faster than the selected design.
The objective considers all three corners together.

Both dot products won on the first incremental plan. Their fixed-clock
versions missed SS. The binary dot used 42 data delay cells instead of 36.
The carry-save dot used 154 instead of 185. Before integrating the clock,
the incremental data routes retained 45 of 63 and 270 of 303 original cell
placements respectively. Hamming distance selected one-pass fixed capture.
A repeat matched its speed with 1071 µm², so the area reduction depends on
the particular plan.

The [results](results.json) include the candidate rankings, areas, codes
and run IDs. The [compressed evidence](evidence/) stores the programs,
gate summaries and pin checks. All six primary implementations and both
clock-only comparisons passed 10,000 launches per corner, 240,000 in all.
Each comparison uses identical input and expected-output words. The gate
bench checks the launch index, capture pins, clock pulses and annotations.
The controller and standalone strobe have [separate switching tests](../../../wave-array/calibration/strobe/README.md#run-the-regressions).

These are nominal SKY130 HD extractions with one SPEF per layout,
20 ps uncertainty, 20 ps internal guard, 5 ps jitter and 1000 ppm drift.
Cell area before fillers includes the routed clock trees and any strobe.
It excludes the sensor, controller and source. Check local variation,
source quality, external timing and loaded outputs before relying on these
settings in a larger design.

### Worst observed receiver spread

Each corner uses 9,999 consecutive input pairs plus four batches of
4096 directed search transitions. The table gives the widest single launch
in ps in TT/FF/SS order. The search reuses the same input words on both
designs, then mutates each layout's own extreme pairs. These are sampled
maxima for the nominal digital model.

| Block | Fixed control (ps) | Selected (ps) |
| --- | --- | --- |
| Hamming distance | 429.340/312.980/2434.262 | 455.016/296.880/2563.817 |
| Binary dot | 1797.899/1177.124/8810.740 | 1498.620/869.446/8182.779 |
| Carry-save dot | 2150.093/1280.968/11166.700 | 2097.008/1297.692/10894.590 |

Clock phase and register timing affect capture as well as spread. The
carry-save dot runs faster at FF despite a slightly wider observed wave.
The evidence files include the SDF path bounds, continuous sample results
and witness pairs for both layouts.

### Two additional binary-dot choices

The third incremental route also passes with fixed capture at
2300/1500/9900 ps and 1105 µm². It saves 5.3% area and increases TT
throughput 17.4% relative to the control. For more throughput, a separate
RTL-only search found a [56-cell delay plan](plans/binary_dot_fast.json)
at 1700/1100/8600 ps with codes 7/6/1 and 1380 µm². That gives 58.8%
more TT throughput for 18.3% more cell area. This second search had an
additional solver budget. Both the independent benchmark stream and
the generated RTL stream passed 10,000 launches per corner on this layout.

```sh
python3 -B scripts/waveflow.py --rtl examples/binary_dot/binary_dot.sv \
  --plan reports/waveflow/plans/binary_dot_fast.json
```

The [input pairs for ngspice](binary_dot_fast_pairs.csv) include the SS
transition `38cc6` to `35114`. All ten transitions cancel out in the settled
word, yet the first and last are 7397.387 ps apart. The nominal SDF path
bound is 8470.020 ps. See the [replay comparison](../wave_width/README.md).

The saved plan replaces the search and starts from the freshly routed
original. A plan from a later incremental round can produce a different
placement when applied directly to the original.

The SS setting illustrates why sampling the right launch matters. At
8300 ps and code 2 the next input drove bit 3 low 55.957 ps before
capture of launch 189. Both consecutive answers were 8. The negative
library hold check allowed that transition, but the simulated receiver
sampled 0. Waveflow now clamps each combined library check and uncertainty
to at least zero before selecting a setting. Code 1 at 8600 ps passes.
