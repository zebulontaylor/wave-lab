# Receiver settling and quiet time

The [matched gate traces](../matched/analysis.md) give every D transition
for nine layouts at TT with a 3444 ps clock. This comparison uses the
same inputs, launch IDs and two-cycle capture schedule. The exporter
reconstructs the stimulus and D logs and verifies their hashes before
measuring times.

## Three spans per word

For launch `i`, collect each bit's D events strictly between its local
captures of launches `i − 1` and `i`. Time zero is the source rising
edge that launched word `i`. Each span is the latest included event
minus the earliest, in ps.

| Field | Events included |
| --- | --- |
| `changed` | Last event on each bit whose expected value changes |
| `settled` | Last event on every active bit, including pulses on unchanged bits |
| `activity` | Every event, including the first edge of a pulse |

The [summary](summary.csv) uses the 9719 launches where at least two
expected bits change. The `mixed` subset changes bits in both groups
0–3 and 4–9. The `one_bank` subset changes bits in just one group.
The 24 launches with nine changes form the `nine` subset. The
[paired differences](pairs.csv) subtract the left span from the right
span for each identical launch before taking percentiles. All percentiles
interpolate at zero-based rank `p × (N − 1) / 100`.

The [examples](examples.csv) give every D event at the nine-bit launches,
the largest span increases and each design's shortest common quiet interval.
For `csax_latchpad` at launch 8970 the sum changes from 184 to 312.
Bits 7 and 8 settle at 4731.380 and 4834.888 ps. Bit 5 pulses at
4178.892 and 4622.383 ps. Adding its last edge widens the span from
103.508 to 212.505 ps. Including its first edge gives 655.996 ps.

## Quiet time at capture

For every local capture, find the closest D events strictly before and
after it anywhere in that pin's trace. A gap can cross multiple periods
when a bit stays constant. Let `p` and `q` be the positive distances
to those two events at a pin. The [quiet table](quiet.csv) reports five
measurements per launch across all ten pins.

- `pre` and `post` are the smallest `p` and `q` respectively.
- `common` adds those two minima. It measures the intersection of quiet
  intervals after aligning each pin's local capture to time zero.
  Different pins can limit the two sides.
- `local` is the smallest single-pin width `p + q`.
- `source` is the time from the latest preceding D event to the earliest
  following event on the original simulation clock. With insertion `s`
  at each pin, this width is `min(p − s) + min(q + s)`.

The bench stops observing each pin 0.9 periods after its final capture.
If no following D event appears, the observation limit gives a lower
bound. A smaller observed gap can still determine the minimum exactly.
The last capture has no observed successor on any pin. The [paired
quiet comparisons](quiet_pairs.csv) use all 10,000 captures for `pre`
and the first 9999 for the other four measurements. The deltas again
subtract left from right, so a positive value means a longer interval.

These intervals describe this simulated stream. They omit setup and
hold requirements, clock uncertainty and untested inputs. Use the
[routed timing analysis](../tree_sta/README.md) for static limits.

## Reproduce the comparison

Run from `wave-lab` with Python 3.10+. The tests regenerate the five
CSV tables from the [archive](../matched/traces.json.gz).

```sh
python3 -B -m unittest discover -s reports/dispersion/settling
python3 -B reports/dispersion/settling/study.py --detail --out build/settling
```

`words.csv.gz` includes all 9999 consecutive word pairs per layout,
including unchanged sums and single-bit changes. A span is empty when
its event set is empty. `captures.csv.gz` gives all 10,000 captures per
layout. A true `_censored` field marks a lower bound.
