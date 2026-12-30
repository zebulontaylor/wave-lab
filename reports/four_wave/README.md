# Four waves at a 1,500 ps launch interval

Use one rising-edge bank of 21 bits per dot at edge **n + 2**. Balance the
paths on both sides for two overlapping words each. The routed SKY130 HD
tile accepts a new input each cycle and captures its result at **n + 4**.
At 1,500 ps that gives 6 ns latency and 666.7 million tiles/s. Each
[2 × 2 tile](../../../wave-array/rtl/tiledcompact.sv) computes four
four-term unsigned dot products with shared row and column operands, for
2.67 billion dot products/s. The midpoint stores intermediate results, so
only two waves share any one combinational section.

![Four consecutive launches and the arrival spread on either side of the bank](four_flight.png)

## Placement and throughput

The [21-bit cut](../dispersion/compiler/README.md) straddles logic depths
7 and 8. Finish `add6_4` before the bank and move the pair XORs of
`add5_7` and `add7_1` after it. This saves four bits per dot compared
with registering everything after depth 7. Use the `pipe2d` drive-2
launch flops. On its unpadded graph, a 1 + 3 split misses first-section
setup by 877 ps and a 3 + 1 split misses second-section setup by 808 ps.
Delay insertion alone cannot fix either miss.

| Tile and clock | Evidence at TT | Period limits in ps | Added delay cells |
| --- | --- | ---: | ---: |
| Four waves without a bank, [retuned](data/direct_route.json) | Routed, both streams pass at 1,500 | Setup ≥1,506, hold ≤1,472, [pulse ≥1,621](data/direct_pulse.json) | 1,936 |
| 15 bits per dot, edge n + 2 | [Model](data/mid15.json) | Setup ≥1,495, hold ≤1,456 | 365 |
| 15 bits, 200 ps later | [Model](data/offset.json) with new padding | 1,450–1,631 | 647 |
| 15 bits, 400 ps later | Model with new padding | 1,444–1,651 | 761 |
| 21 bits, edge n + 2 | [Routed](data/mid21_route.json), both streams pass | **1,456–1,550** | 718 |

The existing [unmodified four-wave control](../../../wave-physical/build/vcs/run.jT4SjxX6/summary.log)
failed at launch 1 on output 39 at 1,500 ps. The retuned direct tile
passed the sampled inputs, but has no common setup and hold period.
The 15-bit cut does more work ahead of the bank. It uses a different
mapping and drive, so these results cannot isolate the effect of width.
Its estimates use the original extracted arcs plus quantized delay
chains. The delayed bank is ideal. No 15-bit variant has a new route.

Routing changed the [21-bit estimate](data/mid21.json) from 1,417–1,676
to 1,456–1,550 ps. Its 15,615 µm² pre-filler area is 26.6% below the
21,267 µm² direct route. The conventional four-cycle
[pipe4](../../../wave-physical/pareto/pipeline/stages.json) has 440
clock sinks and a nominal TT floor of 1,780 ps. At the target the
188-sink hybrid delivers 18.7% more throughput at equal cycle count.
These comparisons use the same tile and nominal corner.

The [gate traces](../dispersion/four_probe/README.md) put the midpoint D
transitions in a 1,177 ps interval across the standard stream. The Q
transitions span 134 ps. The second section widens this to 1,187 ps at
the result D pins. The comparison below groups the same 952 logic gates by
depth and keeps the two sides of each register bank separate. The three
layouts also differ in drive strength, delay cells and wiring.

![Arrival time by logic level with zero, one or three intermediate banks](four_layouts.png)

## How much clock shift helps

At 1,500 ps, the first section has 136 ps setup and 85 ps hold slack.
The second has 89 ps setup and 50 ps hold slack. Delaying the midpoint
by δ adds δ to first-section setup and second-section hold while taking
δ from the other two checks. The [offset sweep](data/offset.json)
gives an allowed shift of −50 to +85 ps with ideal fixed data delays.

