# Select a clock for three waves on one 2×2 tile

The [measured run](measured.json) paired the routed `tile_k4` compact
tile with the routed [two-tap monitor](../../../../wave-physical/sensor/).
Each corner passed **10,000 consecutive products**, stopped, measured
again and passed four more. K is the capture index. Despite the layout
name, this trial captures launch n at **n+3**.

| Anchor | Rise / fall | Code | Guarded interval (ps) | Legal 100 ps settings | Selected (ps) | M tiles/s | 3T (ns) |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: |
| TT | `01` / `10` | 2 | 2266–2522 | 2300, 2400, 2500 | 2300 | 434.8 | 6.9 |
| FF | `11` / `00` | 1 | 1452–1594 | 1500 | 1500 | 666.7 | 4.5 |
| SS | `00` / `11` | 3 | 8918–9036 | 9000 | 9000 | 111.1 | 27.0 |

The [solver](../../../../wave-eda/calibration/) picks the fastest legal
code at each anchor. It checks three short periods for setup, two long
periods for hold, launch pins, internal separation, directional data pulses
and clock widths. The guard is 5 ps plus 1000 ppm rounded up per full
or half period, with 20 ps timing uncertainty. The table shows the
[independent 1 ps sweep](../../../../wave-eda/variation/pareto/) and the
matching [discrete presets](table.json). Only the selected nominal periods
ran here. There is no common fixed period.

**±5% closes all three windows.** With independent early and late delay
bounds and 20 ps extra differential skew, TT requires at least 2385 ps
for setup and at most 2382 ps for hold. FF requires 1531 ps and allows
1502 ps. At SS the directional pulse limit conflicts with hold. These
zero-phase failures persist on a 1 ps grid. A monitor signature cannot
resolve unobserved local delay changes.

## What one launch does

The [packed word](../../../../wave-physical/gate/trial.py) carries two
rows in bits 31–0 and two columns in bits 63–32. Each vector has four
unsigned 4-bit lanes. Lane i of row r starts at bit `16*r + 4*i` and
lane i of column c at `32 + 16*c + 4*i`. Their dot product occupies
10 bits starting at `10*(2*r+c)`. All four sums fit without saturation
since `4 × 15 × 15 = 900`. The rate counts one tile per period after
fill, excluding calibration and drain.

The [controller](../../../../wave-array/calibration/wave_clock.sv) probes
on the 10 ns reference in both directions. Only its request and code
reach the modeled external clock. The corner define selects the tile
and sensor SDFs. The [bridge extension](../../../../wave-physical/closedloop/three/)
keeps the two-stage run synchronizer and widens the pending register
to three bits. Four pulses follow the last enabled launch, allowing
the n+3 capture to be read on n+4. The controller and bridge run as
RTL. The clock source and falling-edge gate are behavioral models.
This run gives no physical bridge or clock generator timing guarantee.

Each run checked all 64 launch pins, all 40 receiver D apertures and Q
values, and 160 restart D samples on the corresponding local n+3 clocks.
The adjacent launch gave a different answer in 9,921 of 9,999 pairs.
Replaying Q immediately before each n+4 root edge matched 10,013 TT,
10,017 FF and 10,011 SS reads. These include 9, 13 and 7 repeats of
the held final word during retune, plus the four restart words.

## Reproduce the checks

From `wave-lab`, run `python3 -B reports/calibration/three/check_three.py`
or `make calibrated-check`. Both replay the saved solver inputs, compare
the independent sweep and validate the CAE summaries. For the original
local CAE traces, add `--logs ../wave-physical/build/vcs/run.8Rob5HZT` to
the Python command to verify the full bus reads against the recorded
trace hashes.

With the [tile preflight](../../../../wave-physical/gate/) and
[sensor export](../../../../wave-physical/closedloop/) present, run from
`wave-physical` using a fresh trial name. The CAE launcher prints the
local log directory. Expect three PASS lines with `expect_cycles=3`
and three pin checks with four restart words.

```sh
gate=build/gate/tile_k4
sensor=build/sensor/monitor1
route=build/trials/tile_k4/route/tiledcompact_wave
name=auto_k3_repeat
python3 -B ../wave-eda/calibration/autotune.py "$route" --gate "$gate" \
  --sensor "$sensor/results.json" --capture-cycles 3 --launch-aware > "build/$name.json"
python3 -B closedloop/prepare.py "$gate" "$sensor/gate" "build/$name.json" "$name"
../wave-lab/scripts/cae.sh wave-closedloop "$name"
```
