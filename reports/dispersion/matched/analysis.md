# Measure receiver arrival spread

The [case table](cases.csv) compares the last D transitions at the ten
result flops. Each run drives the same 10,000 operand pairs in order.
The first 96 words exercise full-scale, walking and opposing changes.
The remaining words use the low 32 bits of a 64-bit xorshift sequence.
The bench expects each result two rising edges after launch.

For launch `i`, use the source edge at `50,001,000 + i × period_fs` as
time zero. A bit's capture interval starts at its local capture of word
`i − 1` and ends at its local capture of word `i`. Subtract the source
edge time from the last D transition in that interval when the result
bit changes. This includes clock insertion, storage and routing.
Launch zero has no preceding capture.

The 9,999 intervals per bit give 99,990 bit intervals and 44,392 changed
bits per case. A multiple-transition interval contains at least two D
changes, including pulses on bits whose values agree at both captures.
The percentiles interpolate at rank `p × (N − 1) / 100` in the sorted
samples. Times in the CSVs are in ps.

- [Cases](cases.csv) pool all changed bits. `span_ps` covers the earliest
  and latest arrivals across the stream. `max_pin_span_ps` takes the widest
  single pin. `worst_word_ps` takes the largest spread among bits changing
  on the same launch. Word statistics cover the 9,719 launches with at
  least two changed bits.
- [Bits](bits.csv) give the individual arrival distributions and counts.
  `changed_multi` and `unchanged_multi` partition `multi_intervals`.
- [Counts](counts.csv) group launches by the number of changed bits. A
  single changed bit has zero spread. An unchanged word has no arrival
  sample. [Nine](nine.csv) gives the TT 3444 ps arrival times for the 24
  launches with nine changes. None of the launches changes all ten bits.
- [Pairs](pairs.csv) compare the same launches and changed bits at TT
  3444 ps. Each delta subtracts the left layout's word spread from the
  right layout's spread. A negative delta means the right layout has
  a narrower spread for that launch.
- [Periods](periods.csv) pair each layout's earlier TT run with its
  3444 ps run. [Period bits](period_bits.csv) give the corresponding
  changes in final D arrival for each bit. The earlier cut and csa5
  benches checked launch D and Q before the addition of per-input
  `LAUNCH` log lines.

## Rebuild the tables

From `wave-lab` with Python 3.10+, run the checks and export the detailed
tables. The [source manifest](sources.json) records the gate and log
hashes. The [trace archive](traces.json.gz) stores every D transition
as an integer offset in fs from its word's source edge. The first and
last groups retain events before the first capture and after the last.
The exporter reconstructs the original stimulus and receiver logs and
checks their hashes before computing statistics.

```sh
python3 -B -m unittest discover -s reports/dispersion/matched
python3 -B reports/dispersion/matched/analyze.py --detail --out build/matched
```

`build/matched/words.csv.gz` gives the input, consecutive sums and changed
bit mask per launch. `events.csv.gz` gives one row per bit interval.
An empty `arrival_ps` means the bit held its previous value at capture.

To collect fresh results from [run.py](run.py), supply its `cases.json`
with absolute gate and log paths. The sibling `wave-physical` checkout
provides the [gate checker](../../../../wave-physical/gate/check.py) and
[storage checks](../../../../wave-physical/csa_explore/gates/midpoints.py).
The `--controls` flag also reads the earlier TT logs from
`wave-physical/build/vcs`.

```sh
python3 -B reports/dispersion/matched/analyze.py --runs build/dispersion-matched-ID/cases.json \
  --controls --out build/matched
```
