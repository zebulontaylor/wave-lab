# Choose a period for a word spread limit

The [TT predictions](cases.csv) cover every integer period in the
[50% duty digital windows](../low_bits/digital.csv). On the same 9,719
launches, the 15-delay `csax_latchleanfix` first meets all four spread
limits at 3977 ps. The 97-delay `csax_latchpad` needs 4003 ps.

| Word spread limit | First period for `csax_latchleanfix` (ps) | First period for `csax_latchpad` (ps) |
| --- | ---: | ---: |
| Median ≤ 50 ps | 3558 | 3607 |
| 95th percentile ≤ 200 ps | 3869 | 3886 |
| 95th percentile ≤ 100 ps | 3977 | 3997 |
| Maximum ≤ 500 ps | 3957 | 4003 |

The [threshold table](thresholds.csv) gives the predicted statistic at
each crossing and 1 ps before it. Each limit holds at every longer
period in that layout's window, including the conservative bounds below.
The [gate launch checker](../../../../wave-physical/gate/launch.py) accepts
even periods in ps. For all four limits, the first such periods are
3978 and 4004 ps, respectively.

Word spread uses the last receiver D transition on each bit that changes
between consecutive captures. [Activity spread](../settling/README.md)
covers the first through last receiver D transitions on *any* bit of
the same word, including pulses. Both distributions include just the words
with at least two changed bits. All times are relative to the source launch.

## Why a longer period can widen a word

The [adjacent steps](steps.csv) count increases over 1 ps steps where
both periods have unambiguous event order. Neither layout's maximum
increases. The largest increase in the 99th percentile is 2.4019 ps
on `csax_latchpad` from 3665 to 3666 ps. The effect on one word is much
larger.

On [launch 1731](witness.csv), the sum changes from 98 to 269. Latch
bit 8 sees D fall at 4447.587 ps and rise at 4658.283 ps. At 3665 ps
the opening edge makes Q rise 0.155 ps before that fall. The low pulse
lasts 210.696 ps, shorter than the 219.268 ps falling D-to-Q delay.
At 3666 ps the fall instead cancels the pending Q rise. The next D rise
propagates to the receiver at 4993.078 ps. This is an event-order
prediction for the digital cell model. The 0.155 ps difference does
not establish a physical timing margin.

| Period (ps) | Bit 8 trigger | Bit 8 receiver D (ps) | Word spread (ps) | Activity spread (ps) |
| ---: | --- | ---: | ---: | ---: |
| 3664 | GATE | 4446.493 | 82.225 | 357.387 |
| 3665 | GATE | 4447.493 | 83.225 | 357.387 |
| 3666 | D | 4993.078 | 628.810 | 628.810 |

## Sweep the frozen event model

[The scan](scan.py) uses the [3444 ps latch model](../latch_model/README.md)
and its original D offsets, clock insertion and cell and wire delays.
For a given bit and launch, the latch opening and any Q edge it schedules
move with the period. D edges and the Q edges they schedule remain fixed.
Partition the periods whenever an opening or pending Q can pass a D
edge. Within each resulting interval the same events survive. Evaluate
the frozen model at both ends, move the clock-triggered arrivals by the
period change, then recompute the word extrema and percentiles at every
period. The scan rejects a D edge that touches or crosses a latch closing
edge or an arrival outside the receiver's capture interval.

The [tie table](ties.csv) lists exact coincidences in integer fs between
D and opening (`D_open`) or pending Q (`D_Q`). The scan leaves the
statistics blank at 20 of 851 periods on `csax_latchleanfix` and 30 of
991 on `csax_latchpad`. For [lower bounds](bounds.csv), each affected
word contributes zero spread. For upper bounds, include every possible
final arrival on tied changed bits, using both the opening and all D
edges at or after opening. The upper bound can include a canceled edge.
These two bounds let the scan test the limits without choosing which
event wins.

## Reproduce the tables

Run from `wave-lab` with Python 3.10+. The tests compare the word
statistics to the [five frozen periods](../latch_model/cases.csv) per
layout and both distributions to the [four TT VCS periods](../clock_sweep/cases.csv).
With NumPy installed, they also rebuild all six CSVs. Use the second
command to write a separate copy.

```sh
python3 -B -m unittest discover -s reports/dispersion/latch_period
python3 -B reports/dispersion/latch_period/scan.py --out build/latch_period
```
