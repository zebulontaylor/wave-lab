# Output arrival spread on identical dot products

At 3444 ps and the typical corner, both latch layouts narrowed the timing
spread on every one of the 8,941 results that changed bits in both groups.
In this comparison bits 0–3 use rising-edge flops and bits 4–9 use either
falling-edge flops or high-transparent latches. All three layouts
capture the result at the next rising edge.

![Arrival time distributions and word spreads across nine routes](../../csa_explore/matched.png)

For each bit whose value changes, take its final D transition between
consecutive captures. A pin's spread compares different launches.
A word's spread compares different bits on one launch. Of 10,000
consecutive launches, 9,719 have a previous capture and at least two
changed bits. Each layout uses the same operands and the same
two-cycle capture edge.

| Routed design | Area (µm²) | Delays | Widest pin (ps) | Median word (ps) | Worst word (ps) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `cut` | 3739 | 0 | 1908 | 1068 | 2367 |
| `compact_mix2` | 3342 | 72 | 1448 | 659 | 1469 |
| `csa5` | 5087 | 185 | 2093 | 1081 | 2037 |
| `csax_group_mux_mix` | 4247 | 98 | 2135 | 1110 | 2179 |
| `csax_low3` | 4803 | 148 | 2146 | 1436 | 2160 |
| `csax_low` | 4671 | 136 | 1996 | 1361 | 2090 |
| `csax_fallpad` | 4463 | 97 | 59 | 1755 | 1773 |
| `csax_latchpad` | 4395 | 97 | 1140 | 110 | 1056 |
| `csax_latchleanfix` | 3578 | 15 | 1088 | 138 | 1013 |

[Launch 129](nine.csv) changes the sum from 232 to 279. Bits 0–8
change. The first and last arrivals are 1773 ps apart with falling
flops, 392 ps with 15 delays and latches, and 259 ps with 97 delays
and latches. For a word that changes bits in just one group, the
falling flops often win. They narrow the interval on 441 of the
778 such words compared with the 15-delay layout.

The 97-delay layout beats the 15-delay layout on [5,136 matched
launches](pairs.csv). Its median paired advantage is 3.555 ps.
The difference between the two medians in the table is larger because
the launch at the median can change with the layout. The 15-delay layout
saves 817 µm². Its [slow-corner window](../low_bits/README.md) closes
when the clock stays high for 55% of the cycle.

## Pulses on unchanged bits

The [transition traces](../settling/README.md) also count pulses that
return to the previous value. On launch 4047 the sum changes from 265
to 266. With 97 delays and latches, bits 0 and 1 settle 11 ps apart.
Bits 5 and 8 pulse before returning to their old values, extending the
total time from the first transition to the last to 997 ps.

Across the same 9,719 launches, including every transition raises the
15-delay median from 138 to 267 ps. The compact wave's median rises
from 659 to 727 ps. The falling flops suppress every extra transition,
so their median stays at 1755 ps.

![Changing bits and the quiet interval at capture](../../../build/dispersion/activity.png)

## Changing the clock period

The [paired period runs](periods.csv) compare the same physical layout at
two clock settings. Changing the period from 3200 to 3444 ps leaves
the direct paths in `csa5` unchanged. With four low flops the same
244 ps increment brings the low bits closer to the upper six, narrowing
the spread by exactly 244 ps on all 8,941 mixed words. With rising and
falling flops, the same words get 122 ps wider. The rising edge moves
244 ps and the falling edge moves 366 ps.

High-transparent latches open one period after launch. They pass an
already waiting value at opening, or a subsequent input change while
open. The same period increase on `csax_latchpad` narrows 7,625 words,
leaves 1,928 unchanged and widens 166. The [bit-level measurements](period_bits.csv)
record each bit's range of shifts.

## Reproduce the comparison

The [analysis guide](analysis.md) describes the trace archive, time
reference, percentiles and offline checks. Each gate run uses CAE VCS
Y-2026.03 with extracted max-delay SDF. The [14 cases](cases.csv)
include nine at 3444 ps TT, two additional registered controls and
three additional compact-wave tests. The [source manifest](sources.json)
also identifies the earlier TT runs on eight layouts.

To repeat the gate tests with the original routed trials present,
set `SKY130HD` as in the [lab setup](../../../README.md) and run from
`wave-lab`.

```sh
python3 -B reports/dispersion/matched/run.py
```

The first line gives the new run directory. Its `cases.json` maps each
design to its gate export, retrieved logs and exit status. The launcher
returns the first failure status after running the selected trials.
Use the [collection command](analysis.md#rebuild-the-tables) with this
ledger to verify the logs and generate fresh tables.
