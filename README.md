# WavePipe lab

Run `python3 -B scripts/waveflow.py --rtl examples/binary_dot/binary_dot.sv`
to balance a registered region, route its clock options and verify the
selected implementation on CAE. The [Waveflow guide](reports/waveflow/README.md)
covers installation, custom inputs and the routed comparisons.
Add `--robust` for ±5% local variation across TT, FF and SS. The
[compact dot benchmark](reports/waveflow/variation/README.md) includes
a replayable 2.45 ns TT layout with 50 ps of reserve.
Use `--prepare-only` for a local [wave-width screen](reports/waveflow/README.md#screen-wave-width-locally)
with input pairs for ngspice.

The [4×4 weight-stationary array](reports/ws4/README.md) compares registers at every PE, at 2×2 and 4×4 group boundaries, and inside pipelined column dots.

The [signed INT8 systolic array](reports/int8/fast24/README.md) compares registered and single-rail multipliers in 2×2 arrays with 24-bit sums. Two lanes accept independent matrix streams at 1.6 ns between launches. Run `make int8-check` to verify the RTL and saved comparisons offline.

To [compile a surfing block from registered RTL](examples/surf_block/README.md),
run `python3 -B scripts/surf_block.py --example --auto --stop-after place`
from `wave-lab` with Python 3.10+, Yosys and a C++17 `g++`. Inspect the
proved logic, chosen cell graph and placement in the printed directory.
Omit `--stop-after place` to train a read phase and test new inputs in
ngspice. Add `--routed` to run OpenROAD and include extracted wiring.
For your own module, [search from RTL](examples/surf_block/README.md#search-from-rtl)
with `--explore --rtl design.sv`. The driver infers the ports, ranks
proved circuits and tests one implementation on reserved inputs.

The [2×2 tile](../wave-array/README.md) launches a matrix product every
clock. Each output sums four products of unsigned 4-bit operands. A
balanced layout lets the receiver capture all four 10-bit sums two edges
after launch, with the next input already in flight. In zero-delay RTL
the same register boundaries give one cycle of latency.

**Choose a layout by throughput, area and capture latency.** The
[Pareto comparison](reports/pareto/README.md) uses routed timing on the
same arithmetic. At typical delay on a 100 ps clock grid, the single-cycle
tile reaches 238 million tiles/s, the revised two-stage `pipe2d` reaches
417 million and the six-stage `pipe6` reaches 714 million. The three-wave
`tile_k3b` reaches 526 million with 5.7 ns capture latency, compared with
8.4 ns for `pipe6`. The three-wave timing window closes under ±5% delay stress.

The [historical two-cycle comparison](reports/decision/README.md) covers
`compact_cut15` and `tile_r3`. Their [matched power estimates](../wave-physical/power/TILE.md)
apply to that pair.

To try your own RTL, start with the [binary dot product](examples/binary_dot/README.md#rebuild-the-example).
Run `make binary-dot-check` from `wave-lab` with Python 3.10+ and Yosys.
It proves the arithmetic, checks 10,000 input and answer pairs, and verifies
the saved timing windows, clock settings and VCS results.
Use [`scripts/custom.py`](scripts/custom.py) with `--check-only` to validate
your own RTL, port manifest and vectors before routing. The same driver can
route the block, repair short paths, select clock periods and run VCS.
The [Hamming distance example](examples/small_hd/README.md) uses
`--ss auto --strategy mixed` to choose a repair target and planning margin
from the original route and the clock grid.
For the clock experiments, see [automatic selection](#automatic-clock-selection)
or [run the traveling-pulse demo](#run-the-surfing-demo).

## Replay the results offline

Keep `wave-lab`, [wave-eda](../wave-eda/README.md),
[wave-physical](../wave-physical/README.md), [wave-array](../wave-array/README.md)
and [wave-rv32](../wave-rv32/README.md) in one parent directory.
Run the commands below from `wave-lab` with Make and Python 3.10+. They
verify saved results offline. To reroute and simulate, see
[the rebuild instructions](#rebuild-the-arithmetic-experiment).

```sh
make pareto-check
make pareto-view
make decision-check
make surfing-check
make single-rail-check
make calibrated-check
make pvt-check
make variation-check
make demo-check
make arithmetic
```

Open `build/pareto.html` to compare area, latency and throughput per area.
The exploratory frontier includes surfing bursts by default. Choose
**Routed only · STA + VCS** for settings with passing SDF streams.
Switch to **±5%** to require extra static margin at those settings.
Enable **Conventional waves** on the 1 ps grid to see the narrow
three-wave window on `tile_k3d`. Open **All TT bursts and footprint estimates** for the
[component area comparison](../wave-physical/surfing/area/COMPACT.md).
Use `make refresh-views` to verify the archives and rebuild all three viewers.
Open the [RV32 timeline](traceview/rv32/README.md) to compare issue, stalls and forwarding on the same instruction streams.
Keep the adjacent revision files for automatic refresh of Pareto and surfing pages.
After changing the circuit evidence, use `make record-views` to recompute
both [comparison archives](reports/pareto/README.md) and rebuild the pages.
The HTML files also work on their own.

### Compare arrival times across a logic tree

The [latency study](reports/dispersion/README.md) follows individual
signals through dot products and signed multipliers. It compares surfing,
wave pipelines, registers and combinations of the three. Each plot shows
which signals contribute to the timing range.

Run `make dispersion-check` to verify the saved tables. With NumPy and
Matplotlib installed, `make dispersion-view` creates the interactive
`build/dispersion.html` and the captioned figures in
`build/dispersion/timing-dispersion.pdf`.

### Follow a traveling timing pulse

In [wave surfing](https://www.cs.ubc.ca/~mrg/mypapers/micro03.pdf), a
timing pulse travels alongside the data and speeds up gates as it passes.
Winters and Greenstreet applied this to a [multiplier](https://www.cs.ubc.ca/~mrg/mypapers/async02a.pdf).
Here, pairs of inverters distribute the clock edge to local pulse shapers
in a [two-bit adder](../wave-physical/surfing/arithmetic/README.md),
a [dot product and a 2×2 tile](../wave-physical/surfing/tile/README.md).

Run `make surfing-view` and open `build/surfing.html` in a browser.
In the [waveform viewer](traceview/surfing/README.md), press **Play** on
**5-stage adder · RC** to follow a launch through the extracted wiring.
Select the TT dot product and **Show overlap** to see two words in flight.
Launch 2 stores the result 333. For the 2×2 tile, compare **TX4 · 460 ps**
with **Compact · 480 ps**. Launch 2 finishes encoding 35.113 ps before the
first output of launch 0 in TX4, so three words overlap. In the compact
circuit that output arrives 363.947 ps before launch 2 finishes encoding.

Open **Bit 8 failures** and compare the [fast-corner run](../wave-physical/surfing/tile/dot4_ff.json)
with the [wider inverters](../wave-physical/surfing/tile/repair/dot4_ff.json).
At 700 ps, the original circuit held the previous bit and stored 644
instead of 900. The wider inverters restored all four results at the
same period. **TT · directed** shows two [missed pulses at 1,000 ps](../wave-physical/surfing/tile/witness/dot4_tt.json).
The [repaired chain](../wave-physical/surfing/tile/witness/dot4_tt_repair.json)
passed all eight words in that test.

`make surfing-check` verifies the saved
[area, throughput and variation comparison](reports/surfing/README.md).
For a fresh simulation, [run the surfing demo](#run-the-surfing-demo).

### Optimize a single-rail dot

The [single-rail compiler](../wave-physical/surfing/single_rail/GENERIC.md)
starts from combinational RTL. Run `make single-rail-generic-check` to
test the compiler and verify the saved kernel comparisons.

Run `make single-rail-check` from `wave-lab` with Python 3.10+, NetworkX,
SciPy and the sibling `wave-physical`, `wave-array` and `wave-eda` checkouts.
It runs the single-rail tests, checks archived dot trials including
rejected schedules, recomputes source load estimates and verifies the
split-carry tile's route, arithmetic and timing at 1,700 and 1,550 ps.
Optional tests use Yosys, ABC and OpenSTA when available. The archive
checks work offline without a PDK or OpenROAD build.

The [optimizer](../wave-physical/surfing/single_rail/OPTIMIZE.md) searches
for a launch interval near 1 ns on the unsigned four-product dot.
The [results](../wave-physical/surfing/single_rail/RESULTS.md) give the
measured intervals, energy, area and first failing checks. Compare the
interval between launches with the delay from launch to read. A second
word can enter the dot while the first is still in flight.

### Automatic clock selection

The [preset generator](../wave-eda/calibration/README.md#generate-and-verify-the-sensor-table)
uses extracted timing to choose periods offline. At startup a 100 MHz
reference clocks a [two-tap sensor](../wave-physical/sensor/README.md)
with 21 delay cells and four inverters. The [controller](../wave-array/calibration/README.md)
checks both probe polarities and requests one of three presets. The
[closed-loop bench](../wave-physical/closedloop/README.md) models the
external clock source and waits for lock before launching data.

`make calibrated-check` compares the [saved layouts](reports/calibration/README.md).
The original calibration example, `tile_cm3100`, uses [288 delay cells](../wave-eda/balance/README.md#check-a-mixed-plan-on-the-compact-dot-product-and-tile)
across four dot products. At each corner, VCS and
[CPU/CUDA replay](../wave-eda/replay/results/auto_tile_cm3100.json) agreed
on all 40 receiver bits for 10,000 consecutive launches and four more
after drain and recalibration.

The [extra process, voltage and temperature tests](reports/calibration/pvt/README.md)
show a limit of this three-point calibration. At −40 °C and 1.60 V,
the slow cells gave the same sensor readings as the typical corner.
The two points have no common two-cycle period for `tile_cm3100`.

`make pvt-check` verifies both the original failures and the four-tap
results. The four-tap controller passed VCS at the 14 points used to fit
its presets and blocked startup at two lower supplies. Gaps remain between
samples. Run `make pvt-view` and open `build/pvt.html` to compare the clock
requests with timing windows for the tile and binary dot product.
Select **TT vs. SS** in the [viewer](traceview/pvt/README.md) and switch
**Controller** to **Four taps** to see how the longer measurement
distinguishes those two points. `make pvt-proof` checks the [decoder and
handshake](../wave-array/calibration/pvt/README.md) with Yosys.

| 2×2 tile | Routed area | Typical | Fast | Slow |
| --- | ---: | ---: | ---: | ---: |
| `tile_cm3100`, compact wave | 12,075 µm² | 3200 ps | 2100 ps | 12,400 ps |
| `tile_cm2700`, faster wave | 12,271 µm² | 2800 ps | 1800 ps | 10,700 ps |
| `compact_cut15`, same arithmetic with midpoint registers | 10,453 µm² | 3000 ps | 1900 ps | 12,800 ps |
| `tile_joint2`, first calibrated layout | 20,425 µm² | 4800 ps | 3100 ps | 18,200 ps |

`tile_cm3100` uses 40.9% less cell area than `tile_joint2` and
15.5% more than `compact_cut15`. Adding the separately routed
[sensor, controller and bridge](reports/calibration/README.md#clock-and-area-accounting)
brings it to 13,581 µm², excluding the external clock source and wiring
between blocks. The registered tile can use one period across corners.
The compact wave also passed at [24,300 ps](reports/calibration/tile_cm3100/fallback.json)
across corners with **one-cycle capture**. That changes the result index
and requires different validity timing from the two-cycle controller.

`make calibrated-check` also tests the [input hold constraint](reports/calibration/launch/README.md).
At the slow corner, `tile_cskew2` needs a 13,330 ps period on the 10 ps grid.
The coarser 100 ps grid has no legal setting.

The [Hamming distance example](reports/calibration/example/README.md)
uses the same controller with different presets. It compares a gated clock
with a [free-running bridge](../wave-physical/clock/fast/README.md) that
advances the datapath during idle cycles. `make fast-clock-check` verifies
the bridge timing budgets and proves the read protocol.

The [oscillator replay](reports/calibration/oscillator/README.md) uses
measured clock edges from ngspice in a separate VCS run of the routed tile.
All 206 products arrived two edges after launch. At the slow corner the
longest period missed the ±5% variation hold bound by 126 ps.

### On-chip variation

`make variation-check` tests what a two-tap reading can miss. At the slow
corner, shortening early paths and lengthening late ones gives a
[modeled tolerance](reports/variation/README.md) of ±4.746% for
`tile_cm3100` and ±1.1683% for `tile_cm2700`. In a separate
[spatial test](../wave-eda/variation/SPATIAL.md), speeding up one half by
5% and slowing the other by 5% leaves the `tile_cm3100` preset inside its timing
window. The faster layout loses its window. These synthetic tests cannot
predict manufacturing yield.

For ±5% data delay and 20 ps extra clock skew, the
[alternate preset table](../wave-eda/calibration/README.md#reserve-margin-for-on-chip-variation)
selects 3100, 2000 and 12,500 ps on `tile_cm3100`. Only the last code
passes at the slow corner. The [closed-loop run](reports/calibration/tile_cm3100/ocv/measured.json)
used those periods with nominal cell delays.

Run `python3 -B reports/variation/render.py` and open `build/variation.html`
to see how a local speed change lets the next word overwrite bit 16 on
`tile_joint2`. The viewer also compares [wave surfing](../wave-eda/variation/SURFING.md)
with fixed delays. That model uses the measured response of a
[pulse-assisted gate](../wave-physical/surfing/README.md) in ngspice.
The routed tile uses ordinary standard cells.

### Single-kernel controls

`make demo-check` verifies one [carry-save dot product](reports/arithmetic/README.md)
with 44 delay cells (`csa2`). In [VCS](reports/arithmetic/gates/csa2.json)
edge `n` captured launch `n − 2` at 3000 ps TT and 2000 ps FF, but `n − 1`
at 9000 ps TT. [CPU and CUDA replay](../wave-eda/replay/results/csa2.json)
matched all 191,362 receiver D changes and 300,000 sampled bits.

`make arithmetic` recomputes the comparison with `cut`, the registered
pipeline with a 22-bit midpoint, and the other layouts. The slack columns
use the registered period. Setup, internal separation and pulse limits at
50% clock duty set the minimum period. Next-wave hold sets the maximum.

| SKY130 HD cell corner | `cut` minimum | `csa2` zero-phase window | `csa4` tested period |
| --- | ---: | ---: | ---: |
| Typical (TT) | 3444 ps | 2885–3145 ps | 3200 ps |
| Fast (FF) | 2069 ps | 1816–2028 ps | 2000 ps |
| Slow (SS) | 15682 ps | Empty (12588 > 10998 ps) | 12450 ps |

* **Smaller layout.** The `csa2` demo uses 3676 µm² versus 3739 µm² for
  `cut`. At TT the [directional pulse check](../wave-physical/gate/inertial/README.md)
  flags possible cancellation on two branches at 3000 ps and none at
  [3050 ps](reports/arithmetic/gates/csa2_3050.json).
  Both periods passed the gate test.
* **Per-corner tuning.** The [greedy balancer](../wave-eda/balance/README.md#target-the-slow-corner)
  added 141 delay cells for `csa4`. [VCS](reports/arithmetic/gates/csa4.json)
  and [CPU/CUDA replay](../wave-eda/replay/results/csa4.json) matched 10,000
  two-cycle launches per corner. All three periods beat `cut` at their
  respective corners, at a cost of 24.3% more pre-filler area (4649 µm²).

Neither wave layout has a common period. Each uses one
extracted interconnect model across corners, 20 ps uncertainty per check
and a 20 ps guard at each wave logic output. The [original controls](reports/sky130/README.md)
preserve the unmodified dot product, shifter and parity experiments.

The [Hamming-distance kernel](reports/arithmetic/README.md#timed-gate-evidence)
shows why gate simulation matters. The `hd25cbm` layout passed 10,000
two-cycle launches per corner at 800 ps TT, 500 ps FF and 3300 ps SS.
At 3900 ps SS the `hdall50` layout
[filtered a pulse](../wave-physical/gate/README.md#trace-a-filtered-pulse)
and returned a wrong bit for launch 198, inside its predicted window.

## Run the surfing demo

Run `make surfing` with ngspice built with KLU, a C++17 compiler and
`flock`. The first run downloads pinned SKY130 models. The
[demo](scripts/surf_demo.py) simulates all 16 input pairs of the two-bit
adder in ngspice. Open `adder.html` in the printed `build/surfing_*/`
directory to inspect the voltages.

The CPU replays 10,240 tile launches at a 1,000 ps period using pulse
measurements from the typical corner (TT). **A successful demo reproduces
the overlap failure** in the middle row. All predicted output bits match,
but two input pulses at XOR 1961 first fall short of the required overlap
on launch 162. Some events fall outside the measured phase range.
The [tapered chain](../wave-physical/surfing/pulses/README.md) uses larger
inverters after the first two pairs.

| Cell timing | Timing chain | Launches passing all checks | Minimum overlap margin |
| --- | --- | ---: | ---: |
| [Isolated cells](../wave-eda/surfing/native/results/bursts.json) | Original | 10,240 | +34.19 ps |
| [Fit to connected cells](../wave-eda/surfing/native/results/fitted.json) | Original | 8,192 | −34.53 ps |
| [Fit to connected cells](../wave-eda/surfing/native/results/tapered.json) | Tapered | 10,240 | +12.54 ps |

The run directory holds `replay.json`, `fitted.json` and `tapered.json`
in table order.

For separate transistor simulations, run `make surfing-add2`,
`make surfing-dot4` or `make surfing-tile`. Each prints a fresh directory
under `../wave-physical/build/surfing/`. The [full tile simulation](../wave-physical/surfing/tile/README.md#reproduce)
can take over an hour. It uses the [`v1b` tile](../wave-physical/surfing/tile/v1b/tile.json)
at TT with a 1,000 ps period. Its 1,936 dual-rail logic gates share four
timing chains grouped by output, each with 0.95 µm inverter NMOS devices.
The six launches checked all 240 stored bits. Use
`make surfing-tile TILE_VARIANT=v1` for the original timing trees.

## Rebuild the arithmetic experiment

Fresh runs need Bash, Yosys with ABC, OpenSTA
(`sta`), OpenROAD, [CAE access](#run-vcs-on-cae) and the
[CUDA replay tools](#compare-cpu-cuda-and-vcs-waveforms).
Set these paths for the local installation or substitute equivalent builds.
The [routing guide](../wave-physical/route/README.md) describes the
floorplan, libraries, clock tree and extraction model.

```sh
export OPENROAD_ROOT="$HOME/Desktop/AccumulatorEvaluation/OpenROAD"
export OPENROAD="$OPENROAD_ROOT/build/bin/openroad"
export SKY130HD="$OPENROAD_ROOT/test/sky130hd"
export GPURTL="$PWD/../../GPURTL"
yaml_dir="$HOME/Desktop/SiliconBadgers-rtl-ppa/build/ppa/yaml-build"
export LD_LIBRARY_PATH="$yaml_dir${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
```

### Calibrated tile

Run `make calibrated` to repeat the [original `tile_cm3100` experiment](scripts/calibrated.py)
or `python3 -B scripts/calibrated.py --layout tile_cm2700` for the faster tile.
For the ±5% delay model, run `python3 -B scripts/calibrated.py --ocv-ppm 50000`.
This rebuilds the timing bounds in `preflight/bounds.json` before selecting the clock presets.
The script routes the tile and sensor, builds the preset table and runs
the closed-loop bench on CAE. It compares
CPU and CUDA replay with the receiver logs. The printed
`build/calibrated_*/` directory contains `table.json`, `area.json`,
`continuous.json` and `traceview.html`. Open the
[viewer](traceview/README.md#inspect-an-automatically-selected-clock)
and expand **Clock history** to inspect the tap readings,
lock, drain and restart. After an interrupted CAE or replay step, use
`python3 -B scripts/calibrated.py --resume build/calibrated_ID` with the
actual run directory.

### Single dot product

| Command | How the demo chooses the delay cells |
| --- | --- |
| `make demo` | Apply the [saved repair](reports/arithmetic/plans/csa2.json) to the matching netlist. |
| `python3 -B scripts/demo.py --regenerate` | Route the unmodified kernel and run the [automatic path balancer](../wave-eda/README.md#balance-the-carry-save-dot-product) at 3000 ps TT. Requires NumPy and SciPy 1.9+. |

Both commands prove the arithmetic, route the repair in a new build and
compare extracted timing with the saved `cut` baseline. They run the
fixtures and gate bench on CAE and check CPU and CUDA replay against VCS.
Open the printed `build/demo_*/` directory for `comparison.json`,
`continuous.json`, `traceview.html` and links to the builds and logs.
`--regenerate` also saves `plan.json`, `estimate.json` and `measured.json`
so you can compare the predicted and extracted slacks.

Run physical jobs sequentially. `make trials` collects the full set of
[local arithmetic builds](reports/arithmetic/README.md) into `build/trials/`.
For the original six controls, `make route` replaces their generated builds
in `../wave-physical/build/` and writes `build/routed.json`. Use `make mapped`
for an ideal-clock estimate or `make compare` to read existing routes.

## Check the 800GBASE-R FEC link

Run from `wave-lab` with the sibling checkouts, Python 3.10+ and Yosys.
`make fec-check` runs the reference tests and RTL proofs and regenerates
the expected traces offline. `make fec-proof` adds the generated coefficient,
product, fold and scheduling proofs. `make fec-transfer` checks the archived pulse
profiles with NumPy and PyTorch on the CPU. `make fec-view` writes `build/fec.html` with
the banked and striped receiver schedules. Both use the
[same coded stream](../wave-array/surfing/fec/README.md).

For a fresh CAE run, use the [SSH setup below](#run-vcs-on-cae).

```sh
make fec-vcs-smoke     # 1,091 launches per kernel and nine complete words per stream
make fec-vcs-all       # Fetch missing IEEE tables and run the RTL and timed suites
```

Use `make wave-fec-link` or `make wave-fec-striped` for one integrated
benchmark. Both check 152 codewords with a continuous run of 544 transfers.
The [bench guide](../wave-array/surfing/fec/bench/README.md) lists the
stimulus, evidence and timing assumptions. The 664.0625 MHz link clock
is a throughput target. The CAE checks verify function and event order.

## Run VCS on CAE

The [launcher](scripts/cae.sh) needs SSH access to
`ztaylor6@best-linux.cae.wisc.edu`, tar, `flock` and GNU coreutils. One SSH
ControlMaster keeps staging, compilation, simulation and log retrieval on
the same machine. The [VCS helper](scripts/vcs.py) runs through
`synopsys-run` with `synopsys/vcs-mx/2026.03` and requires
`Y-2026.03_Full64`.

Use `make vcs` for the RTL benches and replay fixtures, or `make gate` for
the four routed parity controls. Run `./scripts/cae.sh wave-clock` for
the clock controller alone. After [preparing the tile and sensor](../wave-physical/closedloop/README.md),
run `./scripts/cae.sh wave-closedloop TRIAL` with the prepared directory
name under `../wave-physical/build/gate/`. The controller selects the period.

`make surfing-vcs` checks 10,000 settled dual-rail tile results against
the registered tile. `make surfing-optimized-vcs` repeats the check on
the [three optimized variants](../wave-array/surfing/OPTIMIZED.md).
These runs verify arithmetic. Use ngspice for pulse timing.

To run the [arithmetic bench](../wave-physical/gate/README.md#run-a-routed-arithmetic-trial)
separately, start with the `csa2` route from the [full trial set](reports/arithmetic/README.md#replay-and-regenerate).

```sh
python3 -B ../wave-physical/gate/trial.py \
  ../wave-physical/build/trials/csa2/route/dot4csa_wave csa2 \
  tt:3000:2 ff:2000:2 tt:9000:1
./scripts/cae.sh wave-gate csa2
./scripts/cae.sh wave-fixtures
```

Keep both run paths for replay. Each test writes `summary.log` and tool
logs to the design's `build/vcs/run.*/`. Gate checks add `pin_checks.json`.
For a custom gate trial, the launcher verifies the hash, width and 10,000
rows of `vectors.hex`, then saves the file beside the logs.
Failed simulations, log transfers or checks return a nonzero status.
After an SSH timeout inspect `connect.log` and retry the affected command.

## Compare CPU, CUDA and VCS waveforms

The [continuous simulator](../wave-eda/replay/README.md) carries delayed
events and pending pulse cancellations across clock edges. Use C++17,
`nvcc`, a CUDA GPU and the GPURTL source checkout. Keep `SKY130HD` and
`GPURTL` set as above. Replace `run.GATE` and `run.FIXTURES` with the run
names printed by `wave-gate` and `wave-fixtures`. The viewer needs only
Python and the checked gate logs.

```sh
logs=../wave-physical/build/vcs/run.GATE
fixtures=../wave-physical/build/vcs/run.FIXTURES
make continuous TRIAL=csa2 LOGS="$logs" FIXTURES="$fixtures"
python3 -B traceview/render.py "$logs"
```

Look for zero trace and sample errors in `build/continuous_csa2.json`.
Open `build/traceview.html` in a browser. In the [receiver
viewer](traceview/README.md) select **Next differing bit** at TT 3000 ps,
then switch to TT 9000 ps. At the same receiver edge `n`, the longer period
allows launch `n − 1` to replace `n − 2`.

For parity use its gate logs and omit `TRIAL`. The separate `make replay`
target checks the existing GPURTL binaries on their tiny fixture.

## Local checks and project guides

Run `make check` with Bash, Make, Python 3.10+ and Yosys for unit tests,
structural checks and bounded RTL proofs. Optional tests skip when their
inputs are missing.
Use `make surfing-tests` for the surfing unit tests and
`make surfing-proof` for the Yosys checks on the generated arithmetic.

For the [surfing RV32 cores](../wave-rv32/surfing/README.md), run the
following targets from `wave-lab/` with all five sibling checkouts,
Python 3.10+, Make and Yosys. They work offline without a PDK, a RISC-V
compiler or prior build outputs.

| Command | Checks |
| --- | --- |
| `make rv32-surf-check` | Check graph selection, prove the arithmetic interfaces, replay the [DOT8 programs](../wave-rv32/tb/rv32_surf_dot8.md), [control traces](../wave-rv32/tb/rv32_surf_control.md), [PC-only latch events](../wave-rv32/surfing/pc_only/bench/README.md) and [CPU timeline](traceview/rv32/README.md), and verify saved timing results. |
| `make rv32-surf-proof` | Prove the arithmetic at four latencies and run the [bypass and 26-step CPU proofs](../wave-rv32/formal/surf.ys). |
| `make rv32-surf-extended` | Add the [retimed](../wave-rv32/formal/retimed/README.md), [DOT8](../wave-rv32/formal/dot8/prove.py), [target](../wave-rv32/formal/control/prove.py), [logic](../wave-rv32/formal/ops/README.md), [PC-only](../wave-rv32/formal/pc_only/README.md) and [two-slot](../wave-rv32/formal/pc_board/README.md) controller proofs and fault injections to the checks above. |

Allow about 2.6 GB of memory for the bounded CPU proof and several minutes
for the extended checks. To collect fresh traces, use the
[RV32 CAE regression commands](../wave-rv32/tb/rv32_surf.md).

* Set `SKY130HD` for TT netlist equivalence. Routed replay tests also use
  GPURTL's readers and the generated parity SDFs.
* Install NumPy for spatial sampling, SciPy 1.9+ for the optimizer tests
  and a C++17 `g++` for queue tests.
* Map the controls for pin checks against the physical builds. Run
  `make mapped-regions` to trace each receiver back to its launch bits.

OpenSTA (`sta`) is needed for timing extraction, path balancing, gate
export and power estimates. The [plan](PLAN.md) describes the eight work
areas. See the [research memo](research/feasibility.md) for silicon precedents.

| Lane | Guide |
| --- | --- |
| A | [Define a region and map its pins](../wave-eda/frontend/README.md) |
| B | [Solve timing windows](../wave-eda/timing/README.md), [balance paths](../wave-eda/balance/README.md) and [test clock settings](../wave-eda/calibration/README.md) |
| C | [Route and extract a trial](../wave-physical/route/README.md) and [verify the edited netlist](../wave-physical/equiv/README.md) |
| D | [Replay delayed events on CPU and CUDA](../wave-eda/replay/README.md) |
| E | [Validate receiver edges with SDF and VCS](../wave-physical/gate/README.md) and [estimate energy at equal throughput](../wave-physical/power/README.md) |
| F | [Compare arithmetic kernels](../wave-array/README.md) and [inspect the routed 2×2 tile](reports/arithmetic/README.md#four-dot-products-on-a-shared-input-bank) |
| G | [Reserve output storage before launch](../wave-array/elastic/README.md) |
| H | [Compare RV32 commits with a registered two-cycle shifter](../wave-rv32/README.md) |
