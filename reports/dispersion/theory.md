# Timing spread with depth

For a given launch, a surfing gate can narrow the range of arrivals relative
to a local timing pulse while the range seen by a fixed clock grows. The
distinction matters when choosing both the spacing of assisted gates and
the position of the next register.

## Two ways to measure the same event

Measure the data arrival `A` and the intended pulse arrival `P` from the
same nominal launch edge. The signed phase is `x = A − P`. Use
`W(y) = max y − min y` over the specified launches, paths and delay errors.
Subtracting a different actual input arrival from each sample would measure
propagation delay and remove that input's launch time.

Assume a gate's delay depends only on that phase. Write `D(x)` for the
nominal gate delay and `F` for the time the pulse takes to reach the next
stage. With fractional errors `d` and `f`, one step gives

```text
A′ = A + (1+d) D(x)
P′ = P + (1+f) F
x′ = x + (1+d) D(x) − (1+f) F
```

Only `D` repeats with the launch period `T`. Keep `x` unwrapped so a wave
that attaches to the next pulse stays one period late.

The slope `a = 1 + (1+d) D′(x)` measures how much launch skew survives.
An ordinary gate in this model has constant delay and `a = 1`. On a falling
delay curve with `0 ≤ a < 1`, the late event gains on the early one.
For fixed errors, the sensitivities of `A′` to `A` and `P` are `a` and
`1 − a`. Both are nonnegative there. If every trajectory stays in that
range, the initial pulse is fixed and all error combinations are allowed,
the latest absolute arrival uses the latest launch and **slow data and
slow timing** at every stage. The latest phase uses **slow data and fast
timing**. Adding `W(P) + W(x)` can overestimate `W(A)`.
The [absolute bounds](bounds/README.md) check the required slopes.

For the affine approximation `x′ = a x + c + η`, let the additive error
`η` span a full width `b`. With `a ≥ 0` and freely combinable extremes,
`W′ = a W + b`. If each stage adds independent random noise of
variance `v`, the variance follows `V′ = a² V + v`. For ordinary stages,
worst-case width grows linearly and independent jitter's standard deviation
grows as the square root of depth. A shared process offset can accumulate
coherently. An interval alone gives no failure probability.

## Capture by the intended pulse

For `|d|, |f| ≤ e < 1`, positive delays and continuous, nondecreasing arrival
maps, propagate the phase interval `[l, u]` as `[L(l), U(u)]`, where

```text
L(x) = x + (1−e) D(x) − (1+e) F
U(x) = x + (1+e) D(x) − (1−e) F
```

