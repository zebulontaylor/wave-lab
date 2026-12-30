# Timing at a shared carry gate

In the routed four-product dot, gate `_493_` feeds both the logic for bit 8
and the logic for bit 9. A change there can narrow the local interval and
leave the output spread unchanged. For a fixed-slew delay δ, separate
paths through the edited output from paths that bypass it. If both sets
exist, an endpoint with path ranges [a, b] and [c, d] has bounds

```text
early(δ) = min(a + δ, c)
late(δ)  = max(b + δ, d)
span(δ)  = late(δ) − early(δ)
```

When the edited path is earliest and the bypass is latest, one ps of delay
buys one ps of spread until a path changes. Once both limits come from the
bypass, the slope is zero. Delaying the edited path still further can
make it the latest and increase the span. A timed cell can move a and b
by different amounts. The same min and max explain why its advantage
depends on the other inputs.

## Local pulses

The [cell sweep](../../../../wave-physical/csa_explore/cell/README.md)
drives the inserted cell from an ideal source. The original AOI gate
supplies the timing limits. Each cell drives 9.514 fF. The 20 and 32 fF
values are separate capacitors between the inverter stages. Four switched
inverter fingers add drive at 1.6 ns in a 3.2 ns period. The low-transparent
latch opens on that same falling edge. This latch sits at the fork. The
[high-transparent latches](../low_bits/README.md) replace output delay chains
on a different layout.

| Cell | Span across ten alternating changes (ps) | Missing pulses | Pulses below 90% |
| --- | ---: | ---: | ---: |
| Fixed inverter pair | 1570.472 | 0 | 6 |
| Fixed pair with 20 fF | 1495.218 | 9 | 3 |
| Four fingers and 20 fF | 1289.602 | 10 | 2 |
| Four fingers and 32 fF | 1234.732 | 13 | 0 |
| Latch | 1277.911 | 12 | 1 |

The [ten changes](stream.csv) cross half supply once each. The latch reaches
90% at 3.207 ns on the [late rise](late.csv), after the root clock but before
the next data transition. The [24 pulse tests](phases.csv) per cell cover
both polarities, four widths and three start times. A missing pulse lacks
two half-supply crossings. A runt crosses twice but fails to reach 90% of
the requested swing. In the [400 ps example](pulse400.csv), advancing the
leading edge from 1.500 to 1.225 ns lowers the 32 fF peak from 1.776 V
to 0.848 V. Suppressing a glitch and suppressing a required pulse have
different consequences. These isolated tests do not classify pulses in
the full dot product.

## The two outputs

[Injected arrivals](injected.csv) use isolated rising and falling transitions
in their respective routed input ranges. The earliest and latest crossing
for each polarity enter the original fanout with their measured slews.
The estimate holds the upstream arrivals fixed. It omits the extra load on
the driving gate. The latch’s isolated span is 1277.645 ps, slightly different
from the ten-change result.

At the typical corner the fixed pair gives 2921 ps on bit 8 and 3014 ps
on bit 9. Adding 20 fF to the fixed pair, enabling the assist or using the
latch all give 2804 and 2883 ps. On those paths the earliest arrivals now
come through `_491_` and `_492_`. Neither latest path crosses the inserted
cell.

[Static edits](results.csv) instead use standard-cell timing with the
[local wiring estimates](../../../../wave-physical/csa_explore/fork/README.md).
Adding fixed delays at `_493_` and `_492_` gives an internal separation
bound of 2845 ps. The [independent reroute](../compressors/README.md)
gives 2842 ps. The figures use raw D-pin extrema rounded outwards to
whole ps. A span formed after subtracting capture insertion can differ
by 1 ps. The internal bound excludes the common capture constraint.
Bit 0 still sets a hold ceiling of 814 ps on the two-delay layout.

## Reproduce

Run from `wave-lab`. The first command uses the saved tables. The second
reads the [cell and timing inputs](inputs.json) from `wave-physical` after
the two linked experiments have run. It checks the actual voltage crossings
against the simulator summary.

```sh
python3 -B -m unittest discover -s reports/dispersion/fork
python3 -B reports/dispersion/fork/extract.py --out reports/dispersion/fork
```
