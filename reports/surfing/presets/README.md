# Can a traveling pulse select the read time?

**A replica spine picked working presets for three measured corners, then
accepted two unsafe intermediate voltages.** At TT, 1.75 V, all 240 stored bits
were correct but the read had only 7.5 ps of margin before sampling.
The minimum is 20 ps. Keep launches inhibited unless a separate operating
limit or an end-to-end timing check qualifies the selection.

## Measure before selecting the source

The [ngspice probe](probe.py) drives one [tapered timing spine](../../../../wave-physical/surfing/pulses/sizing.py)
with two 10 ns reference pulses. Inverters propagate each edge. At every
tap a local NAND and inverter assert `fast` while the arriving clock and
a delayed inverted copy are both high. The first tap uses a shorter
delay for launch. Each tap drives a 1 fF wire and two 8.5 fF equivalent
loads in place of the tile's distribution tree. The two launch pairs use
0.8 µm NMOS widths, the later pairs 0.95 µm.

The decoder uses only the delay from the root rise to the last tap rise
and the high width there, both at half supply. Round each interval to
10 ps and require the entire ±10 ps interval to fit in its band.
This budget assumes up to 5 ps of rounding and 5 ps of measurement error
per interval. Both probes must select the same unique code. Missing,
extra or runt pulses inhibit the source. Code 0 also inhibits on any
ambiguous or out-of-range reading.

| Code | Delay band (ps) | Width band (ps) | cut2 T / data / read (ps) | tail3 T / data / read (ps) |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 550–660 | 100–180 | 330 / 40 / 950 | 330 / 40 / 970 |
| 2 | 900–1050 | 190–260 | 520 / 70 / 1520 | 480 / 70 / 1540 |
| 3 | 2700–3100 | 650–840 | 1800 / 120 / 4700 | 1800 / 120 / 4800 |

T is the launch spacing. Data is the center of each 30 ps input ramp.
Read is the observation delay for all 40 asynchronous Q outputs. Both
offsets start at that word's root rise. The [two tile designs](../../../../wave-physical/surfing/lean_pvt/)
differ in their arithmetic relays. Each keeps the same devices across
its tests. The [480 ps tile with clocked outputs](../../../../wave-physical/surfing/readout/)
has a different read interface.

The [recorded CAE sensor requests](../autoclock/evidence/cae.json) agreed
with codes 1, 2 and 3 at FF, TT and SS on startup and restart. Those runs
used a routed two-tap sensor and different source periods. Here Python
decodes isolated SPICE measurements, programs the replica burst and
checks separate tile transients. No time-to-digital converter, programmable
source or clock switch was built for these rates.

## Check against the tile

Across [14 conditions](probe.json) the probe produced 336 full tap
pulses. Six conditions selected a preset. Running six launches at each
distinct selected spacing produced another 720 full tap pulses.
Every pulse reached 90% of supply and returned below 10%.
Across nine corresponding tile traces, the isolated and loaded last taps
differed by at most 1.925 ps in rise delay and 0.930 ps in width over
216 comparisons. These are burst-to-burst differences. The slower
reference pulses below are only for initial selection.

| Model, voltage, temperature | Measured delay / width (ps) | Code | cut2 read reserve (ps) | tail3 read reserve (ps) |
| --- | ---: | ---: | ---: | ---: |
| FF 1.95 V −40 °C | 604.604 / 143.695 | 1 | +12.5 | +25.5 |
| TT 1.80 V 25 °C | 958.794 / 225.656 | 2 | +5.5 | +15.5 |
| SS 1.40 V −40 °C | 2890.611 / 725.589 | 3 | +142 | +242 |
| TT 1.80 V 100 °C | 988.503 / 228.916 | 2 | +0.5 | Unchecked |
| TT 1.75 V 25 °C | 1004.749 / 236.109 | 2 | **−19.5** | Unchecked |
| TT 1.85 V 25 °C | 918.197 / 216.421 | 2 | **−39.5** | Unchecked |

Reserve subtracts 20 ps and an assumed placement error of
`5 + ceil(delay_ps/1000)` ps from the smaller measured Q margin.
For input ramps the same calculation uses the data offset and the
transmitter's 10% crossings. Launch spacing and pulse shape stay fixed
in these transients. The calculation bounds the location of a read in
a saved waveform. It does not establish tolerance to clock jitter
changing the waveform.

