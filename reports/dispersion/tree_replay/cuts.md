# Where to put the register bank

Moving the bank from level 8 to level 10 reduces its width from 21 to
15 bits. With FAST on arithmetic gates, the modeled output span falls
from **27.11 to 18.18 ps** at the same 3,000 ps read. Midpoint setup slack
after the register budget falls from **234.17 to 88.07 ps**.

The [sweep](cuts.csv) uses the [dot4 pulse model](README.md) at TT with a
1,000 ps launch interval. Every cut captures all signals at one level
at 1,500 ps. The second spine starts 170 ps later. The final receiver
is observed at 3,000 ps. The launch commands and FAST taps repeat the
first spine's schedule relative to the new start. Grounded, full and
arithmetic placements retain the same data-cell load rows.

## Choose an alternate

We examined 1,024 training words, then fixed level 10 as an exploratory
alternate to level 8 before looking at the 10,240 held-out words.
Level 10 saves six registers and retains enough setup margin for the
tested launch offsets. Level 11 saves one more but leaves only 12 ps
of nominal guarded setup on the training set with arithmetic assistance.
A separate training probe with a 35 ps later transmitter launch gave
−6.8 ps of guarded setup at level 11.

Nominal results on the held-out stream follow. The setup column includes
the register budget. Rejections count pulse checks separately from that
budget. Spreads include all candidate pulses on rejected words.

| FAST | Cut level | Bits | Guarded setup (ps) | Output span (ps) | Worst pre / post level span (ps) | Rejected words |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Grounded | 8 | 21 | +33.14 | 181.85 | 192.36 / 184.01 | 2,297 |
| Grounded | 10 | 15 | −118.60 | 124.13 | 194.68 / 124.13 | 1,425 |
| Full | 8 | 21 | +248.79 | 40.23 | 52.95 / 47.74 | 0 |
| Full | 10 | 15 | +99.31 | 31.96 | 60.37 / 38.93 | 0 |
| Arithmetic | 8 | 21 | +234.17 | 27.11 | 48.37 / 36.73 | 0 |
| Arithmetic | 10 | 15 | +88.07 | 18.18 | 48.37 / 26.73 | 0 |
| Arithmetic | 11 | 14 | +11.95 | 17.73 | 50.05 / 26.73 | 0 |
| Arithmetic | 12 | 13 | −61.33 | 18.61 | 50.05 / 26.73 | 0 |

Both assisted placements clear every nominal pulse check and capture
budget at levels 4–11. The single timing tree has 32 transmitter slots,
so levels 1–5 require a different source network. No grounded cut clears
all nominal pulse checks. At level 10, 991 words fail before or at the
cut and 469 fail downstream. Some fail on both sides.

At level 10 with arithmetic assistance, minimum overlap slack is
38.28 ps before the cut and 65.92 ps after it. Moving the input launch
35 ps early or late leaves the output span unchanged because the cut
relaunches all bits together. The guarded setup margins are +90.52 and
+67.71 ps respectively. Both bursts pass the pulse checks. The fitted
skew correction clips 14 early and 261 late events, all before the cut.
At nominal timing it clips none. The separate eight-word witness predicts
18.10 ps output span with arithmetic assistance and 27.63 ps with full
assistance at level 10.

## Read the timing margins

The raw setup margin subtracts the latest candidate pulse rise and the
220 ps receiver settling allowance from the scheduled read. Raw hold
subtracts the read time from the earliest next pulse rise plus the
100 ps contamination allowance. At the
cut, subtract another 167 ps for setup and 26 ps for hold. These are
the [TT register limits](../../../../wave-physical/surfing/sync/limits.json)
with [the lab budget](../../../../wave-physical/surfing/sync/check.py)
for a 1,000 ps period. The last receiver has no additional sampling
flop. The model assumes simultaneous re-encoding and omits register
clock-to-Q variation, changed loads and actual clock and data slew.

In `cuts.csv`, `min_slack_ps` is the least of the four raw margins.
`guarded_slack_ps` uses the two guarded cut margins and the two raw
output margins. `invalid_words` counts the union of failed pulse checks
across both segments. The `pre_` fields include the midpoint receiver.
Each `worst_span_ps` is the largest range across all nets and words at
one level. Each `min_overlap_ps` is the minimum common high time
**minus** the gate requirement. Level 1 contains only buffers, so its
pre-cut join fields are empty. `estimated_only=1` marks banks above
the 32-transmitter limit.

From `wave-lab`, use Python 3.10+ and NumPy with the sibling checkouts.

```sh
python3 -B -m unittest discover -s reports/dispersion/tree_replay
python3 -B reports/dispersion/tree_replay/cuts.py --check
```

The second command replays nominal launches at all 14 cuts and both
offsets at levels 8 and 10. The `witness` split covers just those two
levels. The script compares its fresh CSV with the saved sweep.
