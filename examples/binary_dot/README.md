# Calibrate a new wave block

[Binary dot](binary_dot.sv) accepts two eight-bit words and a three-bit bias
every clock. It counts matching bit positions and adds the bias. All inputs
are unsigned, so the result ranges from 0 to 15. For example, `a = 0xaa`,
`b = 0x55` and `bias = 7` give 7. Changing only `a` to `0x55` gives 15.

The RTL has a launch bank, combinational logic and a capture bank. Zero-delay
RTL returns the previous launch. At the selected physical periods, the receiver
captures launch `n` on edge `n + 2`. A new word enters on edge `n + 1`.

From `wave-lab`, run `make binary-dot-check` with Python 3.10+ and Yosys.
It checks the structure, [proves the arithmetic](proof.ys) for arbitrary input
bits, regenerates the vectors and rechecks the saved timing windows, clock
tables, VCS summaries and replay trace hashes offline.

## What changes with a new design

1. Supply synthesizable RTL with one rising-edge `clk` and a top ending in
   `_wave`. Keep enable, reset, validity and stall handling outside the data path.
   List whole ports in a [frontend manifest](binary_dot.json). Here `--bits 19 4 0`
   means 19 launch flops, four capture flops and no midpoint flops.
2. Supply two port-width headers followed by 10,000 hexadecimal input and
   answer pairs. The first port in each manifest list occupies the low bits.
   For this example the input word is `{bias, b, a}`. [vectors.py](vectors.py)
   covers all 72 count and bias pairs, walking bits and seeded random inputs.
   The bench repeats the first four rows after recalibration.

   ```text
   launch a:8 b:8 bias:3
   capture result:4
   0ff00 0
   7ffff f
   755aa 7
   05555 8
   ```

3. Route the new top. If even one corner has no valid two-cycle period, repair
   the paths or change the logic. A different clock code cannot fix an empty
   window. Rebuild the table after any change to the layout or timing inputs.

## Rebuild the example

Run the [custom design driver](../../scripts/custom.py) from `wave-lab`.
Start with `--check-only` to validate the RTL boundary and vector format
using Python and Yosys.

```bash
mkdir -p build
python3 -B examples/binary_dot/vectors.py > build/binary_dot.txt
python3 -B scripts/custom.py --rtl examples/binary_dot/binary_dot.sv \
  --manifest examples/binary_dot/binary_dot.json --vectors build/binary_dot.txt \
  --ss 11500 --slack 850 --check-only
```

