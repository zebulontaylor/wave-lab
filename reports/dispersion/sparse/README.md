# Spacing the assisted gates

At ±2% independent data and timing errors, one assisted AND every **four
gates** can keep rising edges aligned indefinitely in the isolated-gate
model. At TT its allowed four-gate hop spans just 0.086 ps. One assist
every **three gates** leaves 5.27 ps of hop tolerance and cuts the steady
peak spread from 157.46 to 36.30 ps.

These are bounds on **phase relative to the traveling timing signal**.
The [SKY130 AND sweep](../../../../wave-physical/surfing/README.md#measure-the-gate)
uses 1.8 V, 25 °C and a 6 fF load. Its TT, FF and SS rows change process
only. The model repeats the same 150 ps input and 250 ps timing pulse at
every assisted gate. Changes to pulse shape and loading in a
[connected chain](../../../../wave-eda/variation/SURFING.md#check-against-connected-gates)
can shift these results substantially.

## Where the limit comes from

Each group of `m` gates ends with an assisted gate. The preceding `m−1`
gates hold FAST low and each take the measured unassisted delay `S`.
Write `R = (m−1)S`. At an assisted input let `x = data time − FAST time`.
The [interpolated response](../../../../wave-eda/variation/surfing.py)
`D(x)` repeats every launch period `T`. Phase itself stays unwrapped so
that changing pulse indices remains visible.

Between consecutive assisted inputs the nominal hop is `H`. Each data
delay and timing delay can independently vary by a fraction in `[−e,e]`.
Each timing segment has a fixed delay shared by all launches. Data
errors can change between launches.
The earliest and latest possible successor phases from a given `x` are

```text
early(x) = x + (1−e)(R+D(x)) − (1+e)H
late(x)  = x + (1+e)(R+D(x)) − (1−e)H
```

Even the earliest successor must move later in the unassisted gap.
Even the latest must move earlier at maximum assistance. Applying
[Winters and Greenstreet, Eq. 4](https://www.cs.ubc.ca/~mrg/mypapers/micro03.pdf#page=5)
to this group gives an open interval for `H`. Balancing the two
fractional limits maximizes tolerable error.

```text
A = min D       B = R+A        C = mS       q = (1+e)/(1−e)
Bq < H < C/q    H* = √(BC)     e < (C−H*)/(C+H*)
m < (1−A/S)(1+e)²/(4e)         for e > 0
```

For 1%, 2%, 3% and 5% the largest integer strides allowed by this
inequality are 7, 4, 2 and 1 respectively at all three process corners.
At 2% and `m=5` the bounds conflict even if we replace the gap delay
with the largest sample, which exceeds `S` by up to 0.001 ps.

The script verifies that both phase maps increase on every interpolation
segment. This makes propagating the endpoints exact for the stated
error intervals. When each level has just two crossings, the leading
crossings of `D` at levels `Hq−R` and `H/q−R` give the early and late
fixed points. They enclose
the invariant interval. The trailing crossings at those same levels,
the first shifted back one period, bound its open basin of attraction.

At TT with `m=4` and ±2% errors, **86** integer-fs hops meet the speed
inequalities, from 248.796 through 248.881 ps. Only **66** satisfy the
two-crossing test. Small ripples in the interpolated curve introduce
extra roots at 248.797, 248.809–248.821 and 248.856–248.861 ps. All 86
still confine the selected launches. At −250 ps the earliest successor
moves later and at +110 ps the latest moves earlier. Monotonicity keeps
the entire interval inside itself. The optimum `H*` has two crossings
per level.

## Launch and sampling

Use `H = H*` at each process. Set the first FAST time to `R−x*`
relative to the launch center, where `x*` is the leading crossing of
`D(x*) = H−R`. At TT with `m=4`, the first three gates take 194.28 ps
nominally and FAST rises at 223.14 ps. The next FAST arrives one
248.84 ps hop later. For each process the full launch span is `√(AS)`
and `T = 24√(AS)`, held fixed as the stride changes.

Stage `n` means after `n` gates. Actual timing taps occur at
`n = m−1, 2m−1, …`. Between taps the phase reference advances by
`p = H/m` per gate, starting at `R−x*−(m−1)p` with no initial error.
Each segment, including the prefix before the first tap, takes
`p(1±e)`. Thus a whole hop can drift by `±eH`. A fixed-clock receiver
can see up to `2enp` additional spread from reference drift at stage `n`.

In steady operation the width peaks at the assisted input. The width
immediately after the assist is smaller by `2e(m−1)(S+p)`, exactly the
growth through the next unassisted gates.

| TT stride | Hop (ps) | Error limit | Stage 24, no errors (ps) | Stage 24, ±2% (ps) | Stage 96, ±2% (ps) | Steady peak / post, ±2% (ps) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 53.84 | 9.209% | <0.001 | 8.57 | 8.57 | 8.57 / 8.57 |
| 2 | 119.10 | 4.191% | 0.021 | 14.61 | 14.37 | 19.34 / 14.37 |
| 3 | 184.01 | 2.715% | 0.333 | 32.69 | 26.22 | 36.30 / 26.21 |
| 4 | 248.84 | 2.009% | 1.338 | 59.64 | 69.03 | 157.46 / 142.22 |
| 5 | 313.64 | 1.594% | 5.410 | 96.97 | 159.44 | No lock |

The calculation uses the unrounded hops. At stride four the TT
invariant endpoints lie on nearly flat parts of
the delay curve. Both endpoints first come within 1 ps of their limits
at stage 13,491. This slow convergence and the tiny hop window are
sensitive to interpolation of the 10 ps sweep. Using the TT hop unchanged
fails at FF and SS for every stride in the table. Scaling it by the ratio
of local to TT unassisted delay restores lock through stride four in
the model. This assumes ideal tracking.

At TT with stride five and ±2% errors the worst late edge passes the
nominal trailing crossing at stage 399. The first stage where
`T − width ≤ (1+e) recovery` is 457. Continuing the isolated events alone,
the late phase exceeds `x*+T` at stage 629.

For a fixed pulse train, `T − width` bounds adjacent input spacing from
below. The screen combines phase extremes from potentially different
chains and uses the isolated sweep's recovery time. It cannot establish
pulse survival or a collision. With launch-dependent timing delays this
spacing bound no longer holds. For example, at stable phase in a fully
assisted chain, slow both paths by 2% for one launch and speed both by
2% for the next. Both phases stay fixed while the absolute spacing
shrinks by `0.04nH` after `n` gates.

## Reproduce

From `wave-lab` with Python 3.10+ and both sibling checkouts, run

```sh
python3 -B -m unittest discover -s reports/dispersion/sparse
python3 -B reports/dispersion/sparse/spacing.py | cmp - reports/dispersion/sparse/results.json
```

The [tests](test_spacing.py) enumerate launch edges and delay-error signs
through eight gates and check the hop bounds on a 1 fs grid.
The [results](results.json) include each TT stage through 96, then
selected assisted inputs for the slow and slipping trajectories.
`e0` and `e2` select nominal and ±2% errors. The two `hop_open_ps`
entries are the lower and upper inequalities. Reversed bounds mean the
window is empty.
