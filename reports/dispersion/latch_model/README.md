# Predict receiver spread when the clock period changes

For a 50% clock at TT, the model predicts that increasing the period from
3250 to 4050 ps narrows the median word spread from 324 to 37 ps on
`csax_latchleanfix` and from 293 to 35 ps on `csax_latchpad`. On
`csax_fallpad` the median grows from 1658 to 2058 ps.

The [word statistics](cases.csv) and [pin distributions](bits.csv) use
only the [3444 ps runs](../matched/analysis.md) as inputs. The other
periods are predictions for the same layouts and operand sequence.
Deltas subtract the 3444 ps value. Each changing bit contributes its
last receiver D transition between consecutive local captures. Word
spread is the latest minus the earliest of these arrivals on one launch,
over the 9,719 launches with at least two changes.

## Move the clock edges

All times are relative to the source launch. For period `T`, add each
midpoint's routed rise or fall insertion to the edge below. Add the
output polarity's SDF delay from the triggering pin to Q, then the
direct Q-to-receiver wire delay. The [saved delays](sources.json) are
integer fs, with each delay pair ordered by new logic value, 0 then 1.

- Bits 0–3 sample at `T`. The falling flops on bits 4–9 sample at
  `1.5T`. For a word that changes both banks, the spread increases by
  half the period change. A single bank's spread stays fixed.
- The high latches open at `T` and close at `1.5T`. If D differs from
  the previous stored bit at opening, schedule a GATE-to-Q transition.
  Each D change while open uses D-to-Q instead. A reversal before a
  pending Q transition cancels both edges. The model still delivers
  pending transitions after closure.
- `gate_changes` and `data_changes` count which path caused the last
  receiver transition on changed latch bits. At 3250 ps, 13,107 of
  24,482 changes on `csax_latchleanfix` come from D. At 4050 ps just
  696 do. Moving the opening later puts more changes on the same clock
  edge as the low flops.

The [controls](controls.csv) either hold each spread statistic fixed
or use the final D change without pulse cancellation. The latter rule
uses the GATE arc if D settled before opening. `last_d_errors` counts
changed arrivals where that rule differs from the full model.

For example, on `csax_latchpad` at 3444 ps, bit 7 of launch 419 falls
at the receiver at 4190.855 ps, from opening at 3888.740 ps. Latch D
then rises at 4351.804 ps and falls at 4644.548 ps. This 292.744 ps
pulse ends before the 324.581 ps rising D-to-Q delay expires. Using
the last D fall would put the receiver change at 4872.071 ps.

## Check the predictions

The model assumes correct flop sampling and reuses the [latch D
offsets](middle_d.json.gz) between consecutive 3444 ps closing edges.
A change in upstream pulse propagation can break this assumption.
The predictor rejects a D edge crossing a closure, ambiguous ties and
receiver events outside the intended capture interval. This digital
model does not determine physical setup or hold margins.

From `wave-lab`, use Python 3.10+ to compare the 3444 ps predictions
with all 30 original receiver traces and regenerate the prediction tables.

```sh
python3 -B -m unittest discover -s reports/dispersion/latch_model
python3 -B reports/dispersion/latch_model/predict.py --out build/latch_model
(cd reports/dispersion/latch_model && sha256sum -c SHA256SUMS)
```

To compare a new run, match design, corner, period and bit. Compute
`predict.digest(case["transitions"][bit])` on the [matched trace
format](../matched/analyze.py) and compare it with `events_sha256`.
The digest covers launches 1–9999, including empty groups and pulses,
as compact JSON arrays of integer fs offsets.

To rebuild the input archive from the original gate exports and logs in
`wave-physical/build`, run `python3 -B reports/dispersion/latch_model/record.py`.
It checks the SDF and probe hashes against the [matched sources](../matched/sources.json).
