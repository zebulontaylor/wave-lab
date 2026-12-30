# Registers on the low bits of the carry-save dot product

Registering bits 0–2 removes 37 of the 185 delay cells in `csa5`.
It saves 284 µm² of routed cell area and keeps all three tested periods
inside their respective timing windows. Registering bit 3 as well saves
another 132 µm². At the slow corner that fourth register needs 13,338 ps
for setup, while the next word can overwrite bit 7 above 12,977 ps.

| Layout | Area before fillers (µm²) | TT period (ps) | TT bit 3 D span (ps) | TT bit 7 D span (ps) |
| --- | ---: | ---: | ---: | ---: |
| `csa5` | 5087 | 3057–3652 | 1821 | 2273 |
| `csax_low3` | 4803 | 3039–3588 | 1854 | 2389 |
| `csax_low` | 4671 | 3018–3615 | 11 | 2282 |

The [per-pin bounds](paths.csv) use a 3200 ps clock at TT. For a launch
on edge `n`, the low registers capture on `n+1`. Their Q pins drive only
the corresponding result flops. The upper bits travel directly from the
original launch bank. All ten result flops capture on `n+2`. This schedule
depends on physical delay. Zero-delay RTL would advance the direct paths
one word early.

D arrivals include launch clock insertion, clock-to-Q and routing from
the original clock input edge. The table adds one period to the low
registers’ output paths. The capture limits subtract local clock insertion before
applying each transition’s signed setup or hold requirement and 20 ps
uncertainty. A blank period maximum denotes a one-cycle path whose hold
slack is independent of period. The [layout windows](windows.csv)
intersect every stage with the clock pulse limits and a 20 ps separation
guard plus uncertainty at each combinational output. No layout has one
period for all three corners.

## Compare high-bit storage

The [storage layouts](../../../../wave-physical/csa_explore/storage/README.md)
use four rising-edge flops on bits 0–3. On bits 4–9, falling-edge flops
sample at `n+1.5` for a 50% clock. High-transparent latches open at
`n+1` and close at `n+1.5`. Their output can change at opening or when
D changes while the latch is open. The [duty sweep](phase.csv) moves
the falling edge with the extracted clock insertion held fixed.
The [digital bounds](digital.csv) replace negative setup and hold with
zero before charging uncertainty. Both screens use one RC extraction
per layout. The latch library gives only a minimum high pulse width.

The [CAE gate results](gates.csv) use 50% duty and check all ten bits
against the launch two rising edges earlier. Each pass covers 10,000
consecutive words. The `lean` variants start from the [csa2 plan](../../arithmetic/plans/csa2.json)
and run at 3400 ps TT. The other layouts run at 3200 ps TT. Use the
period in each table for its slacks or measurements. For example, the
lean FF static slacks use 2100 ps and the gate tests use 2000 ps.

The [receiver events](events.csv) use the same TT operands and expected
sums across layouts. For each bit that differs from the previous result,
measure its last D transition before capture from that word’s source
clock edge. Count intervals with two or more transitions separately over
all 9999 pairs of consecutive captures, including unchanged bits. The
[bit 7 percentiles](quantiles.csv) linearly interpolate the ordered
4931 measurements at zero-based rank `p × (4931 − 1) / 100`. The
`csax_fallpad` arrivals take two values, 5542.399 and 5600.539 ps.
The `csax_latchpad` median is earlier at 4286.197 ps, with multiple
transitions in 2569 intervals.

## When the next word reaches an open latch

At SS, `csax_latchleanpad` has a signed Liberty window of 14,200–15,264 ps.
In the [bit 4 trace](witness.csv), launch 1115 expects a zero.
At both periods below, latch D rises 8549.601 ps after the source edge
for launch 1116.

| Period (ps) | Latch closes after launch 1116 (ps) | D rise relative to closure (ps) | Bit 4 at edge 1117 |
| ---: | ---: | ---: | ---: |
| 14300 | 8379.800 | +169.801 | 0 |
| 14700 | 8579.800 | −30.199 | 1 |

At 14,700 ps the digital latch accepts the rise while its gate is high.
Q rises 1368.251 ps later and the receiver sees the change after another
0.063 ps. The [signed hold check](slack.csv) allows −801 ps for this
edge and reports +332 ps slack. Setting the requirement to zero gives
−469 ps slack and closes the SS window (14,200 > 13,762 ps).
The 14,300 ps stream passes despite this conservative bound.

At 15,100 ps the first error occurs at launch 233. Both that launch and
launch 234 need bit 4 low. Latch D goes high 122.618 ps before closure
and returns low 5316.696 ps after closure. The latch holds the transient
high through capture. These digital traces cannot establish how a
physical latch responds near closure.

### Replaying launch 1115 with a longer delay

`csax_latchleanfix` replaces the second delay cell on bit 4 with a
`dlygate4sd3_1` and reroutes the design. Both layouts use 15 delay
cells and report 3578 µm². At 14,700 ps the
[rerouted trace](fixed_witness.csv) puts the D rise 952.676 ps after
closure. The receiver captures zero and the 10,000-word stream passes.

The [bit 4 hold slack](fixed_slack.csv) is +1344 ps with the signed
check and +544 ps with the zero limit. At SS, bit 8 sets the digital
minimum of 14,142 ps. Bit 9 sets the maximum of 14,900 ps and has
100 ps hold slack at 14,700 ps.
At 55% high duty the digital window disappears (13,686 > 13,545 ps).

## Verify the tables

From `wave-lab`, run `python3 -B -m unittest discover -s reports/dispersion/low_bits`
with Python 3.10+ and the sibling `wave-eda` checkout. The tests recompute
the CSVs from the [timing and event archive](timing.json.gz), the
[reference run](../../arithmetic/gates/csa5.json) and the gate summaries
listed in [sources.json](sources.json).

To refresh from existing routes and CAE logs under `wave-physical/build`,
run `python3 -B reports/dispersion/low_bits/record.py` followed by
`python3 -B reports/dispersion/low_bits/compare_bits.py`. The first command
reads the run names from the source manifest. The second regenerates
the tables offline.