Suppose each map has exactly two fixed points per period. It crosses
the identity downward at the leading edge and upward at the trailing edge,
as in
[Winters and Greenstreet, Fig. 5](https://www.cs.ubc.ca/~mrg/mypapers/micro03.pdf#page=4).
Call the leading roots `l*, u*` and the trailing roots `rL, rU`,
respectively, with `rL − T < l* ≤ u* < rU ≤ rL`. Then `[l*, u*]` is
invariant by monotonicity. Within `(rL − T, rU)`, iterating the lower and
upper maps takes the endpoints toward `l*` and `u*`, respectively.
Each map moves toward its leading root and cannot
jump across it. This guarantees convergence for a closed launch interval
strictly inside that basin. Beyond `rU`, repeated upper extremes can slip
to the next pulse. The [gate sweep](../../../wave-eda/variation/SURFING.md#when-the-wave-loses-alignment)
gives an example where 2 ps separates launches that approach different pulses.

## How to space assisted gates

Consider a repeating block with `m` identical assisted gates and `n`
ordinary gates of nominal delay `S`. Let `k[j]` count ordinary gates after
assist `j`. Set the timing hop between consecutive assists to `F + k[j] S`,
so an extra ordinary gate adds the same nominal delay to both paths.
With the same independently selectable error bounds on each delay, the
next assisted input has endpoints

```text
l′ = L(l) − p k[j]        u′ = U(u) + p k[j]        p = 2 e S
```

**Balanced spacing minimizes the largest steady phase width at the
assisted inputs.** For `μ = n/m`, use
`k[j] = floor((j+1) μ) − floor(j μ)`. This holds among schedules whose
periodic endpoint trajectories lie in a common interval where every
secant slope of `L` and `U` is in `[0, a]` for some `a < 1`.
The bound concerns repeated blocks. Check startup, unequal loads, absolute
clock timing and pulse recovery separately.

For intuition, if both maps are affine with slope `a` and intercept
difference `b`, the pre-assist width follows `W′ = a W + b + 2 p k[j]`.
Summing over a period gives mean width `(b + 2 p μ)/(1 − a)`. When `μ`
is an integer, equal gaps attain that mean everywhere. Other placements
with the same mean can exceed a local width budget.

**Proof for nonlinear gates.** In the balanced schedule, any `r`
consecutive gaps sum to at most `ceil(r μ)` by subtraction of the floors.
In any competing schedule, end at a maximum of the cumulative sum of
`k[j] − μ`. This sum repeats each period. Every trailing group of `r`
gaps there sums to at least `ceil(r μ)`.

Compare this endpoint to any endpoint in the balanced schedule. Use
either outward coordinate `z = u` or `z = −l`. Each follows
`z′ = g(z) + p k[j]`, with `g(z) = U(z)` or `g(z) = −L(−z)`, respectively.
Subtract the balanced trajectory from the competing one. Number the gap
differences `Δk[r]` from most recent to oldest. Expanding the endpoint
difference `Δz` over one period and using periodicity gives

```text
(1 − w[m+1]) Δz = p Σ w[r] Δk[r]     for r = 1, …, m
w[1] = 1
w[r+1] = w[r] × secant slope of g at the two inputs r steps back
```

For equal inputs use `a/2` as the slope since it multiplies zero. The
weights never increase and `w[m+1] < 1`. Every prefix sum of `Δk` is
nonnegative, so summation by parts gives a nonnegative weighted sum.
The chosen competing interval therefore contains every balanced interval.

If `p > 0` and all secant slopes are strictly positive, the weights
strictly decrease. A schedule differing by more than rotation has at
least one strictly positive prefix sum in every comparison. Its peak
width is then strictly larger.

### Check all 84 placements

The [calculation](schedule.py) uses the [isolated TT sweep](../../../wave-physical/surfing/results.json)
with `e = 0.02`, four assisted gates and six ordinary gates. It applies the
[uniform-spacing hop rule](sparse/README.md#where-the-limit-comes-from)
to the mean gap, fixing `F + μ S = sqrt((min D + μ S) (S + μ S))`.
All pre-assist endpoints stay in the tested contracting range of
−60 to 0 ps. These are predictions for the interpolated curve.

| Ordinary gates after each assist | Peak phase width |
| --- | ---: |
| 1, 2, 1, 2 | 28.159 ps |
| 1, 1, 2, 2 | 29.583 ps |
| 0, 0, 3, 3 | 36.146 ps |
| 0, 0, 0, 6 | 43.300 ps |

Run `python3 -B reports/dispersion/schedule.py` from `wave-lab`.
Only the two rotations of the alternating pattern attain the minimum.

## When a register can restart the band

Let `[E, B]` bound arrivals at the register input relative to launch,
including launch clock-to-Q. For data retained until the next wave, a capture
at `C = k T + φ` must satisfy the [timing checks](../../../wave-eda/timing/README.md#timing-model)
with residual uncertainty `J` charged once per check.

```text
B + setup + J ≤ C ≤ T + E − hold − J
```

For example, take arrivals of 102–180 ps, setup and hold of 5 ps each,
`k = 2` and `φ = J = 0`. At `T = 95 ps`, capture at 190 ps lies in
185–192 ps. At `T = 110 ps`, the next wave can arrive at 212 ps, before
capture at 220 ps. The arrival width stayed at 78 ps.

For an output that resets earlier, use its earliest invalidation time in
the hold check. At an internal node requiring time `R` between events,
check `B + R + J ≤ T + E` using that node's arrival bounds.
[Equation 1 of the paper](https://www.cs.ubc.ca/~mrg/mypapers/micro03.pdf#page=2)
gives a separate sufficient condition for each gate. Its latest current
output must settle before the earliest next input on **any** fan-in,
`B_out + J < T + E_in`. For example, an exact 60 ps delay with 50 ps
spacing and zero guard passes a same-node spacing check with no reset
requirement but fails this cross-gate check. For pulsed logic, also check
that the inputs overlap long enough. A later assist cannot restore a
missing pulse.

After successful capture, the new spread relative to the capturing edge
is the clock-to-Q range. This is the affine case `a = 0`. Restart the
timing pulse there as well to remove upstream pulse drift from the new
phase.
