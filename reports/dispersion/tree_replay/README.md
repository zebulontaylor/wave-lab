# Where to put FAST in a dot product

At fixed launch timing, assisting the arithmetic gates and grounding the
buffers narrowed the modeled output arrival span from **62.15 to 52.02 ps**
compared with assisting every gate. With a 70 ps change in launch timing,
the same sparse design moved an output by as much as **28.41 ps**. Full
assistance limited that shift to **8.31 ps**. The choice depends on whether
the main source of dispersion is operand data or launch timing.

The [dot4 graph](../../../../wave-array/surfing/graph.py) has 32 input bits,
452 dual-rail cells and 10 output bits. Four unsigned 4-bit products feed
a reduction tree. The graph includes 214 buffers and 238 AND, XOR and
majority gates. Every path crosses 15 logic levels. The order of operands,
fanout and cell type vary among paths. A majority can fire on two agreeing
inputs while the third is still in flight.

## Compare the same words

Each design processes 10,240 consecutive held-out words at a 1,000 ps
period. Every output bit emits a pulse on the selected rail, including
repeated bits. Times measure the active rail's rising half-supply crossing
relative to its own launch edge. Every entry includes all modeled pulses,
including those on words with a failed guard.

| FAST placement | FAST pins | Cut bits | Nominal output span (ps) | Within-word p95 (ps) | Matched shift (ps) | Pooled span (ps) | Worst overlap slack (ps) | Rejected words |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Grounded | 0 | 0 | 279.35 | 188.47 | 70.00 | 349.35 | −120.73 | 5,952 |
| Every gate | 452 | 0 | 62.15 | 45.57 | 8.31 | 66.22 | +40.05 | 0 |
| Even levels | 204 | 0 | 140.20 | 86.31 | 44.40 | 167.30 | −26.94 | 125 |
| Odd levels | 248 | 0 | 131.60 | 72.17 | 32.10 | 154.28 | −29.65 | 199 |
| Arithmetic | 238 | 0 | 52.02 | 38.70 | 28.41 | 78.00 | +38.28 | 0 |
| Shuffled within each level | 238 | 0 | 153.51 | 121.45 | 51.36 | 186.88 | −41.20 | 1,453 |
| Fanout two | 238 | 0 | 81.65 | 52.93 | 37.16 | 95.90 | +14.92 | 0 |
| Reduction only | 174 | 0 | 62.85 | 44.52 | 54.77 | 106.79 | +28.06 | 0 |
| Buffers only | 214 | 0 | 331.46 | 233.66 | 80.36 | 365.75 | −200.69 | 6,695 |
| Grounded with cut | 0 | 21 | 181.85 | 126.57 | 0.00 | 181.85 | −66.94 | 2,297 |
| Every gate with cut | 452 | 21 | 40.23 | 34.54 | 0.00 | 40.23 | +44.81 | 0 |
| Arithmetic with cut | 238 | 21 | 27.11 | 23.97 | 0.00 | 27.11 | +38.28 | 0 |

The nominal columns use one fixed transmitter time. The **matched shift**
is the largest absolute change for the same word and net when every input
pulse moves from 35 ps early to 35 ps late. FAST stays fixed. The **pooled
span** covers all three offsets, including nominal. Within-word p95 takes
the 95th percentile of the ten-bit arrival range for each word. Worst
overlap slack and rejected word counts use nominal timing. A word fails
if any cell or receiver guard fails, even when its predicted sum matches.

The three 238-pin masks give different results. Arithmetic enables all
AND, XOR and majority gates. Fanout two enables each cell driving two
other gates, including the 64 input buffers. The shuffled mask keeps the
arithmetic count on each level and selects that many cells uniformly
without replacement using seed 471. It is one control placement. Reduction
only omits the first two levels from the arithmetic mask. The [full data](levels.csv)
also include majority gates alone and their immediate input drivers alone.

Under the early and late launches, full assistance, arithmetic, fanout two
and reduction only still clear every guard. The fanout-two placement's
minimum overlap slack falls to 9.77 ps. Assistance on the drivers of
majority gates clears the nominal checks but rejects 349 words at +35 ps.
The [run summary](summary.json) gives the counts at each offset.

## Follow the branches into bit 8