After the [lab tool setup](../../README.md#rebuild-the-arithmetic-experiment),
remove `--check-only` to route, try one repair if needed, select the clock
presets and run VCS on CAE. Use `--prepare-only` to stop before CAE. Inspect
the printed `build/custom_*/` directory for the original and repaired tables.
When trying another block, omit `--ss` and `--slack` first to see whether
the original route works.

For a starting target, replace `--ss 11500` with `--ss auto`. The planner
uses the original slow-corner preset if available. Otherwise it rounds the
highest timing, pulse and directional limit up to the clock grid. Here
`--ss auto --slack 850` targets 11,600 ps and produces the same 36-cell
repair. The new extraction selects 11,300 ps at SS.

Use `--sensor DIR` to reuse a routed sensor with `results.json` and `gate/`
from the same build. Add `--replay cpu` or `--replay cuda` to
[compare against VCS](../../README.md#compare-cpu-cuda-and-vcs-waveforms).
The CUDA option runs both backends and saves `continuous.json` in the run directory.

## Run individual steps

To inspect each stage separately, run the following blocks in one Bash shell
from `wave-lab`. Each run uses fresh trial names. The
[custom gate adapter](../../../wave-physical/gate/README.md) reads the
manifest and vectors directly.

### 1. Check the boundary and route the original

```bash
set -euo pipefail
ex=$PWD/examples/binary_dot
eda=$PWD/../wave-eda
phys=$PWD/../wave-physical
mkdir -p build
work=$(mktemp -d "$PWD/build/binary_dot_XXXXXXXX")
name=${work##*/}
top=binary_dot_wave
trials=$phys/build/trials
python3 -B "$eda/frontend/check_wave.py" "$ex/binary_dot.json" "$ex/binary_dot.sv"
python3 -B "$ex/vectors.py" > "$work/words.txt"
head -6 "$work/words.txt"
python3 -B "$phys/scripts/trial.py" --name "${name}_base" --top "$top" \
  --rtl "$ex/binary_dot.sv" --bits 19 4 0
```

At TT the [original route](results/original/trial.json) needs at least
2451 ps between launches for internal separation. The next word can reach
`result[0]` too soon at any period above 605 ps. The [timing rows](results/original/timing.json)
identify the limiting nodes as `_68_/Y` and `_69_/D:fall`. The
[original table](results/original/table.json) has zero presets because
all three corners fail timing.

### 2. Balance the branches and reroute

The [planner](../../../wave-eda/balance/README.md#target-the-slow-corner)
targets 11,500 ps at SS with 850 ps of planning margin to allow for
rerouting. Use your own timing bounds to choose a target for a different
design. The clock selector uses the **new extraction** to choose the
operating periods.

```bash
(cd "$eda" && python3 -B -m balance --build "$trials/${name}_base" --top "$top" \
  --strategy greedy --ss 11500 --slack 850 --out "$work/plan.json") > "$work/estimate.json"
python3 -B "$phys/scripts/trial.py" --name "$name" --top "$top" \
  --rtl "$ex/binary_dot.sv" --bits 19 4 0 --plan "$work/plan.json"
python3 -B "$eda/frontend/check_wave.py" "$ex/binary_dot.json" \
  --mapped "$trials/$name/$top/mapped.json" --out "$work/mapped.json"
```

The [plan](results/plan.json) adds 36 delay cells at 19 load pins.
The [rerouted block](results/trial.json) occupies 1167 µm² before fillers,
up from 805 µm². Both figures exclude the sensor and clock controls.

### 3. Generate presets and let the sensor select one

Use a [routed sensor](../../../wave-physical/sensor/README.md#rebuild-or-replay)
with the same libraries and timing assumptions. To reuse one, set `sensor` to
its build folder and skip `sensor/build.py`. Keep `results.json` and `gate/`
from the same build.

```bash
sensor=$phys/build/sensor/$name
python3 -B "$phys/sensor/build.py" "$name"
route=$trials/$name/route/$top
gate=$phys/build/gate/$name
python3 -B "$phys/gate/trial.py" "$route" "$name" --preflight \
  --manifest "$ex/binary_dot.json" --vectors "$work/words.txt"
python3 -B "$eda/calibration/autotune.py" "$route" --gate "$gate" \
  --sensor "$sensor/results.json" --launch-aware > "$work/table.json"
python3 -B "$phys/closedloop/prepare.py" "$gate" "$sensor/gate" \
  "$work/table.json" "auto_$name"
./scripts/cae.sh wave-closedloop "auto_$name"
```

The [selector](../../../wave-eda/calibration/README.md) searches a 100 ps grid,
checks clock duration errors and pulse limits, and picks the period with
the most remaining margin per sensor reading. `--launch-aware` includes both
transitions at every input flop. The bench drives the next word half a period
after the rising edge at capture bit zero. Check that schedule against your
own interface. If the selector exits 1, inspect `errors` and `scenarios` in
`$work/table.json` before preparing the bench.

The [saved table](results/table.json) needs three settings because the
static windows have no common period.

| Corner | Static window (ps) | Rising / falling taps | Code | Selected period (ps) |
| --- | ---: | --- | ---: | ---: |
| TT | 2611–3203 | `01` / `10` | 2 | 2900 |
| FF | 1701–2097 | `11` / `00` | 1 | 1900 |
| SS | 10909–11727 | `00` / `11` | 3 | 11300 |

The [controller](../../../wave-array/calibration/README.md) reads the taps
on a 100 MHz reference and requests a code. The external source sees only the
request and code. The corner selects the SDFs. In the printed CAE directory,
look for three simulation passes and three pin checks in `summary.log`.
[VCS](results/measured.json) passed 10,000 consecutive launches at each
corner, drained, recalibrated and passed four more. A one-cycle prediction
disagreed on 9034 of 9998 overlapping comparisons per corner.
[CPU and CUDA replay](../../../wave-eda/replay/results/auto_binary_dot.json)
agreed with the receiver traces.

### What this demonstrates

The [bench](../../../wave-physical/closedloop/README.md#limits-of-the-model)
uses routed delays for the datapath and sensor, RTL for the control and
bridge, and a modeled clock source and gate. The falling-edge gate samples
the bridge outputs after a half-cycle. At FF the shortest guarded high phase
is 944 ps. The [separate bridge route](../../../wave-physical/clock/README.md#check-the-interface)
takes up to 484 ps with ±5% delay variation. Allowing 20 ps uncertainty
leaves 440 ps for wiring, gate logic, setup and skew. The integrated clock
path still needs physical timing checks. These three library points share
one extracted interconnect model per layout. They do not establish safe
operation between readings or under local variation.
