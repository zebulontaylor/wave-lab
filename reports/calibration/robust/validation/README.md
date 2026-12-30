# Validate a smaller two-cycle tile

Compare the [receiver edits](../../../../../wave-eda/balance/robust/README.md)
against [`tile_cm3100` at ±5%](../../tile_cm3100/ocv/table.json).
Both use the same compact 2×2 logic, 64 launch registers and 40 capture
registers. Each launch supplies four unsigned dot products. Each result
arrives two rising edges later. Routed area counts tile cells including the
clock tree and excludes fillers, the separate sensor and the controller.

## Routed results

[`tile_r3`](tile_r3/layout.json) uses three extra launch clock buffers
and [208 data delay cells](plans/tile_r3.json). It saves 891 µm² (7.4%)
over `tile_cm3100`. Both pass the ±5% static checks. Periods below are
in ps. The registered cut uses the same grid and variation budgets.

| Layout | Area (µm²) | TT | FF | SS | Verification at these periods |
| --- | ---: | ---: | ---: | ---: | --- |
| [Compact registered cut](../../../../../wave-eda/variation/results/compact_cut15_bounds.json) | 10,453 | 3200 | 2000 | 13500 | Static |
| [`tile_cm3100`](../../tile_cm3100/ocv/measured.json) | 12,075 | 3100 | 2000 | 12500 | Closed-loop VCS |
| [`tile_r3`](tile_r3/ocv/measured.json) | 11,184 | 3000 | 1900 | 12400 | Closed-loop VCS |

The [`tile_r3` table](tile_r3/ocv/table.json) increases throughput by
3.3% / 5.3% / 0.8% over `tile_cm3100` at TT / FF / SS. These are the
[remaining margins](tile_r3/validation.json) in ps with all guards applied.
The directional check screens data pulse cancellation. Clock pulse margin
uses the equivalent full period.

| Corner | Allowed grid range | Setup | Next-wave hold | Internal | Directional | Clock pulse | Input setup | Input hold |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TT | 3000–3500 | 79.850 | 522.800 | 688.400 | 331.370 | 1744 | 2443.684 | 340.056 |
| FF | 1900–2100 | 8.100 | 265.150 | 359.650 | 129.336 | 1078 | 1551.856 | 178.192 |
| SS | 12400–13000 | 170.100 | 605.000 | 1295.950 | 22.761 | 4881 | 9935.202 | 1482.631 |

Each VCS corner passed 10,000 consecutive launches, all 400,000 receiver
samples and four more launches after recalibration. Checking edge `n`
against launch `n−1` gives 9,920 mismatches in 9,998 eligible captures
per corner on `tile_r3`.
The verifier regenerates every stimulus log from the same directed prefix,
random seed, dot products and launch indices. The timestamps reflect the
selected period and each layout's routed clock.

The smaller [`tile_r3m` route](rejected/tile_r3m/trial.json) uses
[different receiver chains](plans/tile_r3m.json) and 11,029 µm².
Its [SS bounds](rejected/tile_r3m/bounds.json) reject every code.
At 12000 ps, `d10_168_/X` to `wp_delay_148_0/A` misses the directional
requirement by 92.482 ps. At 12100 ps, `d00_212_/D` misses next-wave
hold by 73.300 ps. This route did not advance to VCS.

The [`tile_r3c` route](rejected/tile_r3c/trial.json) uses
[200 delay cells](plans/tile_r3c.json) in 11,059 µm².
Its [SS hold ceiling](rejected/tile_r3c/bounds.json) falls to 11300 ps
on the grid, where directional margin is −413.287 ps. At 11800 ps the
directional test passes but hold misses by 486.250 ps. All three routes
have three launch clock buffers. The measured SS difference between
launch and capture clocks spans [4441–4646 ps on `tile_r3`](tile_r3/ss_n40C_1v40/clock.tsv),
[4192–4591 ps on `tile_r3m`](rejected/tile_r3m/clock.tsv) and
[3152–3633 ps on `tile_r3c`](rejected/tile_r3c/clock.tsv). Less launch
delay brings the next wave closer to the capture edge.

## What a pass means