Output XOR 474 combines XOR 464 and buffer 466. With FAST grounded it
fails the overlap check on 4,141 words. At held-out launch 7,676, packed
input `d4fc31b4`, the first pulse falls before the second arrives. Its
132.61 ps width cannot bridge the 199.34 ps difference between rises.

| Placement | Input skew (ps) | Common high time (ps) | Slack against 54 ps (ps) |
| --- | ---: | ---: | ---: |
| Grounded | 199.34 | −66.73 | −120.73 |
| Buffers only | 281.27 | −146.69 | −200.69 |
| Every gate | 34.07 | 117.22 | +63.22 |
| Arithmetic | 11.61 | 133.55 | +79.55 |
| Fanout two | 9.72 | 126.89 | +72.89 |

A negative common high time measures the gap between pulses. Speeding
only the buffers makes the early path even earlier on this word.
Assisting arithmetic narrows the separation while leaving the bypass
buffers at their grounded delay. That improvement on XOR 474 alone
cannot predict the full circuit's margin. The worst nominal fanout-two
join is XOR 383, at level 8. The [join table](joins.csv) gives each
multi-input gate's worst launch, pattern, skew, overlap and rejection count.

At the output, the range across the ten **mean net arrivals** falls from
33.04 ps with every gate assisted to 13.95 ps with arithmetic assistance.
The range across **mean word arrivals** rises from 16.93 to 17.92 ps.
The former averages over words at fixed net. The latter averages over
nets at fixed word. Neither range alone captures the tails. For example,
the full 62.15 ps span with every gate assisted occurs on bit 9 across
two different words.

## Insert a register bank

The cut captures the 21 signals after level 8 at 1,500 ps and starts a
second pulse train. Levels 9–15 use a fresh transmitter and the first
seven FAST taps. The final read moves from 2,000 to 3,000 ps. This adds
one period of latency at the same 1,000 ps launch interval. The two
segments use opposite clock phases. The ideal register removes the
common launch offset by construction. It cannot repair a pulse that
failed before the cut.

For the full hybrid, all nominal pulses reach the cut in 813.08–864.21 ps
and the final outputs in 2,237.49–2,277.72 ps. The modeled receiver
windows, measured from the first launch, are 1,084.21–1,913.08 ps and
2,497.72–3,337.49 ps. Using two whole periods per segment instead
(`hybrid_2t`) preserves the 40.23 ps output spread but misses the two
hold limits by 86.92 and 162.51 ps. All 10,240 words then have at least
one failed guard.

The model checks the receiver's width, low gap, settle time, contamination
time and launch index at both banks. It keeps the original per-gate load
rows and assumes simultaneous, zero-skew re-encoding at the cut. It
excludes register clock-to-Q, setup, hold, distribution and load changes.
For a separate eight-word sensitivity check, `hybrid_delayed` shifts
the second transmitter and all seven FAST taps 170 ps later. This gives
the register more time before the transmitter command and moves the
second read window to 2,663.53–3,507.78 ps. The final sample remains at
3,000 ps. The extra delay is a timing assumption, not a measured register
budget.

## Pulse model and limits

The [TT fitted tables](../../../../wave-physical/surfing/fitted/README.md)
use SKY130 at 1.8 V and 25 °C. The replay selects a row for the cell,
ordered input pattern and one or two downstream loads. Terminals use the
one-load row. The last required rise triggers the gate. A majority takes
the first two agreeing inputs, resolving equal times by pin order.
For a trigger at time \(t\), let \(E\) be those enabling inputs, \(f\) the
local FAST rise and \(w_i\) the width of pulse \(i\).

```text
t = max(rise[i] for i in E)
phase = t − f
overlap = min(rise[i] + width[i] for i in E) − t
rise_out = t + delay(phase, pattern, load, input skew)
```

Linear interpolation gives delay and width as functions of phase. Grounded
gates use their unassisted rows. For assisted gates outside the measured
phase range, the replay falls back to the unassisted row and counts the
event. In both cases the fitted pin correction clips each enabling lead
at 40 ps. The [scalar model](../../../../wave-eda/surfing/model.py)
defines the guard checks. The vectorized implementation also records
every clipped event and flags out-of-range phases only when FAST is on.

