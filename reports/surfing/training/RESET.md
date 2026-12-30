# Screen reset on a few internal drivers

The output bus can read correctly after an internal reset failure.
Use [sentinel.py](sentinel.py) to identify rail pairs worth exercising
in simulation. Keep the full pulse and receiver audit for qualification.
The [startup search](README.md) has no internal probes and uses only
digital Q comparisons and an externally supplied mask.

## Select pairs before stress testing

1. Run six known words on the routed circuit. For each logic driver
   take the larger of its true and false voltages at each saved sample.
   Between consecutive half-supply pulses, find the minimum of those
   values. Rank drivers by their worst such minimum over all gaps.
   A high value means that the pair barely reset or failed to reset.
2. To watch two pairs, take the worst driver and the driver of the
   highest-capacitance remaining data rail. To watch four, take
   the worst two drivers and the next two by capacitance. Skip both
   rails of any pair already picked. Use the SPEF `*D_NET` total
   per net. Exclude transmitter, clock and assist nets.
3. Reuse the IDs on further bursts of that circuit. Flag a burst
   if any watched pair never returned together below 10% of supply
   in a gap. A different arithmetic graph requires new driver IDs.

Each ID denotes both rails. For example, 331 watches `n331` and
`t331`. The [saved scores](sentinels.json) use the maximum gap
trough in microvolts. The full driver check covers 968 pairs per tile
and 242 per folded dot. It can expose an unmonitored failure. Neither
test alone covers the individual receiving pins, launch timing, pulse
heights or output read aperture.

| Initial burst | Two pairs | Four pairs |
| --- | --- | --- |
| Original tile at 680 ps | 574, 332 | 574, 332, 1173, 447 |
| Guide repair at 640 ps | 379, 331 | 379, 863, 331, 447 |
| Folded dot at 680 ps | 92, 216 | 92, 180, 216, 140 |

The two tile layouts have the same arithmetic connections. The
`transfer_2` and `transfer_4` controls reuse the original reset ranking
and read wire capacitance from the target route. They watch 574, 331
and 574, 332, 331, 379 respectively on the guide repair. The
`original_4` control keeps only the four worst reset pairs from the
original layout. These controls require equal connectivity hashes.
The folded dot uses its own ranking.

## Why include wire capacitance?

The [original tile](reset/tile680_coupled.json) has two long false
sum rails. Inter-net coupling contributes 21.67 of 36.20 fF on
`n332` and 15.14 of 31.64 fF on `n574`. On the
[guide repair](reset/guide640_coupled.json), the highest total
belongs to `n331`, a majority gate's false carry rail. Coupling
contributes 11.63 of its 20.50 fF. On the [folded dot](reset/routed_tt680.json),
`n92`, the false output of a product gate, leads at 37.82 fF.
Its 16.07 fF of coupling is smaller than the grounded capacitance.
These totals describe wire capacitance, without input pin loads.
Neighbor transitions determine the current through each coupling
capacitor. A high total alone cannot predict a failed reset.

## Stress versus prediction

The two-pair selection is a retrospective fit on the three tile
failures below. All run at 1.8 V, with a reset limit of 180 mV.
The four reset-only pairs transferred from the original layout miss
the guide failure. Their largest trough is 173.906 mV.

| Burst | Failed pair | Highest trough (mV) |
| --- | ---: | ---: |
| Original 640 ps training | 574 | 221.765 |
| Original 650 ps neighbor | 574 | 342.811 |
| Guide 640 ps stress | 331 | 221.703 |

Observing those pairs **during stress** catches failures that the
six initial words cannot predict. A training-only alarm at 5% of
supply flags the original 650 ps case at 176.809 mV. It clears
the guide 640 ps case, whose worst training trough is 54.775 mV.
On the guide stress burst, pair 331 rises from 40.041 to 221.703 mV.
Even on the passing original 680 ps route, pair 574 rises from 76.269
to 176.996 mV. Doubling a training measurement cannot bound new data.

The 29-word original tile trial used the frozen pair choices.
The highest driver trough is 37.659 mV at pair 863. Both local sets
reach 37.603 mV on pair 332. They miss the largest trough but
correctly see no failure. The worst logic input is higher still,
40.07 mV at `pin_xg371_ct`. Driver monitoring alone cannot certify
the receiving pins.

The [folded dot](../../../../wave-physical/surfing/folded_rc/) uses
a separate transistor layout with a ten-bit output. The two and four
pair choices were frozen before its 680 ps carry test. On that carry burst, pair 92 has the highest trough at 53.156 mV.
The preselected pairs cover the limiting driver. This is a passing
control and provides no evidence about missed failures on a new graph.

The nominal worst trough on pair 92 is 64.848 mV with distributed wires. The
[flat extraction](../../../../wave-physical/surfing/rc_crosscheck/tt680/folded_flat.json)
gives 136.003 mV on the same pair. The 5% alarm changes its answer
between these electrical models even though both pass the 10% test.
The flat carry case peaks at 88.307 mV. At 640 ps on distributed wires
the alarm trips at 95.402 mV even though carry passes at 69.762 mV.

These are unloaded voltage observations from existing transients.
A physical monitor would add pin and wire capacitance. It would need
to observe a short low interval on both rails between every two pulses.
Its loading and response have not been simulated.

## Check the high pulse on the same pairs

At 660 ps, the guide repair’s stress burst now passes reset. Both
preselected budgets find pair 331 at 132.185 mV, the highest driver
trough. The unmodified six words reached just 38.456 mV on pair 379.

The [disjoint eight-word dot test](../../../../wave-physical/surfing/rc_crosscheck/challenge.py)
reveals a separate weakness. At 680 ps, both wire models
pass reset and return every bit correctly. But on the seventh launch
the false sum rail `n216` peaks below the 1.62 V minimum at 1.8 V.

| Model | Training peak (V) | Carry peak (V) | Eight-word peak (V) |
| --- | ---: | ---: | ---: |
| [Distributed](../../../../wave-physical/surfing/rc_crosscheck/tt680/challenge_distributed.json) | 1.65863 | 1.65401 | 1.60277 |
| [Flat](../../../../wave-physical/surfing/rc_crosscheck/tt680/challenge_flat.json) | 1.65237 | 1.67262 | 1.61066 |

Both pair lists already included driver 216. Applying the existing
90% active-rail test to these pairs detects both failures. The reduced
screen initially checked only reset. The high-level check was added
after the distributed failure and before observing the flat challenge.
The full circuit audit checked both criteria throughout.

## Replay

From `wave-lab`, run `python3 -B reports/surfing/training/sentinel.py`
to verify the rankings, source hashes and failures from the saved
[per-driver troughs](reset/). With the original route and transient
files present, recheck the first ranking and the SPEF totals.

```sh
python3 -B reports/surfing/training/sentinel.py ../wave-physical/build/surfing/compact_rc/tile680_coupled
```

The first entry should be pair 574 at 76,269 µV.
