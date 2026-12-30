# Which signals cross a register bank?

The [pipeline scheduler](../../../../wave-physical/pareto/pipeline/cuts.py)
assigns each gate of one [compact dot product](../../../../wave-array/rtl/dot4compact.sv)
to a stage. It repeats the assignment in all four dots of the tile.
For `pipe2d`, changing the stage of four gates saves **four of 25 internal
flops per dot** at the same 2,590 ps modeled period as a cut after level 7.

The earlier [`compact_cut15`](../../../../wave-physical/scripts/compact_cut.py)
uses five named adders in its second stage. The separate
[surfing experiment](../banks/README.md) places complete banks after
levels 5 and 10 in a different gate graph. These three placement rules
apply to different experiments.

## Four gates that change the two-stage cut

Depth counts gates on the longest path from an input register in the
uncut graph. At depth 7, `pipe2d` computes 13 gates in stage 1 and two in
stage 2. At depth 8 it computes two gates in stage 1 and five in stage 2.
The rest agree with the complete cut after level 7.

| Change from that cut | What crosses the bank | Internal flops per dot |
| --- | --- | ---: |
| Keep all gates through depth 7 in stage 1 | The inputs and pair XNOR of `add6_4` need four flops | 25 |
| Finish `add6_4` in stage 1 | Its sum `s6[4]` and carry `c6[4]` cross instead | 23 |
| Also move the pair XORs of `add5_7` and `add7_1` to stage 2 | Their inputs already cross for the carry gates. Neither XOR result needs a flop. | 21 |

The first change needs both outputs for the full saving. Moving only
`s6[4]` earlier raises the total to 26 because the carry still needs
`s6[2]`, `c5[5]`, `s6[3]` and `add6_4.full_add.x` after the bank.
[All 16 combinations](moves.csv) keep the first stage at 2,590 ps.
The second stage grows from 2,285 to 2,395 ps in the saved assignment.
Its [longest modeled path](critical.csv) starts with the registered
`s5[4]` and passes through the relocated XOR to `d[8]`.

## How the scheduler prices a signal

The search fixes the partial products in stage 1 and the result receivers
in the last stage. It finds the shortest feasible modeled period for
the requested stage count, then adds any requested `--extra-ps`.
A linear program minimizes the total number of intermediate flops at
that budget. It charges each driven bit the difference between its last
consumer's stage and its own. A shared chain can serve several consumers.
The delay budget constrains which placements are legal. The optimizer
doesn't score arrival spread or rank individual signals by benefit.

For example, in `pipe3`, `c5[6]` drives the XNOR of `add6_5` directly
in stage 2. The carry gate uses a registered copy in stage 3. The bank
holds `c5[6]`, `s6[4]`, `c5[7]` and the XNOR result. With 165 ps extra
budget, `pipe3a` finishes this adder in stage 2. Only `s6[5]` and
`c6[5]` cross to stage 3. Both schedules also pass the early result
`d[0]` through two internal flops to keep `sum[0]` aligned with the other
nine bits.

## Compare complete depth cuts

A horizontal cut assigns an entire logic level to one stage. The
[comparison](summary.csv) enumerates every choice of distinct boundaries
between 15 levels, with the same gate delays, launch and capture rules,
and shared chains as the scheduler. The following rows use the fewest
flops within each saved period budget. Counts exclude the tile's 64 input
and 40 output registers. Multiply each internal width by four for the tile.

| Saved map | Modeled budget (ps) | Scheduled widths per dot | Horizontal cut after levels | Horizontal widths per dot | Horizontal period (ps) |
| --- | ---: | ---: | --- | ---: | ---: |
| `pipe2d` | 2,590 | 21 | 7 | 25 | 2,590 |
| `pipe3` | 1,840 | 50 + 17 | 4, 9 | 55 + 17 | 1,840 |
| `pipe3a` | 2,005 | 35 + 15 | 3, 9 | 49 + 17 | 1,985 |

[All two- and three-stage cuts](horizontal.csv) include faster choices
that cost more storage. The fastest two-stage horizontal cut is after
level 6 at 2,535 ps and 34 flops. With zero extra allowance the scheduler
reaches 2,480 ps with 26 flops. The saved `pipe2d` allows 110 ps more.

The model charges 720 ps at launch, 410 ps after later banks and 120 ps
for setup. The [routed tile limits](../../../../wave-physical/pareto/pipeline/stages.json)
include physical clock and data paths. The hypothetical depth cuts have
no routed measurements. The saved `pipe2d` also uses stronger launch
flops than `compact_cut15`, so their routed timing difference includes
that change.

## Trace a bit or reproduce the tables

Join [nodes](nodes.csv) to [assignments](assignments.csv) on `node` and
follow [edges](edges.csv) from `source` to `target` at the named input pin.
For example, `_187_` drives `s6[4]`. Its `bit` identifies the mapped wire
`d00_n192` in the first copy, and `outputs` lists structurally reachable
sum indices. Stages start at 1. A capture node's stage names the receiving
stage and its depth equals the driving gate's depth. `registers` lists
the inserted instances for dot 00 in order. `arrival_ps` is the modeled
stage-local arrival before setup. Space-separated fields preserve order.
In the summary, `depthK` selects the fastest complete cuts, breaking
ties by flop count. `depth2d` and `depth3a` minimize flops within the
two relaxed budgets. Only `tt_ps` comes from routed timing.

From `wave-lab` with Python 3.10+ and sibling checkouts, run

```sh
python3 -B reports/dispersion/compiler/analyze.py
python3 -B -m unittest discover -s reports/dispersion/compiler
```

The first command regenerates the CSVs from the [saved JSON inputs](inputs.json.gz).
It checks the exact kernel and map hashes against the stage report and
the tile map hashes against the route reports. The tests compare all
seven CSVs and, with SciPy installed, check the register chains against
the original inserters. To repeat the linear programs with SciPy 1.15.3,
add `--search` to the first command. This checks the gate assignments
of all seven scheduled maps. To refresh the archive from matching local
builds, use `--trials ../wave-physical/build/trials`.
