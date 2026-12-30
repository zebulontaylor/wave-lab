# The 23 signals stored inside the signed multiplier

The [multiplier RTL](../../../../wave-array/rtl/int8/int8_mul.sv) contains
one signed multiply. The compiler put 436 of its 475 mapped logic gates
before a bank of **23 signals** and 39 after it. In the
[24-bit array comparison](../../int8/fast24/README.md), every PE uses
the same 23 signals for the registered and single-rail designs. The
[builder](../../../../wave-physical/int8/build.py) chose the cut for the
single-rail design. It reused that cut for the flip-flop baseline.

## Follow a stored bit

[All 23 rows](selected.csv) give the source gate, upstream depth,
immediate consumers after storage and the product bits they reach.
Depth counts logic gates. Delay cells, relays and registers contribute zero.

| Product bits reached through storage | Stored nets | Depths in the same order |
| --- | --- | --- |
| 0 | `n62` | 1 |
| 1 through 7, one each | `n19 n20 n21 n22 n23 n24 n25` | 3, 4, 6, 8, 9, 12, 13 |
| 8–15 | `n218 n263 n217` | 11, 12, 14 |
| 9–15 | `n270 n308` | 13, 14 |
| 10–15 | `n347 n311` | 14, 15 |
| 11–15 | `n387 n354` | 13, 15 |
| 12–15 | `n422 n392` | 13, 14 |
| 13–15 | `n428 n452` | 14, 14 |
| 14–15 | `n482` | 16 |
| 15 | `n492` | 17 |

**Bit 0 splits at the first gate.** NAND gate `g62` combines `a[0]`
and `b[0]`. Its raw output feeds `g63/B` in the first stage. Only
the branch to inverter `g18/A` goes through `l0_62`. The inverter
finishes bit 0. Bits 1 through 7 are already complete when stored.
They bypass all second-stage arithmetic, keeping the same word aligned
with the high bits.

**Bit 8 combines three stored values.** XNOR gate `g266` takes
the stored versions of `n218` and `n263`. A second XNOR, `g26`,
combines that result with stored `n217` to produce bit 8. Other
branches from those three stored values reach bit 15 through up to
15 more gates. Counting each crossing wire once covers 39 consumer
pins with 23 storage elements.

In PE (1,1), `pe3_l0_218` is a `dfxtp_1` in the registered design.
It samples `pe3_g218/Y` on net `_3317_` and drives `pe3_g266/A` from
Q on `_3795_`. The single-rail design inserts `pe3_gdelay_14_0`
before the same bank input. Its `pulse_relay` samples `_3470_` and
drives that XNOR from X on `_3995_`. The [routed connections](routed.csv)
give D and Q or X net names for all four PEs in each layout.
Join `instance` plus `/D` to `pin` in the [arrival table](../int8/pins.csv).

## How the compiler chose the cut

The [INT8 driver](../../../../wave-physical/int8/build.py) fixed ABC
mapping, one internal bank and an output bank. The
[cut generator](../../../../wave-physical/surfing/single_rail/generic_cutgen.py)
varied the path budgets for the two stages. It started with equal
budgets, allowed more work before the first relay, then loosened the
equal budgets. The run stopped after eight distinct assignments.

Both [minimum-cut objectives](../../../../wave-physical/surfing/single_rail/cut_search.py)
require each path within a stage to fit its budget in the original
mapped graph. The area objective charges 100 per signal that crosses
the bank, regardless of fanout. Spread adds a penalty for short paths
on either side. For each candidate wire it sums the positive deficits
between each budget and the earliest path on that side, multiplies by
100 divided by the larger budget and rounds to an integer.

### Equal counts can hide different signals

All [eight banks](assignments.csv) differ. They use 73 distinct signals
in total. Only `n62` and `n19` through `n22` appear in every bank.
Each row below compares the two objectives at the same budgets.
The [pair comparison](pairs.csv) lists every wire replaced and every
gate that moved before the bank when switching from area to spread.

| Stage budgets (ps) | Area depths | Spread depths | Signals per bank | Shared | Replaced | Area / spread period estimates (ps) |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 1787 / 1787 | 12 / 18 | 14 / 18 | 36 | 26 | 10 | 2494 / 2491 |
| 1914 / 1737 | 15 / 17 | 15 / 17 | 29 | 25 | 4 | 2451 / 2451 |
| 2165 / 1436 | 17 / 14 | 17 / 14 | 25 | 23 | 2 | 2516 / 2567 |
| 2339 / 2339 | 17 / 15 | 17 / 15 | 23 | 21 | 2 | 2540 / 2591 |

