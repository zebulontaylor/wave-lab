# Arrival timing in the signed INT8 multiplier

Each processing element (PE) in the [24-bit array](../../int8/fast24/README.md)
multiplies two signed bytes. The two versions use the same 475 logic
cells per multiplier. The registered version stores 23 intermediate
bits. The single-rail version uses 23 internal relays, 16 output relays
and 24 added delay cells. Both capture the product in flip-flops two
clock edges after the operands meet.

These comparisons use the [archived routed layouts](../../int8/fast24/evidence.tar.xz)
at TT and a 3400 ps lane period. Time zero is the external clock edge
that launches this PE's operands. For PE (1,1), that edge is two clocks
after the array accepts the operands. Aligning the four PEs by local
launch removes this intentional skew.

## How the arrival range changes

The [level table](levels.csv) combines the four PEs in rows marked
`all`. Values below are digital timing envelopes in ps from launch.
Each range covers every pin at that checkpoint.

| Checkpoint | Registered | Single rail |
| --- | ---: | ---: |
| Operand Q | 1475.7–1916.1 | 1392.0–1782.4 |
| Midpoint D | 1663.7–4338.8 | 2085.1–4154.2 |
| Midpoint Q or X | 4766.2–4961.8 | 5041.7–5167.3 |
| Output relay D | | 5076.1–6527.1 |
| Output relay X | | 7167.1–7249.6 |
| Product register D | 4766.2–6378.9 | 7167.2–7251.1 |
| Product register Q | 8168.7–8369.3 | 8111.0–8268.9 |

The 92 midpoint flip-flops narrow a 2675.1 ps range at D to 195.7 ps at
Q. Their clock arrivals alone span 90.4 ps. The internal relays narrow
a 2069.2 ps range at D to 125.6 ps at X. The remaining logic widens it
to 1451.0 ps. Seven low product bits take the short route from the
midpoint. The high bits include paths through 15 logic gates. The second
relay bank narrows the range again before the product registers sample.

The single-rail version has 83.9 ps of spread at product D and 157.9 ps
at product Q. Local clock insertion and clock-to-Q delay determine the
latter. The [pin table](pins.csv) gives the clock time at each Q and
the driven net's load. Rows at D use the load seen by the upstream
driver. Values at E use the load on the local pulse buffer.

## Why the four copies differ

The 64 output E edges span 13.2 ps across the array. The [relay model](relays.csv)
uses the routed X load to set each E-to-X delay. Loads of 1.997–18.014 fF
give digital delays of 60.7–130.3 ps. PE (0,1) contains the heaviest
output, `pe1_l1_19`, with the latest X edge at 7249.6 ps. Its X
range across 16 bits is 79.9 ps. The same bank in PE (1,1) spans only
15.7 ps. A single PE therefore misses most of the array's output spread.

The [scheduler](../../../../wave-physical/int8/pulses.py) separately
checks the time to reach 90% of supply. It includes the measured load,
control slew and a settling allowance for the receiver wire. The
latest product D settles by 7540 ps. The first local capture clock
arrives at 7777 ps. With each pin's setup and hold requirements and
the saved guards, the minimum slacks are 169 ps for setup and 152 ps
for hold. Both occur at `pe1_l1_19`. The model extrapolates outside
the 5–15 fF probe range for 90 of the 156 relays.

## Load interpolation

The [isolated sweep](loads.csv) connects each of the 156 reported loads
to a single relay. It repeats the [original control](../../../../wave-physical/surfing/single_rail/pulse_cell/probe.py)
at 5, 10 and 15 fF and checks the measured slots against the reference.
Each error is the measured delay minus the interpolated or extrapolated
estimate. The largest absolute error is 0.264 ps for the rising edge
and 1.561 ps for the ready time.

At 18.014 fF, the isolated relay takes 130.355 ps to reach half supply.
Its estimated delay is 130.297 ps. In the routed PE1 cut, the same relay
takes 141.739–142.041 ps. Load interpolation alone cannot explain that
difference. The isolated probe uses a lumped capacitor and its own
820 ps pulse schedule. The array uses distributed wires, a different
diode capacitance and locally buffered control signals.

## What the transistor trace shows

At 3400 ps, four independent multiplier cuts passed the same eight
signed pairs. Each cut uses its own extracted wiring, including its
local pulse trees. The [array summary](array_summary.csv) aligns the
four local launches. The [pulse table](array_pulses.csv) records every
active high, including repeated operands. The minimum fixed-read
margin was 339.568 ps at PE (0,1).