The [±25 mV row split](../../../../wave-physical/surfing/lean_ocv/)
and separate eight-word sequences for [cut2](../../../../wave-eda/surfing/inset/trim520_witness.json)
and [tail3](../../../../wave-eda/surfing/inset/tail480_witness.json)
also leave positive reserve at TT 1.80 V. The split moves arithmetic
thresholds while the timing replica stays nominal. The separate
[one-dot timing and data shifts](../../../../wave-physical/surfing/lean_tracking/)
require a read in 1497.5–1527.5 ps. A 1520 ps read fits that interval
but leaves only 5 ps beyond the 20 ps guard on the tail3 tile witness,
short of the assumed 7 ps placement error.

## Two false accepts

The decoder bands and presets were fixed before ten additional voltage
probes. Eight inhibited the source. TT at 1.75 V and 1.85 V returned
code 2. At 1.75 V the [connected cut2 trial](../../../../wave-physical/surfing/lean_pvt/traces/tt175.json)
measured a common Q interval of 1512.5–1602.5 ps. Its guarded lower
bound meets the 1.80 V upper bound at **1532.5 ps**. That leaves no
read placement tolerance. Rounded hot TT intervals of 990 ±10 and
230 ±10 ps overlap the lower-voltage intervals of 1000 ±10 and
240 ±10 ps on both dimensions. A sharper decision threshold alone
cannot guarantee both outcomes within this error budget.

At 1.85 V the same [scheduled read](../../../../wave-physical/surfing/lean_pvt/traces/tt185.json)
caught the least significant bit of each sum between 10% and 90%
on launch 2 (counting from zero). The common sampled interval was
1367.5–1507.5 ps. With 20 ps on both sides the latest allowed read
is 1487.5 ps, 45 ps before the earliest allowed read at 1.75 V.
The pulse trains at both voltages met their amplitude checks.

## Add a count before enabling code 2

A [five-stage ring oscillator](ring.py) separates those four TT cases
with nominal device thresholds. A NAND starts the ring, four inverters
close it and a buffer drives a 5 fF observation load. The schematic
has 14 MOS devices and 16 fF on each ring node. The extra load slows
the first counting stage to about 1 GHz at these TT conditions.

The **fitted rule** allows code 2 only for 321–330 observed rising edges
in 32 reference periods. Count from 10 to 330 ns after simulation start.
The model allows 15 ps error per 10 ns reference step, accumulated
independently to each endpoint, plus one count of read uncertainty.
The table shows the range of possible counts after these allowances.
The ring runs in SPICE. Python models the counter and its boundaries.
A physical implementation would need a counter that handles this rate,
stops on overflow and transfers the result safely to the reference clock.

| TT training case | Rises | Possible counts | Decision |
| --- | ---: | ---: | --- |
| 1.80 V, 25 °C | 328 | 326–329 | Allow |
| 1.80 V, 100 °C | 325 | 323–326 | Allow |
| 1.75 V, 25 °C | 311 | 309–312 | Stop |
| 1.85 V, 25 °C | 343 | 342–345 | Stop |

The [new probes](ring.json) used the same rule. All nine first requested
code 2. At 25 °C, 1.76, 1.77, 1.82, 1.83 and 1.84 V stopped throughout
the count range. At 1.79 V and at 1.80 V, 75 °C, all counts allowed
the preset. At 1.78 and 1.81 V, the allowed error could change the
decision. These are monitor results. They do not verify the arithmetic
at those points.

**Local mismatch can defeat this check.** Eight more simulations shifted
only the ring's 12 oscillator transistors by ±25 mV in threshold magnitude.
Decreasing their thresholds at 1.75 V gave 325 rises with a range of
323–326. This matches hot 1.80 V exactly, yet the 1.75 V tile misses
its read guard. Raising them at 1.85 V gave 330 rises with a range of
328–331. The nominal count again allows an unsafe read. A frequency
measurement alone cannot detect a late carry, a missing data pulse or
motion between the arithmetic and its local assist.

## Replay

From `wave-lab`, run the first command to recompute the selection,
cross-check the controller events and verify output pulses and Q levels.
Expect both TT voltage failures. The second command replays the ring
counts. The third runs the boundary tests.

```sh
python3 -B reports/surfing/presets/verify.py
python3 -B reports/surfing/presets/count_check.py
python3 -B -m unittest discover -s reports/surfing/presets
```

With ngspice 45.2 and the [pinned model cache](../../../../wave-physical/surfing/)
under `wave-physical/build/surfing/models`, run
`python3 -B reports/surfing/presets/probe.py` from `wave-lab` to repeat
the isolated measurements. It compares the decks, waveform hashes
and measured results with `probe.json`. Repeat the ring tests with
`python3 -B reports/surfing/presets/ring.py` to compare with `ring.json`.
