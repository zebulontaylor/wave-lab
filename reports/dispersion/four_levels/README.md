# Static arrivals through the four-cycle tile

[Logic levels and banks](levels.csv) follow four copies of the same
238-gate dot product through three routed SKY130 HD tiles at TT.
The [21-bit midpoint](../../four_wave/README.md) reduces the static
range from **1,200 ps** across its 84 D pins to **135 ps** across Q.
By the last logic level the range has grown to 1,202 ps.
In `pipe4`, the three internal banks have D spans of 1,046, 1,239
and 1,016 ps. Their Q spans are 170, 152 and 185 ps, respectively.

| Route | Internal registers per dot | Result D at a 1.5 ns period (ps) | Span (ps) | Widest result D pin (ps) |
| --- | ---: | ---: | ---: | ---: |
| [Direct](../../four_wave/data/direct_route.json) | 0 | 5,084–6,628 | 1,544 | 1,409 |
| [Midpoint](../../four_wave/data/mid21_route.json) | 21 | 5,324–6,609 | 1,285 | 1,179 |
| [Four stages](../../../../wave-physical/pareto/route/pipe4.json) | 47 + 22 + 15 | 5,696–6,709 | 1,013 | 803 |

Only the midpoint meets the 1,500 ps static screen. The direct route
has no common setup and hold interval. The four-stage pipeline needs
at least 1,780 ps. The table projects the intended launch schedule
through all three routes, even where capture can fail. A Q range
describes when that register can switch, regardless of the word stored.

## Read the timing tables

OpenSTA measures early and late paths from the rising edge at the clock
port. These times include clock insertion, clock-to-Q and routed data
delay. For each pin, take the earliest and latest bounds over rise and
fall, then round outward to whole ps. Add `cycle × period` to each bound
to follow one transaction from its original launch. For example, the
midpoint Q range at 1,500 ps is 1,059–1,194 ps plus two periods, or
4,059–4,194 ps. The [compiler's bank times](../compiler_sta/README.md)
instead subtract each receiving register's clock insertion.

Each group spans the earliest to latest arrival across its pins. In the
direct layout, depth 10 spans 1,728 ps from `d00_214_/Y` to `d01_171_/X`.
Its widest individual pin spans 1,296 ps. Overlapping group envelopes
alone cannot establish a collision on a particular wire. These static
bounds describe possible paths across inputs and transition polarities.
The [gate checks](../../four_wave/README.md#gate-evidence-and-output-spread)
track actual transitions on specific streams.

## Follow a path

[Individual pins](pins.csv) use the [compiler node IDs](../compiler/nodes.csv).
`depth` counts functional gates on the longest path from an input Q,
preserving depth across delay cells and register banks. Each bank has
one summary row per side since its inputs can come from several depths.
`stage` starts at 1 and counts the section feeding the bank. A cut's D
and Q share a stage index, while Q advances `cycle` by one in `pipe4`
or two in `fw4_mid21`. The hybrid computes 52 of the tile's 60 gates at
depth 7 and eight of 28 at depth 8 before the cut.

At each D, `driver` names the preceding gate output or Q, and
`delay_cells` counts the padding between them. In the direct tile,
`d00_31_/X` produces bit 0 at depth 3 in 1,427–1,771 ps. Fourteen delay
cells take that signal to `d00_212_/D` in 5,457–5,812 ps from launch.
The direct result branches have 9–26 such cells. The hybrid has 2–8
before the midpoint D pins and 2–9 before the result D pins.
Both wave designs use drive-2 launch registers. Only the direct route
uses drive-2 logic gates, 220 across the tile. These differences and
each layout's own wiring also affect the comparison.

## Reproduce the tables

From `wave-lab` with Python 3.10+ and the sibling `wave-physical` checkout,
run the offline checks.

```sh
python3 -B reports/dispersion/four_levels/analyze.py
python3 -B -m unittest discover -s reports/dispersion/four_levels
```

The [archive](routes.json.gz) stores each routed netlist, trial manifest,
OpenSTA output-pin queries (`internal.tsv`) and receiver paths (`paths.tsv`).
The [hashes](sources.json) identify those inputs. The analysis traces
each data connection through storage and padding, checks the resulting
gate inputs and stage assignments against the [compiler tables](../compiler/README.md)
and checks both data transitions at every receiving D.

To refresh the archive from the matching `wave-physical/build/trials`
routes, use OpenSTA 2.7.0 and the [lab environment](../../../README.md)
with `SKY130HD` set. The extractor runs the [route queries](../../../../wave-physical/scripts/measure.tcl)
sequentially in a temporary directory and compares the receiver paths
with the original reports. Then rerun the offline commands.

```sh
flock /tmp/wavepipe-csa-explore.lock flock ../wave-physical/build/surfing/spice.lock \
  python3 -B reports/dispersion/four_levels/extract.py --sta
```
