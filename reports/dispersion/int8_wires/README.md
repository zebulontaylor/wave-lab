# Wire loading in the signed INT8 multiplier

The [four-PE timing comparison](../int8/README.md) found an 82.973 ps
spread at half supply and a 195.906 ps spread at 90% across the 212
active product pulses. The latest pulse came from bit 1 of PE (0,1),
called PE1 in the routed design. This experiment changes the electrical
loading on six wires in that PE to find out how much of the spread
comes from the wires.

## Follow the product wires

The [wire table](wires.csv) follows bits 0–5 from each output relay
to its product register in PE1 and PE3. Each wire drives one DFF D
pin. Four of the six PE1 nets also carry an antenna diode. The
[archived DEF and SPEF](../../int8/fast24/evidence.tar.xz) give the
route lengths, distributed resistances and capacitances.

| Bits 0–5 | PE1 | PE3 |
| --- | ---: | ---: |
| Total routed length per bit (µm) | 76.460–99.600 | 3.245–9.305 |
| Wire capacitance (fF) | 12.029–15.440 | 0.512–1.098 |
| Wire resistance (Ω) | 111.287–166.723 | 13.584–29.951 |
| Receiver input capacitance (fF) | 1.681 | 1.681 |

The PE1 bit 1 relay, `pe1_l1_19`, drives `u1002/D` through 93.745 µm
of wire on net `_2262_`. The wire contributes 10.889 fF of ground
capacitance and 4.551 fF of coupling. Together these account for
85.7% of the 18.014 fF static load. The DFF contributes 1.681 fF
and the antenna tap contributes 0.893 fF. The PE3 counterpart
drives `u1543/D` through 9.025 µm of wire. Its total load is
2.746 fF. Both registers use the same cell.

Length sums the routed horizontal and vertical DEF segments. The
SPEF includes via resistance. The [multiplier cut](../int8/array_pe.py)
grounds coupling to nodes outside the PE. This matters for bit 1.
Its entire 4.551 fF of SPEF coupling appears as grounded load in
the transient deck. The four diode taps use the
[HD reference](../../../../wave-physical/surfing/reference/README.md)
value of 0.68 fF each in SPICE.

## Change one wire property at a time

The [deck generator](wires.py) starts with the original PE1 transient.
It copies the translated models and keeps all 549 cells, the same
distributed topology, diode taps, receiver loads, operand ramps,
pulse offsets and read time.

- `c` reduces the total wire capacitance of each of the six nets to
  the measured capacitance of the same product bit in PE3. The 23
  wire resistors retain their original values.
- `rc` starts with the same capacitance changes and scales each wire's
  resistors to match the corresponding PE3 total. Each segment keeps
  its original share of that total.

The intervention changes electrical values on the PE1 wiring. The
receiver locations, net geometry and logic remain those of PE1.
Calculating the wire targets from PE3 keeps the changes tied to a
real route. This experiment does not establish whether the shorter
wires can be placed in PE1.

The six nets share three live coupling capacitors. Each appears once
in the deck. For each bit, divide the PE3 wire capacitance by the PE1
wire capacitance. Scale each shared capacitor by the geometric mean
of the two ratios. Count its full new value at each incident net when
computing that net's remaining grounded capacitance. Three additional
couplings from bit 0 to the data and enable nets retain their original
values. Scale each net's grounded capacitors proportionally to reach
the target. The 32 changed capacitors comprise 29 grounded elements
and three mutual elements.

## What changed at the receiver

The [summary](summary.csv) combines the 53 active PE1 outputs from
each run with the 159 unchanged output pulses in PE0, PE2 and PE3.
The spreads below cover all eight operand pairs. Times are in ps
relative to each PE's local launch.

| PE1 wiring | PE1 X50 spread | PE1 X90 spread | All X50 spread | All X90 spread | All receiver D50 spread |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | 79.685 | 188.440 | 82.973 | 195.906 | 84.416 |
| Capacitance only | 19.448 | 26.554 | 28.420 | 67.791 | 28.674 |
| Capacitance and resistance | 19.518 | 26.444 | 28.420 | 67.791 | 28.674 |

Reducing the six wire capacitances removed 54.553 ps of the array's
half-supply spread and 128.115 ps of its 90% spread. PE2 now supplies
the latest output at both thresholds. Reducing resistance as well
changed individual PE1 X50 arrivals by at most 0.076 ps and X90
arrivals by at most 0.119 ps. The pooled spread stayed the same.
Wire capacitance dominates this comparison at the tested clock.

On launch 3, all 16 output relays pulse. The bit 1 delay from the
local enable to the relay output fell from 142.041 to 81.802 ps at
half supply. Time to 90% fell from 289.426 to 127.536 ps. Reducing
resistance as well brought the half-supply wire delay from X to D
down from 0.422 to 0.081 ps. The largest enable shift across the
312 PE1 slots was 0.002 ps. The largest FAST falling-edge shift was
0.183 ps. Those shifts include differences in sampled crossings.

Both variants returned all eight signed products at the original
fixed read. The minimum guarded read margin stayed at 339.568 ps.
The [slot table](slots.csv) records each relay's input stability
around E, rising X crossings and high width. It also gives the
receiver crossings and sampled stable interval around the read for
each product bit. Zero slots carry the stability checks without a
rising output. The sampled interval can exceed the guarded read
window because a zero can stay low across launches.

The [evidence manifest](evidence.json) binds the reduced data to the
three decks, their raw samples, the saved control schedule and the
other PEs' traces. Each wire total includes its full incident
coupling load. The reported differences are within this extracted
cut at TT. The fixed read uses ideal boundary ramps and a product D
pin load.

## Repeat the experiment

From `wave-lab`, use the matching `wave-physical/build/int8_fast24`
route and the [four-PE build](../int8/README.md#rebuild-the-four-multiplier-cuts).
The original traces for this comparison are in
`build/dispersion-int8-rb7vgkr3`. The generator checks the base decks
against their manifests. It prints the path to a fresh build.

```sh
python3 -B reports/dispersion/int8_wires/wires.py prepare
```

Run ngspice with KLU in the `c` directory, then in `rc`, when the
shared physical queue is free. Use the same command in each directory.

```sh
ngspice -b -n run.sp >run.log 2>&1
```

From `wave-lab`, replace `BUILD` with the path printed by the generator.

```sh
python3 -B reports/dispersion/int8_wires/measure.py BUILD --record
python3 -B -m unittest discover -s reports/dispersion/int8_wires
```

The reader checks the deck, stimulus, pulse and model hashes, then
audits every raw waveform against the original 30 ps data guard
and 20 ps read guard. It combines the new PE1 results with the saved
PE0, PE2 and PE3 pulses in the same local launch frame. The offline
checks use the [frozen route](../../int8/fast24/evidence.tar.xz) and
the reduced tables.
