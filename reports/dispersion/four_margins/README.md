# Four-wave timing margin at TT

At 1,500 ps, the [routed 21-bit midpoint](../../four_wave/README.md)
tolerates about **±1.167% data delay variation** with the clock guards
enabled. The limit comes from two successive delay cells feeding bit 9
of dot 10. Moving the midpoint clock shifts both words at those cells by
the same amount. It cannot increase their separation.

| Symmetric variation | Periods at zero shift (ps) | Periods with a selectable shift (ps) | Allowed shift at 1,500 ps |
| --- | --- | --- | --- |
| Clock guards only | 1,473–1,523 | 1,461–1,540 | −23 to +55 ps |
| ±1% | 1,494–1,507 | 1,494–1,524 | −7 to +27 ps |
| ±1.2% | 1,502–1,504 | 1,502–1,521 | None |
| ±1.5% | None | 1,513–1,516 | None |
| ±2% | None | None | None |

On a 1 ps grid the unshifted clock peaks at **±1.245% at 1,503 ps**.
With ideal midpoint shift the peak is **±1.559% at 1,515 ps**, at +17
or +18 ps. At 1,516 ps the two hold limits leave only +17 ps at the
frontier. Only 1,500 ps lies on the [100 ps grid](../../../../wave-eda/variation/bounds.py)
inside the guarded ranges. The 1 ps sweep uses the integer periods and
shifts accepted by the [gate bench generator](../../../../wave-physical/pareto/gate/prepare_depth.py).
These are deterministic timing estimates with fixed clock insertion and
one extracted RC network. They do not measure yield or test new clock settings.

## How to read the frontier

[frontier.csv](frontier.csv) gives the last passing whole ppm at each
period. A blank means failure at zero variation. Shift bounds apply at
`shifted_ppm`. Each limit names the check that fails one ppm higher, or
at zero if the range is empty. The zero-shift limit moves from
second-section setup to the consumer check at 1,482 ps and to
second-section hold at 1,504 ps. With selectable shift, setup binds at
1,461 ps, the consumer binds at 1,462–1,515 ps and the two holds bind
at 1,516–1,540 ps.

[slices.csv](slices.csv) gives zero-shift slack and the endpoint shift
interval at each variation. Filter by `shifted_ok` before plotting the
interval. At ±1.5% and 1,500 ps, +1 to +12 ps clears the endpoints but
the consumer is still 13 ps short.

## Inequalities and rounding

Use the [paired stress model](../../four_wave/guard.py). Let `f` be
fractional variation, so 1% means `f = 0.01`. Multiply clock-to-Q and
subsequent data delays by `1−f` for early arrivals and `1+f` for late
arrivals. Keep launch and capture clock insertion and cell requirements
fixed. Clip negative requirements to zero. Reserve 20 ps uncertainty
and another 20 ps at internal outputs for quiet time.

For the periods shown, jitter plus rounded drift is
`5 + ceil(0.001T) = 7` ps. Differential skew is 20 ps. The
[clock budgets](../../../../wave-eda/variation/bounds.py) give
`2T−34` for setup, require the next wave to stay out for `T+27`,
and leave `T−27` for internal separation and pending events. Both
guarded half cycles must also satisfy the 1,143 ps full-period clock
width floor. Round late arrivals up and early arrivals down to whole
ps after subtracting capture latency. For section slacks `S1,H1,S2,H2`
at zero shift, delaying the midpoint by δ adds `δ,−δ,−δ,δ` respectively.
Therefore the endpoints allow

```text
max(−S1, −H2) ≤ δ ≤ min(H1, S2).
```

The [consumer check](../../../../wave-eda/balance/mixed.py) requires
strict separation. Its active constraints, including uncertainty in ps,
are

```text
wp_delay_94_0/A    1432.551 + 3325.103 f < T − 27
wp_delay_94_1/A    1428.384 + 3823.436 f < T − 27
```

The second cell takes over near 0.8362%. At 1,500 ps its bound is
`f < 44.616 / 3823.436`. In the reduced model 11,669 ppm passes with
zero whole ps to spare and 11,670 ppm fails. Treat the last ppm as
sensitive to the 1 fs resolution of the saved arrivals.

## Comparisons

The [direct route](../../four_wave/data/direct_route.json) already
fails without guards. Its 1,472 ps hold ceiling credits a −6 ps library
hold at `d11_192_/D:fall`. Clipping it to zero, as for the midpoint,
gives `floor((4431−20)/3) = 1470` ps. Setup needs 1,506 ps and the
[consumer](../../four_wave/data/direct_pulse.json) needs 1,621 ps.

The [15-bit estimates](mid15.csv) reproduce the nominal period limits
of the [three padding plans](../../four_wave/plans/). The unshifted
plan fails nominally. At 1,500 ps the +200 and +400 ps plans tolerate
about ±2.23% and ±2.46% respectively before first-section setup fails.
Each uses different padding, the original `compact_cut15` arcs, the
[estimated chain delays](../../../../wave-eda/balance/pareto/local.py)
and the original clock width floor. The shifted clocks are ideal and
neither plan has been rerouted.

## Reproduce offline

From `wave-lab`, with Python 3.10+ and the sibling `wave-eda` checkout,
run `python3 -B reports/dispersion/four_margins/analyze.py`. It checks
the nominal shift windows, all saved guard slacks and pins, the direct
and 15-bit limits and the generated tables.

Add `--extract` to rebuild [constraints.json](constraints.json) in memory
from the original `build/four_wave` reports and the sibling
`wave-physical/build` gate and trial files. Add `--write` to replace
the tables. [Extraction](extract.py) propagates rise and fall paths from
the early and late SDF fields, checks nominal arrivals within 8 fs and
uses the saved 21-bit arrivals where one launch dominates. It discards
a path only when another dominates at both 0% and 5%, allowing 2 ps
for separate internal rounding. Each retained row records the pin,
nominal cost and slope in fs. Internal rows also store the negated
early arrival and its slope so both edges round independently.
