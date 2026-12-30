# Receiver spread on matched four-wave launches

At TT and 1,500 ps, the [routed 2 × 2 tile](../../four_wave/README.md)
with 21 midpoint bits per dot narrows the final arrival spread on 21,655
of 38,622 standard dot results and 20,999 of 38,411 stress results.
Both layouts capture launch `n` at edge `n + 4`. The hybrid also captures
intermediate values at `n + 2`.

| Stream | Direct median / p99 (ps) | Hybrid median / p99 (ps) | Median paired change (ps) |
| --- | ---: | ---: | ---: |
| Standard | 437.568 / 855.504 | 381.943 / 892.445 | −36.162 |
| Stress | 420.967 / 837.518 | 377.929 / 856.704 | −27.466 |

The [paired change](pairs.csv) subtracts the direct spread from the
hybrid spread for each launch and dot. The two layouts can have different
results at the median rank. On the standard stream the hybrid spread
first exceeds the direct spread at the 83rd [integer percentile](quantiles.csv).
On stress it crosses at the 80th. Both maximum spreads fall.

## Which bits set the spread

The standard median of the earliest changed-bit arrivals moves from
5,549.440 to 5,469.092 ps after launch. The median of the latest arrivals
moves further, from 6,021.029 to 5,856.214 ps.

The largest p99 increase occurs on [dot 10](dots.csv), row 1 and column 0.
Its standard p99 rises from 751.834 to 998.849 ps. On that hybrid dot,
bits 0–2 settle between 5,469.092 and 5,499.913 ps. The [p99 arrivals](bits.csv)
for bits 7 and 8 are 6,465.939 and 6,519.791 ps. Across all four dots,
338 of the 391 standard hybrid results at or above p99 end on bit 7 or 8.

On standard launch 4607, dot 10 changes from 299 to 143. Bits 2, 5, 7
and 8 settle within 16.855 ps on the direct route. With the midpoint,
bit 2 settles at 5,483.829 ps and bit 7 at 6,465.939 ps, 982.110 ps apart.

## Final arrivals and all activity

For each D pin, use the interval between the local captures of words
`n − 1` and `n`. Launch zero has no preceding capture. Both metrics use
the same [dots with at least two changed bits](counts.csv).

- **Final** takes the last D transition on each changed bit and subtracts
  the earliest of those times from the latest.
- **Activity** measures the first to last D transition across all ten pins,
  including pulses on bits that return to their previous value.

On standard launch 8455, dot 10 changes from 278 to 258. The hybrid
settles bits 2 and 4 just 22.866 ps apart. Bits 5–8 each toggle twice,
extending the activity interval to 1,034.548 ps. Across the standard
stream the median activity falls from 552.521 to 464.124 ps.

## Reproduce

From `wave-lab` with Python 3.10+ and NumPy, regenerate the five CSVs
and check them against the saved measurements.

```sh
python3 -B reports/dispersion/four_pairs/analyze.py
python3 -B -m unittest discover -s reports/dispersion/four_pairs
```

The [archive](traces.npz) stores each 64-bit input once per stream.
For each layout it stores the first and last transition offsets in fs
from source edge `50,001,000 + n × 1,500,000` and the transition count.
Array axes are launch `1…9999`, dot `00, 01, 10, 11` and bit `0…9`.
A zero count gives two zero timestamps. Percentiles use the nearest
rank `ceil(p × N / 100)`. The bit table includes all changed-bit intervals
for arrival times and counts. Its `first` and `last` columns count the
endpoints of eligible dots. The `tail_` columns restrict those counts
to spreads at or above the pooled p99 for that stream and layout.

To reconstruct the archive from the four saved CAE runs under
`../wave-physical/build/vcs`, run

```sh
python3 -B reports/dispersion/four_pairs/collect.py
```

The collector checks stimulus alignment, arithmetic, local capture times
and every D transition. [Sources](sources.json) records the run IDs,
clock insertion delays and hashes. The analysis checks the counts,
medians, p99 values and maxima against the [published results](../../four_wave/data/simulation.json).
