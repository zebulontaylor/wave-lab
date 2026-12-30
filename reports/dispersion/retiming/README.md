# Relay placement in the compact dot product

The [single-rail mapper](../../../../wave-physical/surfing/single_rail/map.py)
chooses individual nets at each boundary. The five-bank dot computes
four unsigned 4-bit products and sums them into ten bits. Its original
cut uses 112 internal relays for 101 distinct signals, plus ten output
relays. The [retiming experiment](../../../../wave-physical/surfing/single_rail/BALANCED.md#balance-all-sections)
then moves one specified XOR, `g269`, and adds a relay on its output.

## The automatic cut

For the [compact mapping](../../../../wave-physical/surfing/single_rail/compact.py)
the designer sets five banks and a maximum of three gates per path
between banks. The mapper assigns gates to stages 0 through 4. A
minimum cut charges one unit each time a signal crosses a boundary,
even if several loads use it on the far side. The constraints preserve
dependency order and force every four-gate path to cross a boundary.
The [balancer](../../../../wave-physical/surfing/single_rail/balance.py)
then adds delays at selected load pins.

The [gate table](cuts.csv) lists the 238 logic gates, their consumers,
their stage, the longest logic path to each gate since the preceding
relay and the relays carrying each result. The first stage computes
133 gates. The last computes eight. For example, `g34` produces
`sum0` in stage 0. Its value crosses four internal boundaries before
the output relay. `g42` produces `sum8` in stage 4 and feeds its
output relay directly. The cut pays for each boundary that a value
must cross to arrive with the rest of its word.

## Moving the carry XOR

The [retiming command](../../../../wave-physical/surfing/single_rail/retime.py)
takes `--advance g269 --pad g269/A`. The user selects the gate and
the pin. The tool rebuilds the cut, checks the depth and delay limits
and proves arithmetic equivalence with the relays treated as wires.

| Connection | Compact | Retimed |
| --- | --- | --- |
| `g269/A` | `q3_267` from `l3_267` | `q2_267` through `gdelay_59_0` |
| `g269/B` | `q3_260` from `l3_260` | `n260` directly from `g260` |
| `g41/A` and `g270/B1` | `n269` from the XOR in stage 4 | `q3_269` from the new relay in stage 3 |

Both original relays remain because `g270` still needs their outputs
at `A1` and `A2`. The new relay shares the XOR result across the
`sum7` path through `g41` and the `sum8` and `sum9` paths through
`g270`. The path through the XOR to `sum8` now has two logic gates
after the last internal relay. The parallel path through `g262`,
`g270` and `g42` still has three.

The [bank table](banks.csv) gives static arrival bounds at relay D
relative to the previous bank's X, or to the inputs for stage 0.
The local trial `retime5/balance.json` in the build below records
the move before adding the delay. Stage 3 spans 57–625 ps, exceeding
the 500 ps spread limit. The delay on the shorter `g269/A` branch
raises the early bound to 197 ps. Stage 4's late bound falls from
528 to 489 ps and its spread grows from 339 to 432 ps.

## The routed result

The [saved schedules](../../../../wave-physical/surfing/single_rail/evidence/optimized.json)
pair each layout with its own pulse timing at TT. The launch interval
falls by 130 ps and the fixed read comes 305.788 ps earlier. Both layouts
pass the same 32 words across training, fresh, challenge and holdout
bursts. The comparison includes changes to the layout and pulse schedule.

| Measurement | Compact | Retimed |
| --- | ---: | ---: |
| Internal relays | 112 | 113 |
| Delay cells | 59 | 60 |
| Cell area (µm²) | 4,327.90 | 4,351.67 |
| Launch interval (ps) | 1,390 | 1,260 |
| Read after launch (ps) | 4,968.184 | 4,662.396 |
| Minimum setup at `l4_42/D` over 12 fresh words (ps) | 44.635 | 157.116 |

Fresh words count from zero. At `l4_42/D`, the input to the `sum8`
relay, word 9 gains
362.910 ps of setup. Word 1 loses 595.798 ps and still has 182.002 ps
to spare before E opens. The worst word changes from 5 to 3.

## The new relay's hold margin

The [rejected 1,280 ps schedule](../../../../wave-physical/surfing/single_rail/evidence/rejected.json)
uses the same retimed netlist and extracted wires as the 1,260 ps
schedule. Both return all 12 fresh sums correctly. At 1,280 ps, words
1 and 9 miss the 30 ps hold guard at `l3_269/D`. The shorter schedule
reduces the spacing between the third and fourth E roots from 896
to 846 ps and adjusts the other phases and FAST widths.

For word 1, which sums to 511, E closes 48.084 ps earlier and the
last high D sample moves 20 ps earlier. The difference gives the
relay 28.084 ps more hold time. Times below are relative to the
launch of that word.

| Interval (ps) | E closes (ps) | Last high D sample (ps) | Hold (ps) | X high at half supply (ps) |
| ---: | ---: | ---: | ---: | ---: |
| 1,280 | 3,663.680 | 3,687.500 | 23.820 | 3,520.105–4,516.475 |
| 1,260 | 3,615.596 | 3,667.500 | 51.904 | 3,472.569–4,433.470 |

E admits the data and falling FAST resets X. A [pulse relay](../../../../wave-physical/surfing/single_rail/README.md#what-the-window-does)
therefore emits separate pulses for consecutive ones. At 1,260 ps,
word 1's X falls through half supply 115.831 ps after FAST falls.
The next word gets its own pulse.

## Registered comparisons

The [signed INT8 compiler](../../../../wave-physical/surfing/single_rail/generic_cutgen.py)
searches two-bank cuts under several path budgets. It tries both a
relay count objective and a penalty for short paths. The
[array builder](../../../../wave-physical/int8/build.py) uses the
same selected 23 internal signals in both versions of each PE.
Seven carry product bits 1–7 straight through the second section.
The other 16 feed the remaining logic.
For the registered version it substitutes flip-flops at those
crossings and wires through the delay cells and 16 output relays.
Both versions capture the product in a register. See the
[arrival comparison](../int8/README.md).

The [registered compact tile](../../../../wave-physical/scripts/compact_cut.py)
uses a list of named second-stage adders for each requested width.
The script finds every crossing bit and shares one flip-flop across
all its later loads. The five-bank relay example uses a separate cut
through the compact arithmetic.

## Reproduce the tables

From `wave-lab`, use Python 3.10+ and NetworkX. The first command
reads the two routed archives and rebuilds `cuts.csv` and `banks.csv`.
The offline tests also check the saved [pin measurements](pins.csv).

```sh
python3 -B reports/dispersion/retiming/analyze.py
python3 -B -m unittest discover -s reports/dispersion/retiming
```

To rebuild `pins.csv`, supply the directory containing the three local
trial folders `c5p1390`, `rt1280` and `rt1260`. Each needs its
`fresh/trace.raw`, `fresh/meta.json` and `fresh/run.sp`.

```sh
python3 -B reports/dispersion/retiming/analyze.py --raw ../wave-physical/build/surfing/balanced.Xgy65EmI
```

The [reader](analyze.py) verifies the archived netlist, SPEF, transient
deck and sample hashes. It checks the saved verdicts against the
[pulse checker](../../../../wave-physical/surfing/single_rail/pulse_check.py).
The pin table covers the three carry relays and three high output bits
on each fresh word. E opens and closes at 10% of supply. The D interval
uses the first and last contiguous samples at the expected rail,
at least 90% for high or at most 10% for low. Setup and hold measure
the margins on either side of E before subtracting the 30 ps guard.
X and FAST use half-supply crossings. A blank X interval means the
expected bit stayed low.