| Midpoint shift | TT window in ps | Least endpoint slack at 1,500 ps | Gate test in ps |
| ---: | ---: | ---: | --- |
| −24 ps | 1,444–1,526 | 26 ps | 1,444 passed, stress only |
| 0 ps | 1,456–1,550 | 50 ps | 1,456, 1,500 and 1,550 passed, both streams |
| +17 ps | 1,464–1,567 | 67 ps | 1,500 passed, stress only |

Only the zero shift uses the original clock tree. The other two tests
shift both edges in a copy of the propagation SDF, keeping all data
delays. At 1,444 ps the observed midpoint setup reserve was just 0.765 ps.
Keep the unshifted clock for 1,500 ps.

## What limits the margin

The [two-wave screen](data/bounds.json) uses extracted OpenSTA arcs,
20 ps uncertainty, nonnegative setup and hold requirements, internal
quiet intervals, a [pending-event check](../../../wave-eda/balance/mixed.py)
at consumer inputs and clock pulse limits. The route manifest gives
2,911 ps for one word per section. This experiment allows two periods
per section and checks that the next word stays out for one period.

At TT, the setup limit is bit 8 of dot 10 and the hold limit is bit 9
of dot 01. The consumer floor is 1,433 ps at `wp_delay_94_0/A`, on
the bit 9 branch of dot 10. The [sensitivity sweep](data/guard.json)
adds 5 ps jitter, 1,000 ppm drift and 20 ps differential skew to the
existing checks. It scales clock-to-Q and subsequent early and late data
delays in opposite directions, keeping clock insertion and cell checks fixed.

| Data variation at 1,500 ps | Setup slack | Hold slack | Consumer pulse headroom |
| --- | ---: | ---: | ---: |
| Clock guards only | 55 ps | 23 ps | 40 ps |
| ±1% | 27 ps | 7 ps | 6 ps |
| ±1.5% | 12 ps | −1 ps | −13 ps |
| ±2% | −2 ps | −8 ps | −32 ps |

Next, retune the delay chains feeding `d10_176_/D` and `d01_176_/D`
under the guarded timing model while preserving setup at `d10_180_/D`.
A uniform midpoint shift cannot improve the consumer pulse limit.

These are nominal library screens with one extracted parasitic network.
FF has a separate 910–919 ps window and passed at 914 ps. SS has no
window, with a 6,531 ps lower bound and 5,522 ps upper bound. A fixed
1,500 ps clock has no all-corner guarantee. The sensitivity sweep
uses deterministic stress cases and does not estimate yield.

## Gate evidence and output spread

On the direct tile, transitions from two consecutive launches overlap
four times at logic level 10. The largest overlap is 79 ps. At the XOR
where those branches meet, the last input from one word and the first
from the next arrive 825 ps apart. The [branch traces](../dispersion/four_probe/branches.csv)
show how the delay cells and the other gate inputs affect that separation.

![Two consecutive words at level 10 and at the inputs of XOR 211](four_overlap.png)

Each [CAE VCS run](data/simulation.json) checks 10,000 consecutive
launches, all 40 output values and receiver apertures, and all 84 midpoint
apertures where present. The last of the fourth launch's 64 Q transitions
precedes the first result capture by 876.735 ps at the target on the
hybrid. The standard stream uses the project's seeded pattern. The
[stress stream](stress.py) keeps the 16 fill words, toggles 511 ↔ 512
on all four dots, exercises a prior adversarial pair and nearby bit
flips, then uses random words and their complements.

For each dot with at least two changed bits, measure the span between
the earliest and latest final D transitions on those bits since the
previous local capture. Compare identical inputs at 1,500 ps.

| Stream | Dot observations | Direct median / p99 in ps | Midpoint median / p99 in ps |
| --- | ---: | ---: | ---: |
| Standard | 38,622 | 437.6 / 855.5 | 381.9 / 892.4 |
| Stress | 38,411 | 421.0 / 837.5 | 377.9 / 856.7 |

