# Timing spread with a wandering pulse

At 36 stages, surfing can narrow the spread of data around a pulse while
increasing the spread of latency from launch. With independent 1 ps rms
data errors and 1.25 ps rms timing-hop errors, the model gives these
standard deviations in ps at the last data input.

| Chain | From launch | From local pulse | Between two paths |
| --- | ---: | ---: | ---: |
| Wave | 6.000 | 9.605 | 8.485 |
| Surf | 7.310 | 1.846 | 1.631 |
| Surf with a register every six stages | 2.579 | 1.846 | 1.631 |
| Register every stage | 1.000 | — | 1.414 |

The two paths carry the same wave and share a timing pulse. Their
difference cancels the pulse's motion. A receiver following the pulse sees
the phase spread. A fixed clock sees the launch-relative spread. The wave
row uses a hypothetical pulse for comparison only.

## Model

[Winters and Greenstreet, §3](https://www.cs.ubc.ca/~mrg/mypapers/micro03.pdf#page=4)
describe how the pulse speeds up a late event. The
[isolated AND sweep](../../../../wave-physical/surfing/results.json) at TT
gives a nominal hop of 53.839 ps and stable phase of −27.423 ps under the
[lab's operating-point rule](../../../../wave-eda/variation/SURFING.md).
Between −30 and −20 ps the delay falls from 55.132 to 50.113 ps. A 1 ps
input phase perturbation therefore leaves 0.4981 ps at the next stage.

Let `y` and `p` be data and pulse arrival errors around their nominal
times. Write `x = y − p`, and let `d` and `f` be additive data and timing
delay errors in ps. For gain `g = 0.4981` on surfing stages and `g = 1`
on flat stages,

```text
p_next = p + f
x_next = g x + d − f
y_next = p_next + x_next
```

Each section starts with zero error. Ideal registers restart both paths
and the pulse on a fixed clock after successful capture. The table measures
arrival at D before that reset. Q has zero timing spread under this
assumption. Extra clock cycles and register delays can change mean latency.

For each hop, the pulse error is `f = r z` and each path has data error
`d = ρ z + √(1 − ρ²) e`. The two paths use independent standard normal
residuals `e` and share the standard normal `z`. Thus data rms is 1 ps,
pulse-hop rms is `r` ps and their correlation is `ρ` when `r > 0`.
Each normal source independently combines a component shared across the
chain and a fresh component per hop. The shared fraction of variance
`c` sets the correlation between distinct hops of the same source.

## When the pulse dominates

For `n` hops let `u = [g^(n−1), …, g, 1]` and `v = 1 − u`. Then
`y = u·d + v·f`. Use `K = (1−c)I + c 11ᵀ` and set
`A = uᵀKu`, `B = vᵀKv`, `C = uᵀKv`. The variances in ps² are

```text
launch-relative     A + r² B + 2ρr C
pulse-relative      A (1 + r² − 2ρr)
path difference     2 A (1 − ρ²)
```

For independent hops, `A` approaches `1/(1−g²) = 1.330` under surfing.
The pulse still accumulates variance `n r²`. With fully correlated hops,
matched data and pulse errors (`c = ρ = r = 1`) give zero phase error
and 36 ps of launch-relative spread at stage 36.

[Crossovers](crossovers.csv) give the positive root of
`B(r²−1) + 2C(ρr−1) = 0`, where surfing and a flat wave of the same
length have equal launch-relative variance. Higher pulse noise favors
the wave on this metric. At 36 independent hops the threshold is 1.020 ps
for uncorrelated paths and timing, falling to 1 ps for perfectly matched
data and timing fluctuations.

## Reproduce

From `wave-lab` with the sibling checkouts, Python 3.10+ and NumPy, run

```sh
python3 -B reports/dispersion/statistics/model.py
python3 -B -m unittest discover -s reports/dispersion/statistics
```

[Curves](curves.csv) give analytical standard deviations and estimates
from 100,000 draws per case with seed 42017. `section_hops` counts stages
since the last register. [Nonlinear endpoints](nonlinear.csv) substitute
the interpolated TT delay curve for the local slope. For the 1.25 ps
independent case this gives 7.318 ps from launch and 1.849 ps from the pulse.
The noise scales are hypothetical. This local model omits pulse loss,
recovery, clock jitter and setup or hold failures. The estimates describe
timing sensitivity under the stated assumptions and give no yield prediction.