The [repair chain](../../../../wave-physical/surfing/pulses/widths.json)
supplies the last measured timing row for the regular 1.15 µm profile.
Each tap repeats at the same insertion time every period. The first
transmitter command arrives at 207.52 ps. The [I/O envelope](../../../../wave-physical/surfing/io/results.json)
adds 69.5 ps of delay and gives a 175 ps pulse. The logic taps run from
290.954 to 1,332.787 ps. Masking FAST changes no taps or data loads.
The model omits startup variation, individual leaf skew, input slew,
pulse history and coupling between the clock network and data.

No assisted event used phase fallback in the three main launch settings.
At nominal timing the pin correction clipped 335 events with full
assistance, 24 with arithmetic assistance, 902 with fanout two and none
with the sparse hybrid. A separate ±250 ps stress test exposes the
difference between the interpolation range and the half-period phase
guard. At −250 ps, 3,909,622 of 4,628,480 gate events fall outside the
tables, yet every trigger remains closer to its own FAST pulse than
either neighboring pulse. These cases test model sensitivity.

The [eight-word witness](witness.csv) uses the same packed words as the
[repaired TT transistor burst](../../../../wave-physical/surfing/tile/witness/dot4_tt_repair.json).
All 80 predicted full-assist pulses match the selected rails. The largest
absolute arrival error is 25.64 ps. The nominal transmitter and FAST
times in the replay differ from the connected circuit's actual crossings.
That comparison measures the combined discrepancy. Averaged across the
eight words, the model predicts bit 0 4.20 ps early, bit 8 15.76 ps
early and bit 9 12.90 ps early. The eight words are two short stress
windows, so the results describe those transitions.

The three launch offsets on those same words give the following
predictions. All 72 modeled words clear the guards.

| FAST placement | Span at −35 ps | Span at 0 ps | Span at +35 ps | Pooled span (ps) | Matched shift (ps) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Every gate | 56.52 | 53.49 | 51.16 | 56.75 | 6.35 |
| Arithmetic | 48.33 | 47.52 | 57.46 | 72.65 | 27.59 |
| Fanout two | 65.77 | 62.84 | 69.58 | 83.19 | 37.13 |

After a guard failure the model continues propagating candidate pulses
to locate additional hazards. A settled logic mismatch compares the
Boolean result with an independent dot product. A launch-index mismatch
counts a receiver sampling a different modeled wave. A guard rejection
indicates the timing model cannot justify the pulse sequence. The model
cannot predict the analog response to a missed or runt pulse, so even
zero settled mismatches provide no evidence of successful capture on a
rejected word.

## Reproduce

From `wave-lab`, use Python 3.10+ and NumPy with the sibling checkouts.
[The study](study.py) takes the first 1,024 words of the
[native stimulus generator](../../../../wave-eda/surfing/native/__init__.py)
for the initial comparison. The next 10,240 xorshift words form a separate
burst with fresh startup. Both sets use seed `0xd1b54a32d192ed03`. No
mask or clock setting changes between the two sets. Launch IDs start at
zero within each burst.

```sh
python3 -B -m unittest discover -s reports/dispersion/tree_replay
python3 -B reports/dispersion/tree_replay/study.py --check
```

The [tests](test_replay.py) compare all node times and widths against
scalar replay, including a phase fallback case. The second command
regenerates the four data files in a fresh `build/dispersion-tree-replay-*`
directory and compares them with the saved copies.

- [levels.csv](levels.csv) contains arrival envelopes and spreads by
  design, split, launch offset and level. Level zero contains the 32
  transmitter rails. Cut designs report level 8 before sampling. The
  `invalid_words` column counts local guard failures at that level.
- [joins.csv](joins.csv) includes every multi-input gate on the holdout
  burst. The `launch` and `word` fields identify its minimum-slack event.
- [witness.csv](witness.csv) includes all output pulses, failed guards and
  affected nodes on the eight-word burst. Its measured column uses the
  archived nominal full-assist trace. The [connected comparisons](../dot/README.md)
  cover all three FAST placements at the three launch offsets.
- [summary.json](summary.json) records source hashes, masks, clock
  schedules, checks by event and word, capture windows and limiting joins.
  `guarded_unclipped_words` requires all guards to pass and every lookup
  to avoid phase fallback and skew clipping.
  `witness_pairs` gives the three offset runs, mean arrival per bit and
  average signed shift from early to late. Its `bit_mean_error_ps` field
  subtracts the measured nominal crossing from the predicted arrival
  before averaging by bit.
