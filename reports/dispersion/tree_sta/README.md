# Arrival spread in a routed four-product reduction

The circuit multiplies four pairs of unsigned 4-bit operands and adds the
products into one 10-bit result. The 20 SKY130 layouts here launch one word
per clock and target capture on the second edge. The designs use the same
130 µm core size and three cell libraries. Each layout has its own extracted
wiring and clock tree.

At TT, the [low-sum pipeline](../../../../wave-array/rtl/dot4cut.sv) runs at
3444 ps. That period puts the target result edge at 6888 ps from launch.
The table uses this same clock for every layout. A failed schedule still
shows how the routed data paths spread out.

| Layout | Midpoint flops | Added delay cells | Result D range (ps) | Widest D pin (ps) | TT period window (ps) | 3444 ps |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Product registers (`pipe`) | 32 | 0 | 4359–7752 | 3113 | ≥3963 | Fails |
| Low-sum registers (`cut`) | 22 | 0 | 4207–6799 | 2171 | ≥3444 | Passes |
| Original wave (`original`) | 0 | 0 | 994–5073 | 3484 | Empty | Fails |
| Carry-save wave (`csa`) | 0 | 0 | 1233–4532 | 3128 | Empty | Fails |
| `csa2` | 0 | 44 | 3574–6105 | 2436 | 2885–3145 | Fails |
| `csa4` | 0 | 141 | 3840–6439 | 2485 | 3058–3429 | Fails |
| `csa5` | 0 | 185 | 4103–6488 | 2307 | 3057–3652 | Passes |
| `compact_mix2` | 0 | 72 | 3979–5745 | 1665 | 2705–3552 | Passes |

The [full comparison](layouts.csv) includes the original, carry-save and
compact mappings. [Period windows](windows.csv) cover TT, FF, SS and their
intersection. The two pipelines have a fixed period across all three corners.
Every wave layout requires a corner-dependent period or a different design.
The [gate evidence](gates.csv) covers a subset of the wave layouts.

## Where the tree spreads

In `original`, bit 0 has 16 structural paths through 2–5 gates. Bit 9
has 24,598 paths through 5–14 gates. The [bit table](bits.csv) gives
895 ps of spread at bit 0 and 3484 ps at bit 9. At 3444 ps, bit 9 needs
capture at or after 4748 ps for setup. Bit 0 needs capture at or before
4031 ps to keep the next word out. Moving the capture edge alone cannot
close that 717 ps gap.

The low-sum pipeline registers the four product high nibbles and the
six-bit sum of their low nibbles. Across these 22 midpoint registers,
the [arrival range](levels.csv) narrows from 2789 ps at D to 90 ps at Q.
The lower four bits go directly to output registers. Each of those D
pins spans 9 ps. The high half adds the high nibbles and the two carry
bits from the low sum. Bit 9 has 87 paths from 18 midpoint flops and
spans 2171 ps. Across all ten outputs, the range widens to 2592 ps.

## Follow a shared branch

The [carry-save](../../../../wave-array/rtl/dot4csa.sv) bit-8 cone has
9910 structural paths. Both inputs of its last XNOR, `_498_/Y`, depend
on 28 of the same launch flops. In `csa`, the earliest path through
that gate comes from `a[3]` and reaches input B at 1428.035 ps. The
latest starts at `b[3]` and reaches input A at 4381.537 ps. Counting
the XNOR, these paths pass through five and thirteen logic cells
respectively. Both end at `_510_/D`.

| Layout | First input | Last input | XNOR output span (ps) | Bit 8 D span (ps) |
| --- | --- | --- | ---: | ---: |
| `csa` | B | A | 3036 | 3036 |
| `csa2` | A | A | 2447 | 2436 |
| `csa4` | A | B | 2424 | 2485 |
| `csa5` | A | A | 2241 | 2307 |

The table uses the earliest and latest arrivals at the XNOR inputs.
The [paths](paths.csv) instead follow the extremes at D. In `csa2`,
the early path from `a[3]` now reaches input A and passes through
seven logic cells including the XNOR. Both extremes arrive through A,
so the spread already exists at that input. Three delay cells after
the XNOR move the result to 3615–6051 ps at D. The [join table](joins.csv)
lists the input and output envelopes of every multi-input data cell.

