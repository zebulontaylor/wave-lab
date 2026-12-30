# Select a period with the input hold constraint

The [nine-stage launch clock tile](../tile_cskew2/summary.json) has **no
legal SS preset on the 100 ps grid**. The [coarse search](rejected100.json)
finds two TT periods, one FF period and no SS period. At 13,300 ps the
[input hold check](../tile_cskew2/launch.json) misses by 11.231 ps. At
13,400 ps the receiver hold bound of 13,353 ps is already exceeded.

The [10 ps search](table.json) finds one SS period and retains the
same half-cycle drive, 20 ps timing uncertainty, 5 ps jitter and
1000 ppm duration guard. No period covers all three corners. The
two-tap monitor selects a code after startup and again after drain.

| Corner | Rising taps | Code | Choices | Selected ps | Input setup ps | Input hold ps | Receiver hold ps |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TT | `01` | 2 | 26 | 3490 | 3247.085 | 84.986 | 93 |
| FF | `11` | 1 | 6 | 2220 | 2082.066 | 15.064 | 23 |
| SS | `00` | 3 | 1 | 13330 | 12436.522 | 3.769 | 4 |

The [closed-loop VCS run](measured.json) passed 10,000 consecutive
launches and four restart words per corner. It checked 64 launch
inputs and 40 outputs with the same routed tile. The simulator used
nominal SDF delays. The guards in the table come from static checks.

## Timing and area limits

The bench presents each new word half a period after capture bit zero's
clock edge. At SS the earliest next drive is 6653 ps after that edge.
For the rising transition on `d00_67_/D`, the [input wire](launch_inputs.json)
adds 0.416 ps, the launch edge arrives at 6549.080 ps and hold plus
uncertainty consumes 100.567 ps. That leaves **3.769 ps**. Any further
advance of the input relative to that clock must be strictly smaller.

An extra 20 ps of adverse differential clock skew alone leaves
64.986 / −4.936 / −16.231 ps of input hold at TT / FF / SS.
The [routed variation screen](bounds.json) then gives receiver hold
slacks of 73 / 3 / −16 ps. Adding ±5% data variation to this skew
gives −107.450 / −109.750 / −685.800 ps. Use the
[variation-aware tile](../tile_cm3100/ocv/table.json) for the ±5% comparison.

The tile occupies 10,274 µm² before filler insertion, 179 µm² below
the [matched registered tile](../compact_cut15/summary.json). Adding
the separately routed [sensor, controller and bridge](../README.md#clock-and-area-accounting)
raises the sum to 11,780 µm². The external source is a simulation model.
Its 10 ps resolution, lock behavior and clock distribution have no
physical implementation or area charge in this result. Sharing one
source across tiles would also require a common legal code and control
of differential skew at every tile.

## Combine input and data variation

On a 100 ps grid with ±5% data variation and 20 ps extra differential
skew, the [combined search](combined/tile_r3.json) selects the same
3000 / 1900 / 12400 ps periods as the [independent input checks](../robust/validation/README.md)
on `tile_r3`. After deducting the skew and 5% of the longest input wire
in each corner, the input hold slacks are 340.056 / 178.192 / 1482.631 ps.
The [closed-loop simulation](../robust/validation/tile_r3/ocv/measured.json)
used those codes with nominal SDF. The separate experiment that moves
the whole launch bank by a further 5% of its largest clock offset is a
sensitivity check outside this selection policy.

On [`tile_cskew2`](combined/tile_cskew2.json), 3300 ps at TT and 2100 ps
at FF pass the data checks but miss input hold by 30.082 and 65.004 ps.
No later code satisfies all constraints. At SS the stressed data
constraints alone reject every period.

From `wave-eda` with the `tile_r3` gate preflight and matching
`bounds.json` in the gate directory, repeat the selection and compare
with the saved table.

```sh
route=../wave-physical/build/trials/tile_r3/route/tiledcompact_wave
python3 -B calibration/autotune.py "$route" --sensor ../wave-physical/sensor/results.json \
  --launch-aware --ocv-ppm 50000 \
  --check ../wave-lab/reports/calibration/launch/combined/tile_r3.json
```

## Replay the checks

From `wave-lab`, run the offline audit with the sibling checkouts present.
It regenerates the tables from the archived pin checks, verifies the
closed-loop summaries and rechecks the variation bounds.

```sh
python3 -B reports/calibration/launch/check_launch.py
```

To repeat the simulation, start from `wave-physical` with the
[smaller delay plan](../../../../wave-eda/balance/area.md#check-a-routed-plan),
the tile's [gate preflight](../../../../wave-physical/gate/README.md) and
the [routed monitor](../../../../wave-physical/closedloop/README.md).
Use a fresh combined export name. The first command that generates a
table exits 1 with `ss: launch_aperture`. The second produces all three
settings for the controller.

```sh
route=build/trials/tile_cskew2/route/tiledcompact_wave
gate=build/gate/tile_cskew2
sensor=build/sensor/monitor1
work=$(mktemp -d)
python3 -B ../wave-eda/calibration/autotune.py "$route" --gate "$gate" \
  --sensor "$sensor/results.json" --launch-aware > "$work/coarse.json"
python3 -B ../wave-eda/calibration/autotune.py "$route" --gate "$gate" \
  --sensor "$sensor/results.json" --launch-aware --step-ps 10 > "$work/table.json"
python3 -B closedloop/prepare.py "$gate" "$sensor/gate" "$work/table.json" auto_launch
../wave-lab/scripts/cae.sh wave-closedloop auto_launch
```