| PE | Internal X at 50% (ps) | Output X at 50% (ps) | Output X at 90% (ps) | Output X in SDF (ps) |
| --- | ---: | ---: | ---: | ---: |
| (0,0) | 90.630 | 10.230 | 24.207 | 9.694 |
| (0,1) | 104.856 | 79.685 | 188.440 | 79.939 |
| (1,0) | 99.144 | 20.507 | 55.513 | 19.813 |
| (1,1) | 94.045 | 17.101 | 32.436 | 15.659 |
| All four | 104.856 | 82.973 | 195.906 | 82.456 |

The table gives the spread from earliest to latest crossing across
the eight launches. The 300 internal highs cover 88 of 92 relays.
The 212 output highs cover all 64. Every X reached 90% at least
43.342 ps before its own modeled ready time. At the product D wire,
the half-supply crossings span 84.416 ps. The observed output pulse
widths at half supply range from 1075.926 to 1109.714 ps.

The heaviest output `pe1_l1_19` pulses on launches 3, 4 and 6.
Its E-to-X delay at half supply is 142.041, 142.040 and 141.739 ps,
compared with 130.297 ps in the digital model. The latest X reaches
half supply at 7224.773 ps and 90% at 7372.158 ps. The same bit
in PE (1,1) takes 75.032 ps from E to X on launch 3. That difference
tracks the much smaller 2.746 fF load there. Both launches 3 and 4
produce all 16 high bits in each cut. Launch 3 alone gives an
81.077 ps spread at half supply across the 64 output relays.

The [saved PE (1,1) trace](pulses.csv) covers eight signed pairs at each
of 3400, 3200 and 3000 ps. The [transient summary](transient.csv)
groups active highs by launch and bank. At 3400 ps, 22 of the 23
internal relays pulse at least once. All 16 output relays pulse.
A zero that stays low contributes no rising edge.

| PE (1,1), 3400 ps | Active highs | SDF X range (ps) | Trace X at 50% (ps) | Trace X at 90% (ps) |
| --- | ---: | ---: | ---: | ---: |
| Internal | 75 | 5045.842–5167.302 | 5022.112–5116.157 | 5064.036–5202.433 |
| Output | 53 | 7167.146–7182.805 | 7141.800–7158.901 | 7176.252–7208.688 |

The SDF columns select the same relay pins that pulsed in the trace.
The output X span is 17.1 ps in the trace and 15.7 ps in the SDF.
Across the 53 output pulses, E reaches the relay 34.6–36.8 ps earlier
in the trace. The local E-to-X delay runs 9.2–13.2 ps longer. Together
these shifts put X at half supply 22.2–26.6 ps earlier. All 128 rising
X pulses reach 90% by their own scheduled ready times with at least
45.2 ps to spare.

The [transient deck](../../../../wave-physical/int8/transient.py) uses
ideal operand ramps at a median launch delay of 1588 ps. To align its
times with the array, subtract the launch time in the deck and add
1588 ps. The deck uses a 40 ps control ramp and extracted, coupled
wires. The SDF uses the array's control tree and static pin delays.
Local E-to-X delay compares the relay response without the launch
offset. The receiver in the deck is a pin load with a fixed read
time. Only the digital layout includes the actual capture clock and
flip-flop Q.

## Common and independent phase errors

The [uncertainty table](uncertainty.csv) asks how far the pulse roots
can shift while keeping every archived guard check satisfied. The
external clock stays fixed. Each offset repeats every cycle and shifts
both edges of a pulse together. The widths, cell delays and routed
loads stay fixed.

A common offset on all pulses can move by ±152 ps. Shifting both
banks together preserves their separation. The same limit applies
when each PE gets its own common offset. Allowing separate offsets
for the two banks cuts the radius to ±76 ps. At `pe1_l1_18`, delaying
the output E by 76 ps while advancing the internal FAST reset by
76 ps consumes the full 152 ps hold margin. Allowing independent
E and FAST roots also permits ±76 ps. The limiting check then includes
the lead of FAST over E at `pe0_l0_311`.

These are deterministic sensitivity bounds on the saved constraints.
They retain the scheduler's 30 ps data guard and 20 ps clock uncertainty.
No measured distribution of phase errors or cycle-to-cycle jitter is
available.

