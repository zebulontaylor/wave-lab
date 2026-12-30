# Routed arrivals at the compiler’s register cuts

[pins.csv](pins.csv) follows every intermediate and result register in
the eight routed compact tiles at TT, FF and SS. [banks.csv](banks.csv)
groups those pins by receiving bank. The 64 shared launch registers start
the first stage. Bank 1 captures its outputs, and bank K captures all
40 result bits. Each bank includes all four dot products.

## Follow a signal

Match the [compiler’s node](../compiler/nodes.csv) to a row in
[pins.csv](pins.csv) by `node` or `bit`. The `dot` column identifies the row
and column of the result. For `d00`, the [register assignments](../compiler/assignments.csv)
name the intermediate flops in order. A row’s `wire` and `driver` identify
the immediate input to its D pin. `loads` lists the pins driven by Q.
For an output register, `result` gives its bit in `sums`.

In `pipe6`, the first dot product computes `s6[5]` at node `_191_`.
One copy of the value feeds a stage 5 gate. Another advances through a
second register to reach a stage 6 gate.

| Bank | D pin | Driver | TT arrival (ps) | Q loads |
| ---: | --- | --- | ---: | --- |
| 4 | `m4_6/D` | `d00_191_/Y` | 640–962 | `d00_198_/B`, `m5_4/D` |
| 5 | `m5_4/D` | `m4_6/Q` | 378–401 | `d00_197_/A2` |

In `pipe3a`, the same two consumers use the same age. The compiler
inserts only `m2_5` for this signal. Its Q feeds both gates, and its
TT D arrivals span 670–1,627 ps.

## Read the ranges

The [timing exporter](../../../../wave-physical/scripts/screen.py) records
the earliest and latest static arrivals for rising and falling data.
Each path includes the launch clock latency, clock-to-Q delay, logic
and extracted interconnect. Subtracting the destination clock latency
expresses the arrival relative to the local capture clock on the launch
edge. This accounts for clock skew once. Each stage starts a new interval.
The early bound rounds down and the late bound rounds up to whole ps.

For each D pin, `early_ps` takes the smaller early bound and `late_ps`
takes the larger late bound. The corresponding edges appear in
`early_edge` and `late_edge`. The span is their difference. These bounds
describe static paths across possible transitions. They do not establish
which transitions occur together on a particular input word.

For a bank, `span_ps` runs from the earliest D arrival to the latest
across all its pins. `median_span_ps` and `max_pin_span_ps` summarize
the individual pin spans. If several pins tie, the table names the
first in mapped cell order.

The first bank of `pipe3` illustrates the difference at TT.
The earliest arrival is 669 ps at `m1_126/D`. The latest is 1,842 ps at
`m1_49/D`. The bank spans 1,173 ps, while the widest individual pin
spans 842 ps. The four copies of that last signal, `add3_7.full_add.x`,
have late bounds of 1,842, 1,731, 1,736 and 1,698 ps in row-major order.

Setup and hold use each transition’s own library check and 20 ps of
uncertainty. `setup_floor_ps` is the largest late arrival plus setup and
uncertainty. `hold_slack_ps` is the smallest early arrival minus signed
hold and uncertainty. The limiting pins can differ from the arrival
extremes. At TT, `pipe3` bank 3 has its latest arrival at `d01_180_/D`
and its tightest setup check at `d11_180_/D:rise`. The [stage report](../../../../wave-physical/pareto/pipeline/stages.json)
also includes the pulse floor needed to select a period.

## Verify or refresh the tables

From `wave-lab`, run the offline checks with Python 3.10+ and the sibling
`wave-physical` checkout.

```sh
python3 -B -m unittest discover -s reports/dispersion/compiler_sta
```

[routes.json.gz](routes.json.gz) preserves the original JSON text of the
compact kernel map and each tile’s map, trial and timing data. The checks
verify the hashes against the stage and route archives, require both data
edges for every D pin, reproduce the setup and hold limits and compare
the first dot product’s register chains with the compiler assignments.
The tables cover 3,396 receiving pins across eight layouts, giving
10,188 pin rows and 99 bank rows over the three corners.

To refresh the archive from the existing `wave-physical/build/trials`
directories, install SciPy for the [pipeline checks](../../../../wave-physical/pareto/pipeline/stages.py)
and run these commands from `wave-lab`. The extractor checks the saved
netlist and SPEF hashes and reproduces both edges of every endpoint
from the four path checks in each corner’s `paths.tsv`.

```sh
python3 -B reports/dispersion/compiler_sta/extract.py
python3 -B reports/dispersion/compiler_sta/analyze.py
```
