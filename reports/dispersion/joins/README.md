# Launch skew at a reconvergent XOR

Moving one FAST connection between two buffers changes how much launch
skew reaches bit 8. In an aligned model of the [dot4 graph](../../../../wave-array/surfing/graph.py),
the move preserves the **mean assist count from each input bit** but lets
a common late shift reach the output unchanged. With fitted gate delays,
the same move increases input skew at the final XOR by 13.22 ps on one
selected word.

## A fork through a full adder

Three signals, `g366`, `g367` and `g364`, feed a sum and a carry. Their
paths meet again at `g474`. The diagram shows the two branches and the
other inputs where they join the rest of the reduction.

```text
sum   g386,g388 → g404 → g417 → g430 → g442 ─┐
                                  g443,g440 ─┴→ g453 → g466 ─┐
                                                              XOR g474
carry      g387 → g406 → g420 → g433 → g445 ─┐               │
                                             └→ g456 → g464 ─┘
                                                g455 ───┘
```

Placement A assists gates 426, 428, 429, 430, 431, 455 and 456.
B moves the assist from `g430` to `g433`. Both are level-11 buffers
driving one load. Each path into the full adder continues once through
each branch in the diagram. The move therefore removes as many assists
as it adds for each source. Counting all directed paths to `g474` gives
the following distribution before considering which rails fire.

| Placement | No assist | One assist | Two assists |
| --- | ---: | ---: | ---: |
| A | 0 | 2,006 | 0 |
| B | 182 | 1,642 | 182 |

## Which branches set the rise time

Fix one word and assume valid pulses. A buffer waits for its input. The
[dual-rail XOR and AND](../../../../wave-physical/surfing/cells/dual.spice)
wait for **both** operands, even for a zero AND result. A majority waits
for two agreeing votes. With three agreeing votes any pair suffices.
For the family of enabling pin sets `E` and pin arrival times `t`, the
first trigger is

```text
q(t) = min over S in E of max over i in S of t[i]
```

Suppose a gate's output rise depends only on this trigger for a fixed
word and timing pulse. Let `a` bound the absolute secant slope of its
arrival map. If each pin moves by at most `b[i]`, the output moves by at
most `a × max b[i]` over the union of enabling sets. Both min and max
preserve a uniform error bound, even when the winning pin changes.
Induction gives a bound from the largest product of slopes on any
eligible path for a unit launch error. Fanout copies the same event.
Reconvergence does not add the errors of parallel paths. An ideal
register after successful capture gives zero sensitivity to the old
launch, with new clock and clock-to-Q errors starting there.

For an exact example, align nominal arrivals at every level. Use affine
arrival slopes `α` on assisted gates, `0 < α < 1`, and 1 elsewhere.
For a common shift of `+s` or `−s`, write each gate's shift as
`+s α^h_late` or `−s α^h_early`. Start both counts at zero. Let `m`
be 1 at an assisted gate and 0 elsewhere. Substitution into the trigger
equation gives

```text
h_late  = m + max over S in E of min over i in S of h_late[i]
h_early = m + min over S in E of max over i in S of h_early[i]
```

Larger exponents make a late shift smaller and an early shift less
negative. This reverses the choices of min and max. Monotonicity also
makes the two common shifts the exact single-node extremes when every
input can move independently in `[−s,s]`.

For packed word `0x4e4c2e36`, the result is 288. The pins of majority
`g453`, in order `g442,g443,g440`, carry `101`. In B, the first and
third pulses must both arrive before the vote fires. The unassisted first pin
sets the late arrival. On `0x00000000`, the vote is `000`. The two
assisted paths can then fire first.

| Common shift on `0x4e4c2e36` | XOR `g464` | Buffer `g466` | XOR `g474` |
| --- | ---: | ---: | ---: |
| A, late | αs | αs | αs |
| A, early | −αs | −αs | −αs |
| B, late | αs | s | s |
| B, early | −α²s | −αs | −α²s |

## Tight skew bounds with shared inputs

For `0x4e4c2e36`, allow arbitrary shifts of the 32 inputs in `[−s,s]`.
The signed skew is the shift at `g466` minus that at `g464`.
Both bounds below are attainable.

| Placement | Minimum skew | Maximum skew |
| --- | ---: | ---: |
| A | 0 | 2αs |
| B | −α(1−α)s | (1+α²)s |

Let `M` be the maximum input shift. In both placements, `g440` moves
by exactly `αM`. Each path there has one assist, so the common factor
`α` pulls through min and max. Starting with zero shifts, delaying **any
one** input by one unit delays the unscaled result by one unit. The [test](test_joins.py)
checks all 32 choices. Min and max commute with positive rescaling and
translation, so setting one input to `M` and the rest to the minimum
already attains `M`. Raising any others cannot exceed it.

Since `g453` needs `g440`, the shift at `g466` is at least `αM`.
At `g464` it is at most `αM` in A or `max(αM, α²M)` in B. Subtraction
gives the lower bounds, attained with every input early. Subtracting
the earliest `g464` shift from the latest `g466` shift gives the upper
bounds. Both occur with bit 2 late and all other bits early. Before
scaling, that choice makes `g442` late but `g455` and `g456` early.
Treating the two pin intervals as independent would incorrectly allow
a skew of `−2αs` in A.

## Check the move with fitted delays

The [TT replay](../tree_replay/README.md) uses delays that also depend
on operand values, load and input skew. To keep the rest of the circuit assisted,
add FAST through level 10 and on every gate outside the bit-8 cone.
Each placement now assists 441 of 452 gates. Keep the same repair
timing taps and 1,000 ps period in both. The table gives nominal timing
at `g474`. The last column is the change in its output rise when all
transmitters move from 35 ps early to 35 ps late.

| Word | Placement | Signed skew (ps) | Input overlap (ps) | Output rise (ps) | Rise change (ps) |
| --- | --- | ---: | ---: | ---: | ---: |
| `0xdbfaffbd` | A | 18.16 | 114.89 | 1385.19 | 1.15 |
| `0xdbfaffbd` | B | 31.38 | 102.34 | 1391.39 | 1.30 |
| `0xf7ff02e7` | A | 26.49 | 108.47 | 1386.50 | 1.63 |
| `0xf7ff02e7` | B | 37.15 | 98.42 | 1390.88 | 3.52 |

These two probes were selected for large changes in skew and launch
sensitivity. They give no estimate of failure frequency. All guards
pass on the [eight-word sequence](fitted.csv) at all three offsets.
Launches 3 and 7, counting from zero, exceed the fitted 40 ps lead
range at `g474`. The model clips the delay correction on those launches.

The rise-time argument assumes enough pulse overlap. At the final XOR,
the earlier fall minus the later rise must clear the model's 54 ps
minimum. An assist downstream cannot restore a missing pulse.
[Connected circuit failures](../../../../wave-physical/surfing/tile/README.md#fast-corner-counterexample)
show how insufficient overlap can leave the receiver holding the old bit.

## Reproduce the checks

From `wave-lab`, use Python 3.10+ with the sibling checkouts. The fitted
check and tests also require NumPy.

```sh
python3 -B reports/dispersion/joins/joins.py
python3 -B reports/dispersion/joins/fitted.py
python3 -B -m unittest discover -s reports/dispersion/joins
```

The first two commands compare 86 [aligned cases](cases.csv) at
`α = 0.5`, `s = 1` and 48 fitted predictions against the saved tables.
Pass `--write` to either script to regenerate its table. In the fitted
table, rises are relative to the nominal launch edge. Flight time starts
at the transmitter rise. Gate delay starts at the later XOR input rise.
