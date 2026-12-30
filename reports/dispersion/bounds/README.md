# Arrival spread at a fixed clock and a forwarded strobe

At TT with ±2% delay errors, the full arrival spread falls from **53.84 ps**
to **13.54 ps** after five stages. It then grows to **77.53 ps** at stage 36,
while the spread relative to the local timing pulse falls to **8.57 ps**.
The clock and the strobe see different uncertainties in the same data.

The [series](series.csv) uses the [isolated AND sweeps](../../../../wave-physical/surfing/README.md)
and the [phase model](../../../../wave-eda/variation/surfing.py). TT, FF
and SS vary process at 1.8 V and 25 °C. Each gate repeats the same
piecewise linear delay curve `D`. The nominal hop is
`F = sqrt(min(D) × S)`, where `S` is the delay with `fast` held low.
The period is `T = 24 F`. Launch phases span `x* ± F/2` about the
leading crossing `D(x*) = F`. Data and timing delays may each vary
independently by ±`e` at every stage. These are bounds on a scalar model.

| Process | Stage 5 arrival | Stage 36 arrival | Stage 36 phase | Grounded arrival | Matched arrival |
| --- | ---: | ---: | ---: | ---: | ---: |
| TT | 13.54 | 77.53 | 8.57 | 147.09 | 131.37 |
| FF | 10.80 | 61.59 | 6.67 | 117.08 | 104.36 |
| SS | 16.97 | 102.46 | 10.37 | 194.78 | 173.61 |

All spans are in ps at ±2%. The last two columns compare stage 36 with
constant data delays `S` (`flat_s`) and `F` (`flat_f`). Both controls
use the same launch range and timing reference as `surf`. For a constant
delay `B`, the arrival span is `F + 2neB` after `n` stages. Subtracting
the uncertain timing reference adds another `2neF` to the phase span.

## Why the extremes differ

Measure data arrival `A` and timing arrival `P` from the first timing
edge `P₀ = 0`. The signed phase is `x = A − P`. A common shift of the
time origin leaves both spans unchanged. With data and hop errors `d`
and `f`, one stage gives

```text
A′ = A + (1+d) D(x)
P′ = P + (1+f) F
x′ = A′ − P′
```

The [checks](checks.json) cover the smallest interval containing both
the launch range and the [steady phase interval](https://www.cs.ubc.ca/~mrg/mypapers/micro03.pdf#page=5).
At its left endpoint the earliest phase moves right or stays put.
At its right endpoint the latest phase moves left or stays put.
Every intersecting segment satisfies `0 ≤ 1 + (1+d) D′ ≤ 1` for both
error extremes. Thus phase order is preserved and the interval is
invariant. At ±10% the hop inequalities have no solution in any corner.
The series covers 0, 1, 2, 5, 8 and 9%.

For two states in the interval, let `m` be the secant slope of `D`
between their phases. At fixed `d`, their arrival difference obeys

```text
ΔA′ = a ΔA + (1−a) ΔP        a = 1 + (1+d) m
```

Here `0 ≤ a ≤ 1`, so increasing both arrival times cannot advance
the next data event. Increasing either delay error also preserves the
order of the two absolute times. This proves that the earliest absolute
arrival uses the earliest input and `d = f = −e` throughout. The latest
uses the latest input and `d = f = +e`. Both histories are attainable.
The phase extrema instead use opposite signs for `d` and `f`.

With aligned errors the phase update is `x′ = x + (1±e)(D(x) − F)`.
Both histories converge to the same `x*`. The absolute span is
`2neF` plus the shrinking phase difference between **those two
histories**. At TT stage 36 the difference is below 0.000001 ps.
Adding the full phase span to the pulse span gives the looser
[86.09 ps upper bound](../../../../wave-eda/variation/SURFING.md#what-a-receiver-still-has-to-tolerate).

## Sampling a stored result

Assume a receiver holds the value until the next event. Let `b` be its
latest settling delay plus setup and `c` its earliest change delay
minus hold. Place the first timing edge `L` after the root launch.
The first inequality limits the fixed root edge `kT`. The second limits the
delay `δ` from the local pulse to the strobe.

```text
L + Amax + b ≤ kT ≤ L + T + Amin + c
    xmax + b ≤ δ  ≤     T + Amin + c − Pmax
```

The strobe follows the current pulse, so setup depends on phase.
Hold must allow an early **next** wave after a late current pulse.
If both waves share identical hop delays, the strobe's upper limit
becomes `T + xmin + c`. The displayed bound allows independent waves.

For scale, use the [TT dual-rail receiver](../../../../wave-physical/surfing/io/README.md#use-the-receiver-limits)
with 220 ps settling and 100 ps contamination delays. Assume 5 ps
each for setup and hold, `L = 1.5 F` and ±2% errors. The root period
is 1292.13 ps.

| Stage | Root window (ps) | Legal root edges | Strobe offset (ps) |
| --- | ---: | --- | ---: |
| 20 | 1376.64–2495.70 | None | 201.78–1316.63 |
| 36 | 2255.29–3339.89 | 2 | 201.78–1282.18 |

At stage 20 the first root edge misses setup and the second misses
hold. A 220 ps strobe delay works at both depths. These examples assume
the receiver's pulse width, gap and load requirements are met. The scalar
model tracks only rising edges. A physical boundary also needs valid
pulses, retention through hold and a checked transfer back to the root
clock. A register can restart the phase band after successful capture
if it launches both data and the next timing pulse from the capturing edge.

## Reproduce

From `wave-lab` with Python 3.10+ and the sibling checkouts, run

```sh
python3 -B reports/dispersion/bounds/bounds.py
python3 -B -m unittest discover -s reports/dispersion/bounds
```

The script writes 1,998 rows to `series.csv` and records input hashes,
slope bounds and capture windows in `checks.json`. The tests regenerate
both files and enumerate all 512 four-stage endpoint histories per
corner, model and selected error level.
