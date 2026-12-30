# Arrival spread in connected arithmetic

In the extracted five-stage adder, FAST reduced the largest shift of a
matched signal from 15.56 ps at the transmitters to 6.38 ps at the outputs.
Over the same runs, the range across all signals grew from 33.56 to
61.85 ps. A common perturbation can shrink while different paths separate.

Arrival times use rising half-supply crossings on the active rail.
For launch \(i\), let \(R_i\) be the scheduled root edge, \(X_i\) the input
rise and \(Y_{ib}\) the output rise for bit \(b\). Arrival \(A_{ib}=Y_{ib}-R_i\)
and flight time \(L_{ib}=Y_{ib}-X_i\) obey
\(A_{ib}=(X_i-R_i)+L_{ib}\). A matched shift compares one signal across
two conditions. A span is the latest minus earliest arrival across the
specified signals and launches. The calculation keeps the original
launch index even when a pulse arrives more than one period later.

## Vary input phase on one carry pattern

The [ten-stage adder](../../../../wave-physical/surfing/review/adder.json)
adds 3 + 1 seven times. Launches 2 and 5, numbered from zero, each follow
two nominal launches. The four ideal input rails move together. With
FAST off, the timing chain is absent and its gate inputs are grounded.
Use the same scheduled root edges in both modes.

| Corner | Input shift (ps) | Largest bit shift, on / off (ps) | Arrival span, on / off (ps) | Flight span, on / off (ps) |
| --- | ---: | ---: | ---: | ---: |
| TT | 60 | 4.61 / 59.93 | 14.55 / 82.29 | 67.92 / 22.44 |
| FF | 40 | 3.66 / 39.99 | 10.60 / 53.18 | 45.53 / 13.21 |
| SS | 180 | 2.39 / 179.87 | 38.26 / 261.33 | 214.58 / 81.72 |

At TT, s0 arrives 4.61 ps later when the input moves 60 ps later.
Its flight time therefore falls by 55.39 ps. The spans pool all six
events in the pair. Including all seven launches raises the assisted
arrival span to 18.50 ps at TT and 65.61 ps at SS. [All launches](adder.csv)
include the initial transient. All sums decode, but the grounded
outputs lack a shared 90% observation window.

The SS estimate of 2.39 ps is smaller than the 8 ps maximum timestep.
Allowing a full step per crossing gives an upper bound of 18.39 ps for
the assisted shift and a lower bound of 163.87 ps for the grounded shift.
These bounds cover sample spacing only.

## Change the operands at fixed phase

The [16-word traces](../../../../wave-physical/surfing/arithmetic/traces/)
exercise every operand pair with FAST on. At TT, the [joint arrival span](levels.csv)
narrows to 4.18 ps at level 5, then grows to 23.58 ps at level 9.
The majority gate produces both extremes at level 9. Across the 16
launches, its second agreeing input arrives within a 3.97 ps range.
The delay from that input to the carry spans 22.12 ps.

The [carry measurements](votes.csv) separate unanimous votes from split
votes. In the [majority circuit](../../../../wave-physical/surfing/cells/dual.spice),
three branches can conduct together when all inputs agree. At TT the
unanimous cases take 56.50–59.29 ps after the second agreeing input,
versus 74.24–78.63 ps for split votes. The ranges stay disjoint at all
three corners even on the zero rail alone, with three unanimous and
seven split cases. Each operand pair occurs once, so prior pulse history
can also affect the delay.

## Check the routed adder

The [five-stage layout](../../../../wave-physical/surfing/macro/results.json)
repeats 3 + 1 four times at TT with opposite 50 mV transmitter threshold
shifts. All four runs pass the pulse and receiver checks. The [paired data](macro.csv)
match each launch and rail. Level 0 is the transmitter bank. The joint
span covers both threshold settings and all four launches at each level.

| FAST | Largest matched shift, input → output (ps) | Joint span, input → output (ps) |
| --- | ---: | ---: |
| On | 15.56 → 6.38 | 33.56 → 61.85 |
| Off | 15.41 → 18.26 | 32.36 → 83.41 |

The assisted span still grows from 30.20 to 55.56 ps when launch 0 is
omitted. Allowing each crossing to move by a full 4 ps sample step
puts the all-launch input span at most 41.56 ps and the output span
at least 53.85 ps. This allowance covers interpolation only.

## Compare simultaneous paths in a tile

The [loaded tile](../../../../wave-physical/surfing/review/phase_tile_grouped.json)
feeds identical operands to four dots. Eight low-bit transmitters
receive 20 fF extra load per rail. [Paired events](tile.csv) compare
the fully loaded dot `[0,0]` with untouched `[1,1]` on four launches.
With FAST on, the gap across matched bit-zero paths grows from 33.12–33.42 ps at
the transmitters to 38.58–39.92 ps at the first relays, then contracts
to 2.52–2.92 ps at the last relay. The [sample brackets](../../../../wave-physical/surfing/review/tile_samples.json)
allow −5 to +10 ps at that relay. With internal FAST grounded, the
gap reaches 52.62–52.86 ps. The grounded tile fails elsewhere with
237 weak pulses and 460 nodes with wrong or missing rail sequences.
Only the two selected paths and their stored low bits qualify.

The separate [nominal tile runs](../../../../wave-physical/surfing/tile/grouped/)
cover six launches and 40 output bits. At TT the [full-level ranges](tile_levels.csv)
grow from 0.29 ps at the inputs to 65.39 ps at the output. Subtracting
each gate's own timing edge leaves 61.57 ps at the output. The archive
retains extrema for intermediate levels and individual crossings at the
boundaries. These short bursts describe the tested words and schedules.

## Recheck the tables

Run from `wave-lab` with Python 3.10+ and the sibling checkouts.
The script validates archived data and compares all six CSV files.
Pass `--write` to regenerate them.

```sh
python3 -B reports/dispersion/arithmetic/analyze.py
python3 -B -m unittest discover -s reports/dispersion/arithmetic
```

`phase_ps` measures input rise after the root. In `levels.csv`,
`max_node_span_ps` holds the gate fixed and `max_wave_span_ps` holds
the launch fixed. `local_span_ps` uses each event's own timing tap.
In the paired tables, `relative_shift_ps` and `relative_gap_ps` subtract
the corresponding change in timing arrival. With assistance grounded,
the disconnected timing branch provides a reference for internal gates.
