# Calibrate four Hamming distance lanes

Use the [original RTL](../../../wave-array/rtl/small_hd.sv) and its
[port manifest](../../../wave-eda/frontend/small_hd.json) to try the
custom driver without a timing target or a planning margin. Each launch
compares two 12-bit words in four independent three-bit groups.
[vectors.py](vectors.py) follows the [RTL bench](../../../wave-array/tb/small_hd_tb.sv)
through all 4,096 mismatch patterns and then seeded random pairs.

## Reproduce the comparison

From `wave-lab`, run `python3 -B -m unittest discover -s examples/small_hd`
for two offline checks of the saved layouts, vectors, clock decisions,
VCS captures and replay hashes.

For a fresh run, follow the [lab setup](../../README.md#rebuild-the-arithmetic-experiment).
The [mixed solver](../../../wave-eda/balance/README.md) requires OR-Tools
CP-SAT. The saved run used `ortools==9.14.6206` with `protobuf==6.31.1`.
The optional [CUDA replay](../../README.md#compare-cpu-cuda-and-vcs-waveforms)
also runs the CPU model. Omit `--sensor DIR` to build a new sensor.

```bash
mkdir -p build
python3 -B examples/small_hd/vectors.py > build/small_hd.txt
python3 -B scripts/custom.py --rtl ../wave-array/rtl/small_hd.sv \
  --manifest ../wave-eda/frontend/small_hd.json --vectors build/small_hd.txt \
  --ss auto --strategy mixed --sensor ../wave-physical/build/sensor/monitor1 \
  --replay cuda
```

Inspect `build/custom_*/` for the plan, tables and CAE logs. The solver
can choose different edits at equal area. Each new route must pass the
timing screen before the driver starts VCS.

## How the target affects the repair

The [original route](results/original.json) has no usable period at any
corner. The slow-corner directional pulse floor of 3,305 ps rounds up to
3,400 ps on the 100 ps grid. Greedy planning misses hold at this target.
Using the mixed solver with [zero extra margin](results/zero_slack.json)
gave a 3,406–3,411 ps static interval, below the new 3,469 ps pulse floor.

With `--ss auto --strategy mixed` and no usable SS preset, the driver
reserves one grid step for endpoint slack. The solver charges that
margin on both sides of a pulse, so the driver raises the planning
target by two steps to 3,600 ps. This heuristic was added after the
zero-margin failure. The [16-cell plan](results/plan.json) then routed
with enough margin for a [3,500 ps SS preset](results/table.json).

## Launch spacing and area

Both designs accept one word per period. Periods below include the same
100 ps grid, 5 ps jitter allowance and 1,000 ppm drift. The registered
reference uses its fastest passing static timing point at each corner.
The wave design uses the sensor-selected preset and checks input timing.

| Design | Routed cells (µm²) | TT (ps) | FF (ps) | SS (ps) |
| --- | ---: | ---: | ---: | ---: |
| [Registered](../../reports/arithmetic/hd_pipe.json) | 1,172 | 900 | 600 | 4,300 |
| [Automatic repair](results/trial.json) | 1,071 | 900 | 600 | 3,500 |

The datapath saves 101 µm². A dedicated [sensor and controller](../../reports/calibration/README.md)
add 1,506 µm², bringing the total to 2,577 µm² before the external clock
source. The area saving therefore depends on sharing the calibration hardware.

[CAE VCS](results/measured.json) checked 10,000 consecutive launches
and four restart words per corner. [CPU and CUDA](results/continuous.json)
matched the D and Q traces. These three modeled corners do not establish
coverage of local variation or intermediate operating conditions.