**The two 23-signal cuts differ on the high bits.** Area stores
`n428` and `n452` at depth 14. Spread moves three gates before storage.
Inverter `g429` flips `n428`. NOR gate `g453` combines the inverted
value with `n452`, and XNOR gate `g454` combines the two original
values. Spread stores `n453` at depth 16 and `n454` at depth 15.
Both cuts still have stage depths 17 and 15. The same exchange occurs
in the two 25-signal cuts.

In [assignments.csv](assignments.csv), `in_pair` marks a signal shared
by both cuts at those budgets. `selected` marks a signal used in the
final design. The [stage assignments](assignments.json) list the
numeric gate IDs after each bank. Every other gate precedes that bank.

### Ranking the implementations

The [eight starting cuts](cuts.csv) led to [80 estimates](trials.csv).
The [search](../../../../wave-physical/surfing/single_rail/generic.py)
kept three distinct cuts for edits. It tried gate changes, pulse trees
and path balancing in turn. It ranked all feasible designs by
**period² × cell area × energy per launch**, lowest first. The
[period estimate](../../../../wave-physical/surfing/single_rail/generic_cost.py)
averages the static and sampled estimates and rounds up to a whole ps.

The top design began with `area_2339_2339ps`. The `size_alt` edit
changed `g373` from `xnor2_1` to `xnor2_2`. The `skew` edit delayed
selected E branches. The `branch_2095` edit added 24 data delays, 16
at internal D pins, one before `g217/A` and seven on the completed
low bits before output relays. The 23 logical signals stayed fixed.

| Trial in search order | Estimated period (ps) | Area (µm²) | Energy (pJ) | Score / 10⁹ |
| --- | ---: | ---: | ---: | ---: |
| 6 · original area cut | 2540 | 3149.3 | 9.555 | 194.14 |
| 72 · selected | 1967 | 3374.5 | 9.284 | 121.22 |
| 69 · shortest estimate | 1959 | 3916.3 | 9.723 | 146.14 |

Trial 72 scored best despite the 8 ps difference. The driver proved
the top three, routed just the first kernel and disabled physical
feedback. It skipped the generic qualification sweep, so `winner`
in the search record is null. The [array tests](../../int8/fast24/README.md#checks-and-scope)
cover the resulting layouts separately. The estimates above describe
one kernel before routing. The single-rail array's routed minimum
lane period is 2918 ps.

## Compare a split by gate depth

The uncut logic spans 27 levels. A [sweep of all 26 splits](horizontal.csv)
keeps every gate up to level L in the first stage. It stores each value
needed by a later gate or an output. Levels 13 and 14 tie for the lowest
maximum stage depth of 14. Level 14 uses fewer signals, 30 versus 36.
Only 16 of those 30 occur in the selected bank. For example, a split
at level 14 stores the output of `g266` and the selected cut stores
its two inputs. A split at level 17 needs just 22 signals. This
comparison counts gates and storage only. It does not test the path
budgets or estimate a period for these additional splits.

[Nodes](nodes.csv) use `i0`–`i7` for A, `i8`–`i15` for B, `nK`
for the output of `gK` and `o0`–`o15` for the product. `depth` counts
the longest path from the input, ignoring the bank. `remaining` and
`outputs` follow only the stored branches for selected nets and all
branches elsewhere. [Edges](edges.csv) collapse storage and delay
cells. `crossing` marks the selected branches and `straight` marks
the level-14 comparison. The same flags on nodes are called `selected`
and `straight`.

## Verify the tables

Run from `wave-lab` with Python 3.10 or later.

```sh
python3 -B -m unittest discover -s reports/dispersion/int8_cut
```

The tests use the saved [ABC graph](logic.json.gz), [search record](search.json.gz)
and [array evidence](../../int8/fast24/evidence.tar.xz). They recompute
the rankings and graph tables, check the selected mapping against
the proved kernel and follow each internal D pin in both routed layouts.
With NetworkX installed, they also reassemble the eight initial
circuits and compare their cell hashes with the search record.
Run `python3 -B reports/dispersion/int8_cut/analyze.py` to regenerate the CSVs.

To repeat the cut search, use a fresh build directory and run this
physical step on its own. It needs the sibling checkouts, NetworkX,
SciPy, OpenSTA and the SKY130 HD TT library from the original search.
Pass `--liberty PATH` if that file has moved.

```sh
python3 -B reports/dispersion/int8_cut/recover.py build/dispersion-int8-cut-replay
```

The command times the saved graph once and writes `assignments.json`
inside the build directory if all eight cell hashes match.
