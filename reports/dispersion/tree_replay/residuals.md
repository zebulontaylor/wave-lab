# Why the fit reverses the ranking

On eight TT words, the fitted model predicts a smaller output span
with arithmetic-only assistance than with full assistance. The connected
circuit gives the opposite order. The discrepancy comes mainly from
the first word on the path to bit 9. Eight grounded buffers on that
path take **21.37 ps longer** on launch 0 than on launch 7. The model
assigns those buffers the same delay on both launches.

The [pulse archive](../dot/pulses.csv.gz) supplies three complete bursts.
Here `full` assists every gate, `logic` assists all arithmetic gates
and `cut` adds the 21-bit register bank after level 8 with full
assistance. All three use the same eight packed operands at a 1,000 ps
launch interval. Each comparison includes all 80 output pulses.

## Separate timing delivery from gate error

The [fitted tables](../../../../wave-physical/surfing/fitted/README.md)
are unchanged. The [comparison](residuals.py) uses three ways to choose
each gate's inputs.

- **Nominal** uses the repeating chain schedule and transmitter model
  from the [large replay](README.md). The register variant starts its
  second spine 170 ps after the 1,500 ps cut.
- **Projected** starts with measured transmitter pulses and uses the
  measured FAST rise at each assisted gate. It propagates predictions
  between cells. At the cut, the second segment begins with measured
  relaunch pulses.
- **Local** uses measured input pulses and measured FAST at every gate.
  It isolates the error in the current gate's response to those inputs.
  This diagnostic has access to the actual upstream timings.

| Case | Measured span (ps) | Nominal (ps) | Projected (ps) | Local (ps) | Measured span without launch 0 (ps) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full | 60.890 | 53.488 | 53.141 | 56.971 | 60.890 |
| Logic | 68.807 | 47.523 | 46.992 | 63.060 | 53.408 |
| Cut | 52.539 | 35.749 | 38.053 | 48.467 | 52.539 |

Measured clock and launch times alone leave the ranking reversed.
Feeding measured inputs into each gate restores the order. Removing
launch 0 from the measured sample also restores the predicted full
versus logic order. This last column tests sensitivity to one word.
The other columns keep the full burst.

## Track the two extremes

| Case | Earliest pulse | Latest pulse | Largest range within one word (ps) |
| --- | --- | --- | ---: |
| Full | Bit 0, launch 6, 1,313.988 ps | Bit 8, launch 2, 1,374.878 ps | 59.111 |
| Logic | Bit 9, launch 7, 1,353.229 ps | Bit 9, launch 0, 1,422.036 ps | 47.321 |
| Cut | Bit 1, launch 1, 2,404.295 ps | Bit 8, launch 2, 2,456.834 ps | 49.510 |

Logic has the smallest worst within-word range but the largest range
across the burst. The relevant comparison is one output across two
different operands, `fb01ca5c` and `7a1530f9`. Both select the zero rail
of bit 9. Buffer 483 takes its input from majority 465. The observed
trigger of 465 comes from buffer 455 for both words. The projected
trigger switches to 456 on launch 7.

The path `342 → 368 → 389 → 405 → 419 → 432 → 444 → 455` carries zero
on all eight words. From the input of 342 to the output of 455, measured
delay is 609.733 ps on launch 0 and 588.170–590.706 ps on launches 1–7.
The grounded table predicts 605.214 ps each time. The first-to-last
difference of 21.374 ps is close to the 21.815 ps shortfall in projected
output span. These are separate measurements. Which branch triggers
the majority can change how much of a delay reaches the output.

Among 135 interior logic buffers whose first rail recurs, the first
pulse takes 2.44 ps longer on average than later pulses on the same
rail. Each buffer contributes once. This is consistent with a startup
or history effect. The first launch also has different operands, so
these eight words cannot isolate the cause.

## Locate the local bias

All errors are prediction minus measurement. For the two logic
extremes, buffer 483 alone contributes −6.263 ps on launch 0 and
−0.516 ps on launch 7. The remaining −25.146 and −9.078 ps come
from using predicted upstream pulses instead of measured ones.

| Case | Buffer (ps) | AND (ps) | XOR (ps) | Majority (ps) | Local mean absolute error (ps) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full | −2.35 | −1.42 | −3.80 | −3.49 | 2.91 |
| Logic | +0.71 | −3.51 | −5.78 | −4.91 | 4.52 |
| Cut | −2.10 | −1.42 | −3.63 | −3.16 | 2.94 |

The operation columns average signed local errors over each gate
type, including terminal receivers and the cut boundary. The final
column averages absolute local errors over all 3,616 cell events in
each case.

Two patterns point to missing timing inputs in the tables.

- **Driver load.** In full, interior XORs with one output load average
  −0.99 ps when both input drivers have one load (144 events) and
  −5.70 ps when both drive two loads (440 events). In logic the same
  groups average −3.20 and −7.69 ps. The fit keys on output fanout and
  uses buffer drivers during characterization. The groups also differ
  in path and input pattern. Their means cannot establish a load penalty.
- **Third majority input.** In full, unanimous votes with the third
  input less than 10 ps behind the second average −1.87 ps (112 events).
  Above 20 ps the mean is −14.46 ps (12 events). On launch 6, majority
  465 receives three zero pulses. The first two differ by 11.4 ps and
  the third arrives 55.56 ps after the second. The prediction is 21.11 ps
  early. The fitted row selects the first two agreeing pulses and has
  no coordinate for the third arrival.

No assisted lookup falls outside the measured phase range. The 40 ps
skew correction clips three full events, two logic events and three cut
events with measured inputs. In all three cases this includes XOR 474
on launches 2 and 6. The projected replay clips only full launch 6 at
that XOR. Neither limit explains the logic bit 9 discrepancy.

## Reproduce

Run from `wave-lab` with Python 3.10+, NumPy and the sibling checkouts.

```sh
python3 -B -m unittest discover -s reports/dispersion/tree_replay
python3 -B reports/dispersion/tree_replay/residuals.py --check
```

The script reads only the exact case names `full`, `logic` and `cut`.
Use `--input PATH` to select another pulse archive. It requires one
correct, complete pulse for every input, gate and relaunch, and checks
the input words and rail logic. The [event table](residuals.csv) lists
each gate's measured and predicted arrivals, trigger IDs, skew, phase
and error. `projected_error_ps` equals `local_error_ps` plus
`inherited_ps`, the change in the prediction caused by replacing
observed inputs with projected ones. The [bit table](bits.csv) gives
mean arrival, range and the two extreme launches for each output.
