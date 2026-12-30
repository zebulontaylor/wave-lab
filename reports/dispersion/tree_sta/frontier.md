# Signals that cross each logic level

In the [original dot product](README.md), three gates reach depth 14.
Their outputs span 3542 ps. Seven other gates finish result bits at
shallower depths. Including their outputs widens the span to **4079 ps**.
The earliest signal, `_551_/Y`, drives bit 0 from depth 5. The latest,
`_548_/X`, drives bit 9 from depth 14.

The [frontier table](frontier.csv) follows every signal still needed by a
later gate or a register input. The [level table](levels.csv) measures
only the gates at one depth. Both use the same routed SKY130 TT arrivals.

| Layout and location | Level pins | Level span (ps) | Live drivers | Live range (ps) | Live span (ps) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `original`, depth 14 | 3 | 3542 | 10 | 994–5073 | 4079 |
| `csa5`, depth 8 | 12 | 2619 | 23 | 1498–6266 | 4768 |
| `csa5`, depth 13 | 2 | 2241 | 10 | 4103–6488 | 2385 |
| `cut`, before midpoint, depth 9 | 11 | 2657 | 22 | 1034–3822 | 2788 |
| `cut`, after midpoint, depth 9 | 2 | 2171 | 10 | 4206–6799 | 2593 |

## Why the spread can shrink

In `csa5`, the two drivers setting the widest range both have logic
depth 8. One delay cell connects `_494_/Y` to `wp_delay_22_0/X`, which
feeds the gate producing `_495_/Y` at depth 10. Twelve delay cells connect `_347_/X`
to `wp_delay_30_11/X`, which drives result bit 3. Both signals remain
live after depths 8 and 9. After depth 10, `_437_/Y` sets the early bound
at 2260 ps while the bit 3 driver still sets the late bound at 6266 ps.
At depth 13 all ten drivers feed result registers, and their span has
fallen from 4768 to 2385 ps.

Of the 18 layouts without a midpoint register, all 15 with added delay
cells have an earlier cut wider than the final driver cut. The difference
between the widest cut and the final one ranges from 361 ps in `probe` to
2989 ps in `csa3`. The three unpadded layouts, `original`, `csa` and
`compact1`, reach their widest span at the final cut. This comparison
assigns each whole delay chain to the depth of its source. Counting each
delay cell as a logic level would put the cuts in different places.

In `cut`, the midpoint register inputs span 2789 ps including the last
wires. The 22 Q outputs start the second stage within 90 ps. Four of
them, `_661_/Q` through `_664_/Q`, drive result bits 0–3 directly and
remain live through every depth of that stage. At the final cut the
earliest is `_662_/Q` at 4206.987 ps. After the wire to `_620_/D` the
arrival is 4207.061 ps. Rounding the lower bound down to whole ps gives
4206 ps at Q and 4207 ps at D, with a 2592 ps span across the ten D pins.

## How to read a cut

Start each stage at Q with depth zero. A logic gate adds one to the
greatest depth of its inputs. A delay cell inherits its input depth.
After depth `d`, keep the driver of a wire when both conditions hold.

1. The driver has depth at most `d`.
2. The wire feeds a cell deeper than `d` or a D pin in this stage.

Every path from Q to D crosses the cut once because depth never decreases
and D stays beyond the cut. Count each driver once across all its loads.
An internal wire of a delay chain stays on one side of the cut. If the
source also drives a later gate directly, the source and the end of the
chain can both appear. In `b1` this gives 33 drivers at depth zero from
32 launch flops.

For `point=frontier`, `pins` counts these drivers. `bypass_drivers`
counts drivers shallower than `d`, and `delay_drivers` counts delay cell
outputs. A pin can count in both. `level_pins` and `level_span_ps` use the
logic outputs at `d`, or the source Q bank at zero. `delta_ps` subtracts
that span from the live span. A delay chain can replace a logic output
on the cut, so the difference can be negative. At depth 13 in `mix3`
the two logic outputs span 2701 ps and the ten live drivers span 2533 ps.

The other rows measure Q and D banks separately. D includes the final
wire delay. Times use the [input clock frame](README.md#read-the-tables)
with 3444 ps per period. Stage 0 starts at launch, stage 1 at midpoint
Q and stage 2 at result Q. The earliest and latest pin names refer to
the extrema before rounding outward to whole ps. These bounds can come
from different transitions. A cut groups different nets at a logical
boundary. Its span alone gives no minimum clock period. For example,
`csa5` passes the [TT timing checks](windows.csv) at 3444 ps despite
its 4768 ps peak. The internal separation check applies to each
individual driver.

## Reproduce

From `wave-lab` with Python 3.10+ and the sibling `wave-eda` checkout,
run these offline checks.

```sh
python3 -B reports/dispersion/tree_sta/frontier.py
python3 -B -m unittest discover -s reports/dispersion/tree_sta -p test_frontier.py
```

The first command checks the [saved pins](pins.json.gz) against the
[manifest](sources.json) and verifies 306 cuts and 64 bank rows byte
for byte. Pass `--write` to regenerate the CSV. The [tests](test_frontier.py)
also walk backward from each D bank to the first processed driver on
every branch.