The midpoint lowers the median and slightly increases p99. The throughput
gain comes from meeting the capture and pulse limits in each section.
A single output spread percentile cannot predict the safe launch interval.

The [paired measurements](../dispersion/four_pairs/README.md) show which
results move. On the standard stream the midpoint narrows 21,655 results
and widens 16,967. Dot 10 accounts for 203 of the 391 hybrid results at
or above the 99th percentile. Its bits 0–2 settle in a 31 ps band. Bits 7
and 8 can arrive a nanosecond later.

![Word spread by percentile, dot position and two individual launches](four_pairs.png)

## Reproduce the experiments

Start in `wave-lab` with the [lab environment](../../README.md), SciPy,
and the existing `pipe2d`, `compact_cut15` and `compact1` trial inputs.
Use fresh trial and gate names on each rerun. Run shared physical jobs
sequentially. The [plans](plans/) record the exact sink edits.

```sh
set -e
d=reports/four_wave
b=build/four_wave
name=mid21_replay
python3 -B "$d/hybrid.py" plan pipe2d "$name"
cmp "$d/plans/mid21.json" "$b/$name/plan.json"
flock /tmp/wavepipe-csa-explore.lock python3 -B "$d/hybrid.py" route pipe2d "$name"
python3 -B "$d/hybrid.py" measure pipe2d "$name"
python3 -B ../wave-physical/pareto/gate/preflight.py "$name"
python3 -B "$d/stress.py" > "$b/stress.hex"
python3 -B "$d/prepare.py" "$name" replay_std 1500 1456 1550
scripts/cae.sh wave-pareto replay_std
python3 -B "$d/prepare.py" "$name" replay_stress 1500 1456 1550 --directed "$b/stress.hex"
scripts/cae.sh wave-pareto replay_stress
python3 -B "$d/prepare.py" "$name" replay_ff 914 --corner ff
scripts/cae.sh wave-pareto replay_ff
python3 -B "$d/prepare.py" "$name" replay_late 1500 --offset 17 --directed "$b/stress.hex"
scripts/cae.sh wave-pareto replay_late
python3 -B "$d/prepare.py" "$name" replay_early 1444 --offset -24 --directed "$b/stress.hex"
scripts/cae.sh wave-pareto replay_early
```

For the direct route, use the saved [four-model fit](direct.json) and
[edits](plans/direct.json). Run from `wave-physical`.

```sh
set -e
name=direct_replay
flock /tmp/wavepipe-csa-explore.lock python3 -B scripts/trial.py --name "$name" \
  --wave-cycles 4 --top tiledcompact_wave --bits 64 40 0 --core-um 260 \
  --rtl ../wave-array/rtl/tiledcompact.sv --extra-rtl ../wave-array/rtl/dot4compact.sv \
  --tile-map build/trials/compact1/dot4compact_wave \
  --plan ../wave-lab/reports/four_wave/plans/direct.json
python3 -B pareto/gate/preflight.py "$name"
python3 -B pareto/gate/prepare_depth.py "$name" direct_std tt:1500
../wave-lab/scripts/cae.sh wave-pareto direct_std
python3 -B pareto/gate/prepare_depth.py "$name" direct_stress tt:1500 \
  --prefix ../wave-lab/build/four_wave/stress.hex
../wave-lab/scripts/cae.sh wave-pareto direct_stress
```

To repeat the model and log analysis on the original local builds, run
from `wave-lab`. The last three commands read the original `fw4_mid21`
route or saved CAE logs and write JSON under `build/four_wave`.

```sh
python3 -B reports/four_wave/hybrid.py plan compact_cut15 mid15_replay
python3 -B reports/four_wave/offset.py
python3 -B reports/four_wave/guard.py
python3 -B reports/four_wave/results.py
```
