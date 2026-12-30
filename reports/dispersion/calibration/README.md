# Predict pulse crossings on new words and TX settings

The [prediction record](predictions.json) fixes three forecasts for each of
three FAST masks on the 452-cell [dot product](../tree_replay/README.md).
Each forecast gives the rise and high time at half supply in ps for each
active output rail. Rise times refer to that word's **main clock** edge,
even when only TX moves. All runs use TT, 1.8 V and a 1,000 ps period.

- **Fitted** runs the existing [pulse replay](../tree_replay/replay.py)
  with the original chain schedule, I/O envelope and [loaded-cell tables](../../../../wave-physical/surfing/fitted/README.md).
- **Local** adds a regression correction to each gate's delay and width.
  It starts with the training mean TX rise and width and one mean tap rise
  per level, all specific to the mask. Only the TX rise moves by the
  requested offset. The model recomputes input order and overlap as
  predictions propagate. It uses no measured test inputs, taps or gates.
- **Mean** repeats the measured training mean of each bit's rise and width
  for that mask. This constant forecast predicts zero shift and has no
  internal pulses to check.

## TX replica results

The local correction lowered mean absolute arrival error from **12.98 to
5.88 ps**. It also underestimated the effect of moving TX on **all 240
matched output pulses**. The calibrated replay therefore predicts more
attenuation of launch shifts than the circuit delivers on these words.

| Mean absolute error (ps) | Fitted | Local | Mean |
| --- | ---: | ---: | ---: |
| Arrival, 720 pulses | 12.98 | 5.88 | 9.35 |
| Width, 720 pulses | 3.73 | 1.10 | 0.54 |
| Arrival shift, 240 pairs | 4.77 | 5.54 | 13.30 |
| Width change, 240 pairs | 0.23 | 0.21 | 0.20 |

The [paired measurements](shift_events.csv) subtract each early arrival
from its late counterpart for a 70 ps change at TX. The largest measured
shift was 6.425 ps with full assistance, 35.480 ps with arithmetic assistance
and 38.505 ps with fanout-two assistance. The local model predicted 4.718,
26.680 and 36.209 ps. On the 0 ps replica it predicted the correct order of
arrival spans but missed the full and arithmetic spans by 12.02 and
14.73 ps. The [pooled scores](shift_scores.csv) and [per-bit scores](shift_bits.csv)
include every output. Both replays cleared the guards without phase
fallback. The fitted model clipped five input skews. The local model
capped six third-pin lags.

The [replica circuit](../dot/bench.py) reuses the eight training words.
At 0 ps, each [measured output rise](../dot/shift/offsets.csv) differed
from its training value by at most 0.001 ps. The 64-word stream tests
new operands separately.

## Calibration

Training uses exactly the eight directed nominal launches for each of
`full`, `logic` and `fanout2` in the [5 ps archive](../dot/pulses.csv.gz).
At each gate, the [fit](predict.py) computes the existing response from
the measured parent pulses and local tap. The targets are the measured
rise minus the predicted rise and the measured width minus the predicted
width. Ordinary least squares pools the three masks and gives equal
weight to each of 10,848 gate events. Repeated cells and shared operands
make these observations dependent.

Each gate type has a separate intercept and coefficients for FAST,
two output loads, the first launch and the fraction of inputs driven by
assisted gates. Buffers and XORs also use the fraction of input drivers
with two loads. This fraction is constant for ANDs and majorities.
Buffers distinguish TX drive and receiver load. A unanimous majority
includes the lag of its third input behind its second, capped at the
existing 40 ps skew limit. Other votes contribute zero lag. Width alone
also uses mean input width centered at 150 ps.

The [directed residuals](../tree_replay/residuals.md) motivated the
startup, fanout and third-input terms. The first word also has distinct
operands. Its coefficient cannot establish a startup mechanism. Driver
fanout and assistance approximate waveform changes, and the third-pin
cap is a modeling assumption. The original phase fallback, skew cap,
overlap, recovery, separation, width and receiver checks stay in force.
The record counts the two kinds of clipping separately. A failed guard
does not remove the resulting predictions from scoring.

## Test contract

1. Run the [66-word stream](../dot/stimulus.json) at nominal timing.
   Keep the first two words for pulse history. Score the remaining 64
   words on all ten outputs per mask. These are new operands.
2. Use an independent TX replica at −35, 0 and +35 ps on the same
   eight directed words as training. Include all eight launches.
   This tests transfer to a different circuit and launch setting, with
   **reused operands**. The 0 ps replica is its own test point.
3. Report signed bias, mean and maximum absolute error per output and
   pooled for rise and width. Compare predicted and measured ranges
   (maximum minus minimum) across each burst and per bit. Compare
   late minus early on each matched word and bit, including the largest
   absolute shift. Errors subtract observation from prediction.
   Report invalid observations separately and withhold aggregate timing
   scores for incomplete groups. Do not drop clipped or rejected forecasts.

The SHA-256 for each run covers an array ordered by quantity
(rise then width), bit 0–9, then launch, including the two prefix words.
Values are rounded to six decimal places in ps. Hashes use sorted compact
JSON from `replay.digest`. The record includes the regression coefficients,
training pulse hashes, stimulus hash, guard summaries and output hashes.

## Reproduce

Use Python 3.10+, NumPy and the sibling checkouts. From `wave-lab`, run

```sh
python3 -B -m unittest discover -s reports/dispersion/calibration
python3 -B reports/dispersion/calibration/predict.py
python3 -B reports/dispersion/calibration/score.py --group shift --check
```

The tests reproduce predictions from saved coefficients, check the shift
tables and exercise the scoring math on synthetic observations. The
second command refits from the nominal archive and checks the whole record.
Its canonical
SHA-256 is `1a3269b1ed845494bfa591fab8ff5caf1e127a4ec4e035cefd54fd3a4d0eec63`.

The [scorer](score.py) repeats that check before reading terminal
pulses from the chosen archive. Omit `--check` to print pooled scores.
With `reports/dispersion/dot/stream/` populated, use `--group stream --write`
to create `stream_scores.csv` and `stream_bits.csv` beside this guide.
Use `--group both --check` to verify both sets of tables.

Rows ending in `_matched` score signed late-minus-early differences.
On these rows `max_error_ps` compares
each pair before taking the worst absolute error, while
`max_abs_diff_ps` subtracts the measured maximum absolute shift from
the predicted maximum. The two maxima can occur on different pulses.