The repairs change the limiting bit as well as the timing range. At
3444 ps, `csa2` has 15 ps of hold slack at bit 0 and misses hold by
299 ps at bit 9. In `csa4`, bit 8 misses by 15 ps. At 3200 ps both
`csa4` and `csa5` passed 10,000 launches in CAE VCS. The smaller
`compact_mix2` layout passed [the same two-cycle test](../matched/README.md)
at TT 3100 and 3444 ps, FF 2000 ps and SS 12000 ps.

Two failures help distinguish the timing bound from a sampled result.
At TT 3963 ps, `original` returned the wrong value on bit 2 of launch
0. At TT 9000 ps, `csa2` passed when the bench expected one cycle and
failed on bit 9 of launch 0 when it expected two. These are archived
[gate runs](../../arithmetic/README.md#timed-gate-evidence). The first
bad bit in a stream depends on the operands and the simulated transitions.

## Read the tables

- [layouts.csv](layouts.csv) uses the [arithmetic report](../../arithmetic/README.md)
  names. The `csa` route comes from trial `csa1`. The compact family
  uses a [different adder mapping](../../../../wave-array/rtl/dot4compact.sv).
  Cell area includes the clock tree and excludes fillers. The repair
  groups have identical pin connectivity after contracting added delay
  chains. Cell sizes, loads and physical placement can also change.
- [levels.csv](levels.csv) groups logic cells by longest path from the
  current register bank. Depth restarts at zero at each Q. The first
  logic level is one. The depth of a D group is its deepest path.
  Added delay cells affect arrivals and are excluded from logic depth.
  Each group spans the earliest and latest of its pins. The median
  and maximum pin spans use the individual ranges.
- [bits.csv](bits.csv) counts paths by summing the path counts at a
  gate's inputs, starting with one per source Q. `launch_bits` counts
  distinct source flops in that stage. Path counts describe connectivity.
  A path need not be sensitizable by an operand change.
- [joins.csv](joins.csv) counts a rejoin when at least two inputs
  share a source Q in the current stage. `shared_launch_bits` counts
  each shared source once. `input_span_ps` covers the full input
  bank. `max_input_pin_span_ps` is the widest individual input. The
  extremes may come from different words or transition directions.
- [paths.csv](paths.csv) records one earliest and one latest STA path
  per result D. Each `pin@time` gives the arrival in ps. The path
  starts at the most recent Q, which is the midpoint in a pipeline.

Arrival envelopes use the first rising edge at the clock input as time
zero. OpenSTA includes clock insertion, clock-to-Q, cell and wire delay.
For each pin, take the minimum of early rise and fall and the maximum of
late rise and fall. Round outward to whole ps and add the stage offset.
The midpoint Q and the logic it feeds use one period. Output Q uses two
periods. On a failed schedule, Q shows when the receiver could switch
after the clock edge, regardless of which word it captures.

The capture limits in [bits.csv](bits.csv) use the input clock frame.
Subtract each receiver's clock insertion from the D arrivals, then apply
the setup and hold checks for each transition with 20 ps uncertainty.
The earliest capture uses the latest loaded arrival plus setup. The latest
capture uses the earliest arrival of the next launch minus hold. The
[solver](../../../../wave-eda/timing/README.md) also checks midpoint D
pins, a 20 ps guard at every wave logic output and the pulse-width floor
for a 50% duty clock. The wave guard applies to each output separately.
The [clock and routing assumptions](../../../../wave-physical/README.md)
use one extracted RC network per layout and zero capture phase.

## Reproduce the comparison

From `wave-lab` with Python 3.10+ and the sibling `wave-eda` checkout,
run the offline checks.

```sh
python3 -B reports/dispersion/tree_sta/analyze.py
python3 -B -m unittest discover -s reports/dispersion/tree_sta
```

The analysis reads the hashed [pin snapshot](pins.json.gz), the
[arithmetic archive](../../arithmetic/results.json), supplementary
[timing inputs](timing.json.gz) and saved gate results. The tests check
the CSV exports byte for byte. The [source manifest](sources.json)
records route, library, script, timing and evidence hashes.

To recover the snapshot, use OpenSTA 2.7.0 with `SKY130HD` set to the
matching Liberty directory and the sibling `wave-physical` checkout.

```sh
python3 -B reports/dispersion/tree_sta/extract.py
```

The extractor reads the routes in `wave-physical/build/trials` or a
copy supplied with `--trials`. It copies the netlist and SPEF into a
temporary build, checks the route equivalence records and runs the
[pin queries](measure.tcl) at TT. It compares D timing, wave logic
bounds and clock pulse checks with the saved screen. FF and SS windows
use the archived timing inputs. Run the offline commands again to
regenerate and check the CSV files.