## Reproduce

From `wave-lab` with Python 3.10+, run the archive analysis and offline
checks.

```sh
python3 -B reports/dispersion/int8/analyze.py
python3 -B -m unittest discover -s reports/dispersion/int8
```

The [analysis](analyze.py) checks the archive and source hashes. It
traces each cell's input wires against the proved multiplier graph and
propagates rising and falling delays through the SDF. It selects the
appropriate polarity for each conditional XOR or XNOR arc. Each arc
uses the smallest and largest of its three delay entries. This gives
a structural envelope across possible paths. A particular word may
exercise only a subset.

Logic depth counts gates along the longest path since the current
register or relay bank. Added delay cells appear separately. The
10th, 50th and 90th percentiles use the midpoints of individual pin
ranges. Relay X uses the rising event on E for an active high.
The falling reset event is separate. The model checks both against
the archived pulse schedule.

To recover the active highs from the original raw samples, keep the
three saved `trace.raw` files in the sibling `wave-physical/build/int8_fast24`
directories and run the [trace reader](transient.py).

```sh
python3 -B reports/dispersion/int8/transient.py
```

The reader checks each sample payload hash against the archived
transient result and interpolates threshold crossings between samples.
The offline tests use the saved CSVs and the archive alone.

## Rebuild the four multiplier cuts

The [array driver](array_pe.py) prepares the same eight pairs, scalar
launch, pulse offsets and fixed read for the other three PEs. It uses
the pinned route in `wave-physical/build/int8_fast24`, the translated
PE3 transistor models and the matching TT Liberty file. Set
`SKY130HD` if the library is outside the default OpenROAD checkout.
From `wave-lab`, prepare a fresh build and substitute its printed path
for `BUILD` in the next commands.

```sh
python3 -B reports/dispersion/int8/array_pe.py prepare
python3 -B reports/dispersion/int8/array_pe.py check BUILD
python3 -B reports/dispersion/int8/array_pe.py analyze BUILD
```

Preparation checks every SPEF connection and reproduces the archived
PE3 deck byte for byte. The first analysis reads the existing PE3 trace.
The other cuts retain the branches to the next PE's operand registers.
Their 16, 8 and 8 forwarding loads use the same 1.681 fF receiver D
capacitance as the product registers. PE1 has four antenna diodes on
output wires. PE2 has nine on pulse roots. The
[HD transistor reference](../../../../wave-physical/surfing/reference/README.md)
assigns each diode 0.68 fF. The static load check uses the Liberty
value of 0.893 fF. Both retain the diode's routed tap.

When the shared physical queue is free, run the new cuts sequentially
with ngspice and KLU.

```sh
python3 -B reports/dispersion/int8/array_pe.py run BUILD
```

The driver runs PE1 first, then PE2 and PE0. Use `--pe 1` for just the
critical PE. A later run continues with the remaining cuts. A failed
run retains its log and any trace in its own directory. Prepare a new
build to retry that cut.

If ngspice finished and the analysis stopped, rerun the same command.
The driver checks the completion log and scores the existing trace.
For older decks it recovers the multiplier cell area from the hashed
route table in memory. The original metadata and trace stay intact.

The driver writes `array_pulses.csv` and `array_summary.csv` in the
build. The summary includes an `all` row only after every PE has a
verified trace. Each launch's spread uses only its active highs.
For `pe1_l1_19`, inspect launches 3, 4 and 6 in the pulse table.
`e_to_x50_ps` measures the local half-supply delay. `sdf_e_to_x_ps`
gives its digital counterpart. `width50_ps` measures time above half
supply. `receiver50_ps` records the remote D crossing on product wires.

With all four traces available, the following command reads the raw
samples again and publishes the reduced tables and [evidence manifest](array_evidence.json).

```sh
python3 -B reports/dispersion/int8/array_pe.py record BUILD
```

The manifest records each deck, sample payload, log and result hash.
The offline checks reconstruct the expected signed products and active
pulses, compare the digital timings and reproduce each summary row.
Reading the original traces is required to repeat the interpolation.


Run the load sweep separately from `wave-lab` when the physical queue
is free. The driver prints the fresh probe directory and writes
`loads.csv` there. Use `--replay` with that directory to check the raw
samples without running ngspice again.

```sh
python3 -B reports/dispersion/int8/loads.py
```
