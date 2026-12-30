# Bit 4 at latch closure

At SS, the carry-save dot product `csax_latchleanpad` expects bit 4
low on launch 1115. In the [timed gate trace](../low_bits/witness.csv),
the next word raises `store_4/D` 30.199 ps before the latch closes at
a 14.7 ns period. The ideal transparent latch passes the rise. The same
rise arrives 169.801 ps after closure at 14.3 ns and the receiver captures
zero. The [signed hold check](../low_bits/slack.csv) permits a rise up to
801 ps before closure, so both settings pass that static check.

The [SPICE replays](results.csv) at 1.4 V and −40 °C capture zero in
all three cases. At 15.1 ns, launch 233 has a D pulse that begins
122.618 ps before closure and ends 5316.696 ps after closure. The
digital latch holds that pulse through capture. In the transistor model,
none of the three traces raises Q past half supply before capture.

| Period (ns) | Launch | D rise relative to closure (ps) | Gate bit | SPICE bit |
| ---: | ---: | ---: | ---: | ---: |
| 14.3 | 1115 | +169.801 | 0 | 0 |
| 14.7 | 1115 | −30.199 | 1 | 0 |
| 15.1 | 233 | −122.618 | 1 | 0 |

At the 14.7 ns witness, the receiver captures zero with maximum timesteps
of 4 and 1 ps, with either D rise or GATE fall slew varied by ±25%,
and with 2 fF added at the receiving pin. The [sweep](sweep.py) changes
one condition at a time. The `early_fall` cases move the preceding D
fall to 1 ns before opening while keeping the rise offset fixed.

## Read the measurements

The sweep moves the D rise across closure while keeping the other 14.7 ns
pin times fixed. Negative offsets put the rise before closure. The
[waveforms](waveforms.csv) show the witness and the nearest nominal offsets
that capture opposite bits. Voltage samples are interpolated every 20 ps.

The nominal 25 ps sweep brackets the change in capture between −675 and
−650 ps at both timesteps. At −675 ps Q rises through half supply
2166.239 ps after closure, while the gate is still low. The receiver
captures one. At −650 ps Q stays low through capture. Shortening the D
rise slew to 116.795 ps or lengthening the GATE fall slew to 265.485 ps
changes the −650 ps result to one. The capture boundary depends on the
input ramps.

At −30.199 ps the receiver clock rises 7470.754 ps after closure.
The flop output falls through half supply at 8378.189 ps. The latch
reopens and Q rises through half supply at 8725.466 ps. The flop has
already captured zero. Reducing the maximum timestep from 4 ps to 1 ps
moves that Q crossing by 0.008 ps.

The results use the full transient. `first_q50_ps` gives the first
latch Q crossing of half supply between 2 ns before closure and the
receiver clock edge. A blank means there was no crossing in that interval.
This excludes later changes caused by reopening. `receiver_d_v` is the
voltage at the clock edge. `receiver_q_v` is the flop output 5 ns later.
The script calls voltages within 10% of either rail zero or one and labels
intermediate values `mid`.

## Pin timing and load

The [fixture](fixture.py) takes 50% crossing times from the saved VCS
logs. It drives linear ramps at the cell pins. The latch and receiver
share a clock leaf. The receiver clock leads the latch gate by 12 fs on
rising edges and 8 fs on falling edges. Both clocks start high with D
high. The previous closing edge establishes the held one before the
target opening. This matters at 15.1 ns because D first falls during
the preceding low phase.

The logs give event times. To estimate 20–80% slews, the fixture takes
the driver delay from the SS SDF and solves for the input slew in the
[Liberty delay table](../../../../wave-physical/pvt/replica/nldm.py).
It uses the SPEF capacitance plus the edge-specific input capacitances
of the sinks as a lumped load. The driver’s transition table then gives
the output slew. The final data buffer gives 155.727 ps rising and
97.096 ps falling. The clock leaf gives 533.939 ps rising and 212.388 ps
falling. The [input record](inputs.json) includes the local edge times,
loads and model hashes.

The `dlxtp_1` output connects to the `dfxtp_1` input through 35.9299 Ω
with 0.360472 fF to ground at each end. The transistor model supplies
the flop input load. Its output drives 1.98625 fF from the `sum[4]` wire.
The [cell translation](../../../../wave-physical/surfing/single_rail/spice.py)
uses standard 360 nm NFETs for the special pass devices and 0.29 µm
diffusion extensions. These approximations, the assumed input ramp
shape and the absence of internal cell extraction limit the result to
this model. The sweep cannot establish a silicon hold limit.

## Reproduce

Run from `wave-lab` with Python 3.10+, NumPy, ngspice 45.2, the sibling
checkouts and the local trial, VCS logs and SKY130 model caches under
`wave-physical/build`. Set `SKY130HD` to the directory containing the
pinned SS Liberty file.

```sh
python3 -B reports/dispersion/latch_race/sweep.py
python3 -B -m unittest discover -s reports/dispersion/latch_race
```

The script runs 90 transients and prints the path to a fresh
`build/dispersion-latch-race-*` directory. It keeps each deck, log and
transient there. Pass that directory to
`--reuse` to rescore the traces. The tests compare the saved pin times
with the gate traces and verify the generated ramps and recorded results
offline.