The [selector](../../../../../wave-eda/calibration/README.md) takes the
fastest legal period for each sensor code on a 100 ps grid. The same
[variation model](../../../../../wave-eda/variation/README.md) applies to
every layout. It shortens early data by 5% and lengthens late data by 5%.
It includes 20 ps uncertainty, 20 ps additional differential skew and a
source error of 5 ps plus 1000 ppm rounded up to whole ps. A duration
and a half-duration each use their own error bound.

- Two short periods must allow the current wave to settle before setup.
  One long period must keep the next wave clear of the hold interval.
  These give a lower and an upper period limit.
- Internal separation, the directional pulse cancellation screen and
  both clock pulse widths must pass. Equality fails the directional test.
- The source changes operands half a cycle after the rising clock at
  capture bit zero. A delayed launch tree can put that change inside an
  input hold interval. The [input check](../../../../../wave-physical/gate/launch.py)
  uses both polarities of all 64 D pins and the actual clock insertions.
  Deduct another 20 ps for differential skew and 5% of the longest input
  wire delay in that corner from both worst slacks. Require both positive.
  The saved tables use `--ocv-ppm 50000` with this check applied separately.
  A failing code vetoes the table even when another code could work.
  To screen launch inputs during selection, use `--launch-aware --ocv-ppm 50000`.
  The offline test checks that both methods give identical codes and
  launch margins for `tile_r3`.

The `extra_shift` diagnostic moves all launch clocks together in either
direction by a further 5% of the largest absolute launch offset relative
to capture bit zero. It reports the remaining endpoint and input slacks.
This is extra stress outside the comparison policy. It does not model
variation of each clock branch or of clock duty cycle. The standard
data bound already scales arrival times above a common clock insertion
floor, so this test can count part of the offset twice. The fastest
`tile_r3` codes leave 23.965 / −28.865 / −59.150 ps at the endpoints
under this added shift. Using the `tile_cm3100` periods restores positive
margin in all three corners. The slower settings are static checks only.

The closed-loop regression uses nominal routed cell and wire delays at
each library corner. It checks the sensor reading, the selected period,
each launch clock, capture D events, Q values, and restart after a second
calibration. The ±5% claim comes from the static checks. Neither the
nominal SDF run nor three sensor readings demonstrate immunity to arbitrary
local variation.

## Check saved evidence

From `wave-lab`, run the following without a physical build.

```sh
validation=reports/calibration/robust/validation
python3 -B "$validation/validate.py" reference
python3 -B "$validation/validate.py" verify tile_r3
python3 -B -m unittest discover -s "$validation" -v
```

The reference passes at 3100 / 2000 / 12500 ps in TT / FF / SS order.
At SS, the directional margin is 12.319 ps and next-wave hold has
49.150 ps left. The [saved input delays](reference_inputs.json) include
the SDF digests from the original export. A regression test also checks
[`tile_cskew2`](../../launch/), where 3300 ps at TT and 2100 ps at FF
pass data timing but miss the input hold requirement by 30.082 and
65.004 ps respectively. Its SS data limits do not overlap.

## Validate a fresh route

Follow the [lab setup](../../../../README.md), build a fresh trial with
the [receiver plan](../../../../../wave-eda/balance/robust/README.md)
and prepare the [sensor export](../../../../../wave-physical/sensor/README.md).
From `wave-lab`, set `name` to the new trial ID and run these steps
in order.

```sh
validation=reports/calibration/robust/validation
name=tile_r3
python3 -B "$validation/validate.py" preflight "$name"
python3 -B "$validation/validate.py" prepare "$name"
./scripts/cae.sh wave-closedloop "auto_${name}_ocv"
```

Preflight writes the SDF exports, constraint rows, code table, launch
inputs and margins to `wave-physical/build/gate/$name`. Add `--launch-aware`
to the preflight command to include input timing during the search.
Exit 1 means the table is infeasible or a selected period failed.
Read `validation.json` for the limiting checks at the selected and
reference periods. The prepare step requires
a smaller tile from the same base netlist, a passing equivalence record
and a passing table. It creates a new combined gate build.

Use the fetched run directory printed by the CAE helper. Archiving checks
the original event logs and saves the run summaries and log digests. It
refuses to overwrite an existing archive.

```sh
python3 -B "$validation/validate.py" archive "$name" --logs ../wave-physical/build/vcs/run.EXAMPLE
python3 -B "$validation/validate.py" verify "$name"
```
