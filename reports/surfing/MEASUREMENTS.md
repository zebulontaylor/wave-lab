# Measurements and timing assumptions

Return to the [tile comparison](README.md) for the main results and
the shared-transmitter variant.

Each launch supplies two rows and two columns of four unsigned 4-bit
operands. One 40-bit result contains four 10-bit dot products. At one
word per period `T` in ps, steady throughput is `1,000,000 / T` million
tiles/s. Multiply by four for dot products/s.

The SKY130 corners are TT at 1.80 V, 25 °C, FF at 1.95 V, −40 °C
and SS at 1.40 V, −40 °C.

## Where the timing pulse acts

Each bit travels on [two rails](../../../wave-physical/surfing/cells/dual.spice).
A pulse on one means zero and a pulse on the other means one. Both return
low between words. A local `fast` pulse turns off the keeper and gives
both rails a head start. Early data sees less assistance than later
data. To see whether this reduces timing spread, compare early and late
launches with assistance enabled and disabled.

The [timing chain](../../../wave-physical/surfing/pulses/chain.py) propagates
one clock edge through loaded inverter pairs. Each tap combines a local
edge with a later inverted edge to set its pulse width.

### Test correction on an addition

The [two-bit adder](../../../wave-physical/surfing/arithmetic/add2.py)
has three logic levels. Its last sum or carry pulse begins 207.65–213.33 ps
after the first input pulse at TT. Seven extra levels of relays between
the half and full adders and resized timing inverters put two words in
flight. At 550 ps spacing the [ten-level trace](../../../wave-physical/surfing/arithmetic/traces/tt_links.json)
contains all 16 input pairs with 661.5–665.8 ps latency.

For the [phase test](../../../wave-physical/surfing/arithmetic/results.json),
send `3 + 1` four times. Launch the inner two words early and late by
equal amounts. Subtract one period from their output crossings and take
the largest absolute residual across sum and carry bits. The controls
use the same data pulses with the assistance pins held low. Times are
in ps. Both designs use the same input spread at each corner.

| Corner | Input spread | 3 levels, assisted | 10 levels, disabled | 10 levels, assisted | 10-level period |
| --- | ---: | ---: | ---: | ---: | ---: |
| TT | 60 | 31.24 | 59.99 | 4.82 | 550 |
| FF | 40 | 20.68 | 40.03 | 3.91 | 360 |
| SS | 180 | 96.15 | 179.73 | 2.34 | 1,600 |

The [adder runs](../../../wave-physical/surfing/arithmetic/README.md)
use ideal data pulses and one external clock. The SS residual uses
interpolated crossings with an 8 ps maximum timestep. These pairs test
one carry pattern. The disabled pulses still decode in order, but the
three outputs lack a common 90%-of-supply sampling window over the run.
At TT the ten-level circuit also passed 16 words at 300 ps spacing.
At 220 ps only one pulse made it through the first timing tap.

The [ten-level circuit with transmitters and output latches](../../../wave-physical/surfing/arithmetic/README.md#check-the-stored-results)
uses 1,274 transistors. All 16 pairs passed at each corner's ten-level
period. The latch outputs stayed within 10% of the correct supply rail
for 20 ps on either side of the two-period read.

A [separate TT run](../../../wave-physical/surfing/sync/add2_tt.json)
puts four launch flops and three capture flops around the **three-level**
adder. All 18 sums passed at 700 ps spacing with capture two clocks
later. The smallest output setup and hold margins were 250.5 and 141.5 ps
after the [timing allowances](../../../wave-physical/surfing/sync/README.md).
The transistor model substitutes regular NFETs for four special pass
devices per flop.

### Include routing on the five-stage adder

The [extracted macro](../../../wave-physical/surfing/macro/results.json)
includes two relay levels, transmitters, receivers, the timing chain
and 69 routed nets. Its 85.56 × 32.98 µm footprint is 2,821.77 µm².
The extracted network has 4,988 resistors and 6,154 capacitors.
All 16 stored sums passed at 680 ps TT and 430 ps FF, checked at
two periods with a ±20 ps guard. The previous outputs and the next
half-adder sum and carry overlap for at least 25.58 ps and 32.21 ps
respectively. The first output rises before the next input finishes
arriving, so only one word counts as in flight under the
[trace definition](check/README.md). See [the layout checks](check/macro.py).

The [threshold comparison](../../../wave-physical/surfing/macro/README.md#check-whether-the-timing-pulses-reduce-skew)
changes only the transmitter thresholds by ±50 mV on four repeated
`3 + 1` launches. All four runs store the correct sum. Comparing data
rises relative to each local timing tap, the maximum shift falls from
16.13 to 6.36 ps with assistance and grows from 15.98 to 18.09 ps
without it. Grounding the assist devices changes their gate loading.

### Put two words in flight after extraction

The [eight-stage layout](../../../wave-physical/surfing/macro/eight.json)
adds three rows of relays and three timing taps. Its 73 cells occupy
3,335.70 µm² in a 4,218.11 µm² outline. Magic and KLayout reported
zero DRC markers. The simulation retained 7,002 resistors and 9,041
capacitors, including coupling between signals.

At TT with 915 ps spacing, the last input of each new word rose at
least 23.96 ps before the first output of the previous word. Both the
upper XOR and majority pulses of the previous word stayed high through
all four incoming rises on every adjacent pair. The common stored
result window across all 16 sums was 1,586.25–2,277.4 ps after the
launch edge. All bits passed the ±20 ps guard at 1,830 ps. The
[half-supply crossings](../../../wave-physical/surfing/macro/traces/eight_tt.json)
use interpolation with a 7 ps maximum timestep.

The [same extracted circuit](../../../wave-physical/surfing/macro/README.md)
passed all 16 sums at 608 ps at FF and 2,760 ps at SS. The smallest
leads were 11.56 and 66.37 ps. Each of the 45 handoffs across the
three corners left both earlier arithmetic gates active.

In the [paired TT runs](../../../wave-physical/surfing/macro/resolution.json),
four launches repeat `3 + 1`. Change only the threshold magnitudes of
the transmitter devices by −50 mV and then +50 mV. The largest paired
rise difference across bits and launches changes as follows.

| Gate assistance | Maximum step | Transmitter (ps) | Output (ps) | Intermediate pulse check |
| --- | ---: | ---: | ---: | --- |
| On | 6 ps | 15.53 | 5.01 | Pass |
| On | 2 ps | 15.54 | 5.02 | Pass |
| Off | 6 ps | 15.42 | 17.94 | Fail |
| Off | 2 ps | 15.50 | 17.90 | Fail |

Every stored sum was 4. With assistance grounded, every pulse at
`r4_2t` fell short of 1.62 V in both threshold directions. Bounding
crossings by their adjacent 2 ps samples puts the assisted input spread
in 14–18 ps and the output spread in 4–8 ps. See the [relay traces](../../../wave-physical/surfing/macro/relay.svg).

### Perturb the adder thresholds

For [five ten-level additions](../../../wave-physical/surfing/stress/results.json)
at TT and 550 ps spacing, fix each circuit's sample at the center of
its nominal half-supply window. Changing the evaluation NMOS thresholds
by ±25 mV leaves **23.02 ps** to the nearest crossing with assistance
off and **61.06 ps** with it on. Moving timing inverter thresholds in
the opposite direction leaves **50.85 ps** with assistance on. These
voltage offsets have no single equivalent percentage of tile delay.

In a deliberately severe [test of reconverging paths](../../../wave-physical/surfing/stress/README.md),
the carry relay thresholds rose by 100 mV and the upper operand relay
thresholds fell by 100 mV. Without assistance the inputs to the
upper XOR overlap for only 12.41–25.94 ps. **All five pulses on sum bit 1
disappear.** With assistance the overlap is 128.53–132.87 ps and all
five additions pass.

## From one dot product to four

The [arithmetic graph](../../../wave-array/surfing/graph.py) uses 452
dual-rail cells in 15 levels for a dot product. The tile adds a relay
level to keep each output to two loads or fewer. Its 1,936 cells include
984 relays, 280 ANDs, 456 XORs and 216 majority gates.

The [proof](../../../wave-array/surfing/prove.py) checks the weights of all
256 partial-product bits. [CAE VCS](../../../wave-array/surfing/results.json)
checked the settled rails and packed sums against the registered tile
for 10,000 launches, independently of pulse timing.

The [connected dot product](../../../wave-physical/surfing/tile/dot4.json)
uses a driver for each input, a loaded pulse distribution tree at each
level and a latch on each output. Four TT launches spaced 1,000 ps apart
put two words in flight. The latest output pulse began 1,152–1,205 ps
after the first input pulse. All ten output pulses were simultaneously
high for as little as 18.26 ps. Each latch holds its own bit after the
pulse ends. Sampling the stored word two periods after launch returned
`0`, `900`, `333` and `155`.

A [GasP chain](../../../wave-physical/surfing/gasp/chain.py) produces
[the same results](../../../wave-physical/surfing/gasp/dot4.json) with
each stage passing a request forward and clearing the previous state.
Both circuits use an external clock to start each word. The next word's
last input rose at least 82.47 ps before the previous word's first output
with GasP and 87.46 ps with inverter pairs.

### Test correction inside the dot product

In the [TT load experiment](../../../wave-physical/surfing/review/phase_dot4_v1.json),
add 20 fF to both output rails of the eight transmitters feeding result
bit 0. Compare the same four launches before and after adding this load.
A [control](../../../wave-physical/surfing/review/README.md) leaves the
transmitters clocked but grounds the internal timing pins and replaces
their input loads with capacitors. Times are changes in ps.

| Timing assistance | At transmitters | At final arithmetic XOR | After ten more relays |
| --- | ---: | ---: | ---: |
| On | 33.12–33.42 | 14.13–15.92 | 9.08–11.05 |
| Off | 33.18–33.47 | 52.23–52.65 | 52.21–52.70 |

Both disabled runs lost pulses elsewhere in the dot product. The
comparison uses only the intact bit-0 path. Extra capacitance changes
waveform shape along with arrival time.

### Challenge the four passing TT words

The fitted replay flagged XOR 474 at launches 104 and 3,552. A single
[ngspice transient](../../../wave-physical/surfing/tile/witness/dot4_tt.json)
replays two four-word windows, each starting two words before the
flagged launch. Both expected zero rails fail to reach half supply.
The other six sums are correct. The [projection](../../../wave-eda/surfing/results/comparison.json)
using isolated loads misses both failures.

| Original launch | Fitted overlap | Measured overlap | Peak on zero rail | Expected sum | Stored sum |
| --- | ---: | ---: | ---: | ---: | ---: |
| 104 | 48.61 ps | 44.89 ps | 0.874 V | 249 | 505 |
| 3,552 | 23.05 ps | 39.93 ps | 0.604 V | 248 | 504 |

The TT midpoint is 0.9 V. The [independent decoder](check/witness.py)
checks both histories and reconstructs all eight stored words. This
directed failure sample gives no estimate of a random error rate.

With [wider timing inverters](../../../wave-physical/surfing/tile/witness/dot4_tt_repair.json),
the same two XOR inputs overlapped for 96.19 and 97.13 ps. Both zero
pulses lasted 149 ps. The receiver stored 249 and 248 correctly and
the other six sums still passed. Each new word arrived at least
45.91 ps before any output of the previous word rose.

### Restore two lost pulses at FF

The same four words [pass at SS](../../../wave-physical/surfing/tile/dot4_ss.json)
with 3,000 ps spacing. At FF and 700 ps spacing the [original chain](../../../wave-physical/surfing/tile/dot4_ff.json)
returns `0, 644, 333, 411`. XOR 474 misses two pulses and bit 8 keeps
its previous value. A [revised chain](../../../wave-physical/surfing/tile/repair/dot4_ff.json)
keeps the first two inverter pairs at 0.80 µm NMOS width and widens the
rest to 1.15 µm. The four reads return **`0, 900, 333, 155`** without
changing inputs or clock period.

| XOR 474, FF | Original input overlap | Original output peak | Fitted input overlap | Revised input overlap |
| --- | ---: | ---: | ---: | ---: |
| Second launch | 35.27 ps | 0.912 V | 67.76 ps | 73.52 ps |
| Fourth launch | 19.11 ps | 0.255 V | 35.82 ps | 62.67 ps |

Both original peaks miss half supply (0.975 V). The [fitted replay](../../../wave-eda/surfing/results/comparison.json)
flags those launches but overestimates overlap. The second fails its
receiver pulse width check (79.88 ps versus 80 ps) and the fourth fails
the XOR overlap check (35.82 ps versus 36 ps). Isolated cells predict
a pass. In the revised circuit the next input arrives 10–24 ps after
all previous output rises. Only pulse tails overlap, so this run counts
as **one word in flight** under the [trace definition](check/README.md).

Shortening the repaired chain's [launch period to 600 ps](../../../wave-physical/surfing/tile/repair/dot4_ff_period600.json)
restored two words in flight on the four-word sequence. The next word
led the first earlier output by 50.93–59.11 ps. All four sums passed
the two-period read.

A [different taper](../../../wave-physical/surfing/tile/tapered/dot4_ff.json)
using 0.95 µm later pairs passed six FF words, including a repeated final
input, at 700 ps. This is a different sequence from the paired test.

### Six launches through the full tile

The [connected TT tile](../../../wave-physical/surfing/tile/v1b/tile.json)
uses one root clock, four real inverter chains with 17 taps each, 64
transmitters and 40 static receivers. The [generator](../../../wave-physical/surfing/tile/run.py)
groups gates by output and uses 0.95 µm NMOS devices in every timing
inverter pair. Its 58,728 MOS devices drive 1 fF per internal data wire, 3 fF
on each final rail and 6 fF on each stored output, plus transistor loads.
The 1.8 V, 25 °C simulation used a maximum step of 5 ps.

The six inputs include a repeated last word. A new word arrived
140.691–161.433 ps before the previous word's earliest result on all five
boundaries. During each new word's input rises, 24–27 earlier arithmetic
gates stayed high and 28–32 still had to rise. The result rails had at
least 58.798 ps of common high time. Every received bit matched at the
scheduled read 2 ns after launch. All stored voltages stayed below 10%
or above 90% of supply for at least 297.5 ps before each read and
527.5 ps afterward when another word followed. The last read had 400 ps
of observation before the transient ended.

The [supply measurement](../../../wave-physical/surfing/tile/measure.py)
integrates current at the simulated supply over the entire run. Both
decks use 30 ps clock edges and 6 fF terminal loads. Their boundaries
differ. Surfing accepts held operands and reads output latches directly.
The [registered cut](../../../wave-physical/surfing/reference/results/compact_cut15_tt.json)
includes all register banks, local clock distribution and two extra
clocks to drain. Neither integral includes the external drivers.

| TT circuit | Root edges | Duration (ns) | Energy (pJ) | pJ per launch | Burst average (mW) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Surfing `v1b` | 6 | 7.6 | 2,977.86 | 496.31 | 391.82 |
| Registered cut | 8 | 24.2 | 163.23 | 27.21 | 6.75 |

These six-word windows give an 18.24× energy ratio. The average power
includes startup and drain. Estimating continuous power requires
repeated traffic with equivalent clock and registration boundaries.

### Chain choice and matched delay shifts

The [GasP tile](../../../wave-physical/surfing/gasp/tile.json)
replaces the four inverter chains with request and acknowledge stages.
It passed the same six TT words at 1 ns with the same observation
window. The minimum lead over the previous result rose from 140.69 to
163.73 ps. The shortest stable time before a read fell from 297.5 to
192.5 ps. GasP used 2,917.18 pJ over 7.6 ns, 2.04% less than `v1b`.
Of 240 result pulses, 149 crossed half supply before their local timing
pin reached 10%. Timing order alone cannot establish correction.

The [grouped tile](../../../wave-physical/surfing/tile/grouped/tile.json)
keeps the same 1,936 logic cells and uses a tapered timing chain.
The first two inverter pairs use 0.8 µm NMOS devices and later pairs
use 1.15 µm. Four chains supply 17 taps apiece. Each trial below sent
the same six words. The stored result was read at twice the period.
Lead measures the time from the last new input to the first old result.
Q margins measure simultaneous stability on all 40 stored bits.
The after margin excludes the last read, whose window ends at simulation
cutoff. Energy includes startup and drain.

| Chain | Period (ps) | Min lead (ps) | Q before / after (ps) | pJ per launch |
| --- | ---: | ---: | ---: | ---: |
| Grouped TT | 900 | 218.86 | 147.5 / 602.5 | 473.72 |
| [Grouped FF](../../../wave-physical/surfing/tile/grouped/tile_ff.json) | 600 | 97.40 | 163.5 / 337.5 | 534.98 |
| [Grouped SS](../../../wave-physical/surfing/tile/grouped/tile_ss.json) | 2,700 | 804.97 | 320 / 1,932 | 367.34 |
| [TX4 TT](../../../wave-physical/surfing/optimized/traces/fanout_tt_tile_taper_wn1.15_800ps.json) | 800 | 140.91 | 92.5 / 562.5 | 401.49 |
| [TX4 FF](../../../wave-physical/surfing/optimized/traces/fanout_ff_tile_taper_wn1.15_550ps.json) | 550 | 36.17 | 156.5 / 297.5 | 458.28 |
| [TX4 SS](../../../wave-physical/surfing/optimized/traces/fanout_ss_tile_taper_wn1.15_2450ps.json) | 2,450 | 524.62 | 251 / 1,751 | 316.34 |

In the [TT split test](../../../wave-physical/surfing/tile/grouped/tile_data25_timing0_split_arith.json),
4,240 arithmetic evaluation NMOS thresholds rose 25 mV in the first
row and 4,240 fell 25 mV in the second. The timing circuit and relays
kept their nominal models. All 240 bits passed at 900 ps. The first
row's interpolated output rises moved 0.72–4.72 ps later and the
second row's moved 0.70–4.76 ps earlier, with a 5 ps maximum step.
The minimum pre-read margin dropped from 147.5 to 142.5 ps. The
registered cut also passed its corresponding row split. These are
one deterministic stress direction per circuit.

### Faster launches and later reads

The [TX4 circuit](../../../wave-physical/surfing/optimized/README.md)
shares each launch NAND across four independently driven rail pairs.
That removes two relay levels. Four loaded timing chains have 15 taps
each. The checker uses the last rise among **all 256 pairs**, including
the slower copies of each bit. Six launches cover five distinct packed
inputs and a repeat of the last. Every read checks all 40 stored bits.

At TT the [520 ps run](../../../wave-physical/surfing/optimized/traces/fanout_tt_tile_taper_wn1.15_520ps.json)
and [480 ps run](../../../wave-physical/surfing/optimized/traces/fanout_tt_tile_taper_wn1.15_480ps.json)
both pass at a 1,560 ps read delay. Each row below just changes the
observation time on the same transient at that period. A bit counts
as unsettled when its samples do not agree at a valid voltage. The
wrong count covers settled bits only. Stability margins apply to all
40 bits, before and after each read with a following word.

| Period (ps) | Read | Delay (ps) | Wrong bits | Unsettled bits | Q before / after (ps) |
| --- | --- | ---: | ---: | ---: | ---: |
| 520 | 2T | 1,040 | 118 | 0 | — |
| 520 | 3T | 1,560 | 0 | 0 | 52.5 / 322.5 |
| 480 | 2T | 960 | 77 | 85 | — |
| 480 | 3T | 1,440 | 4 | 85 | — |
| 480 | 3T + 120 ps | 1,560 | 0 | 0 | 52.5 / 282.5 |
| 480 | 3T + 240 ps | 1,680 | 0 | 0 | 172.5 / 162.5 |
| 460 | 3T | 1,380 | 98 | 20 | — |
| 460 | 3½T | 1,610 | 0 | 0 | 102.5 / 212.5 |
| 450 | 3T | 1,350 | 118 | 0 | — |
| 450 | 3½T | 1,575 | 0 | 0 | 67.5 / 237.5 |

At 480 ps the last input rose 462.80–476.52 ps before the first
preceding result. Between 144 and 156 old arithmetic gates stayed high
throughout each new input arrival. The first result of the word two
places back had already risen by 3.49–17.41 ps. The peak complete-word
count is **two**, even with a read later than 3T. Simulated supply
energy was 2,349.67 pJ over 5 ns, or 391.61 pJ per launch and 469.93 mW
on average during the run. The delayed read is a measurement. A circuit
that generates the phase and captures the bits would add cost.

At [460 ps](../../../wave-physical/surfing/optimized/traces/fanout_tt_tile_taper_wn1.15_460ps.json)
all new input pairs had risen **21.83–35.45 ps before** the first output
of the word two launches back. That difference increased to 41.36–55.42 ps
at [450 ps](../../../wave-physical/surfing/optimized/traces/fanout_tt_tile_taper_wn1.15_450ps.json).
These are three complete words in flight. The read delay alone cannot
establish that count.

Check the [actual input ramps](../../../wave-physical/surfing/optimized/rates/input_margins.json)
separately. Each of the 164 changing bits must finish its 30 ps ramp
before its local launch pulse rises and wait until that pulse falls
before changing again. The table gives the smallest clearance on either
side of the ramp, using two voltage thresholds. The 10% test reserves
more time for reset. It is a design screen, not a measured setup or hold
requirement of a register. Each row has six correct 40-bit latch reads.
Energy includes startup and drain.

| Corner | Period (ps) | Read | 10% clearance (ps) | 50% clearance (ps) | pJ per launch |
| --- | ---: | ---: | ---: | ---: | ---: |
| TT | 520 | 3T | +21.96 | +53.94 | 398.17 |
| TT | 480 | 3¼T | −10.37 | +22.02 | 391.61 |
| TT | 460 | 3½T | −25.90 | +5.62 | 387.16 |
| TT, later input | 460 | 3½T | +106.62 | +138.62 | 388.96 |
| TT | 450 | 3½T | −33.83 | −2.62 | 384.59 |
| TT, later input | 400 | 4T | +77.65 | +110.69 | 368.53 |
| [FF](../../../wave-physical/surfing/optimized/traces/fanout_ff_tile_taper_wn1.15_330ps.json) | 330 | 3T | +3.11 | +25.55 | 454.58 |
| [SS](../../../wave-physical/surfing/optimized/traces/fanout_ss_tile_taper_wn1.15_1600ps.json) | 1,600 | 3T | +122.80 | +183.19 | 309.80 |

At 460 ps, [centering the input](../../../wave-physical/surfing/optimized/rates/README.md#center-the-input-transition-between-launch-pulses)
41 ps after the root edge instead of 92 ps before it adds 133 ps of
clearance after the preceding launch. The last new input led the first
output two words back by 21.91–35.47 ps. The 1,610 ps read still
had 102.5 / 212.5 ps margins. The [separate fitted replay](../../../wave-physical/surfing/optimized/rates/tt460_d41/replay.json)
uses all six measured timing trajectories and then repeats the last.
All 10,238 opportunities for three words in flight passed in the
10,240-word stream. The minimum lead fell to 7.17 ps and the lowest
recovery margin was 7.60 ps.

At [400 ps](../../../wave-physical/surfing/optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70.json)
the input ramps moved to root +70 ps. The last input still led the
first output two words back by at least 139.86 ps. At 3½T, 73 bits were
wrong and 45 unsettled. At **4T** all 240 bits matched, with margins
of 97.5 and 157.5 ps. The peak count was three complete words in flight.
The [400 ps fitted replay](../../../wave-physical/surfing/optimized/rates/tt400_d70/replay.json)
reported 970,001 recovery violations over 10,240 words, starting at
gate 512 on launch 1. The worst deficit was 50.93 ps. This screen
continues propagating pulses after flags. Its violations are neither
observed bit errors nor proof of a sustainable 400 ps period.
A [second six-word transistor burst](../../../wave-physical/surfing/optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70_stress.json)
exercised the model's first and worst recovery warnings. All 240 bits
matched at 4T with 102.5 / 162.5 ps margins. The minimum lead over
the first output two launches back was 140.01 ps.
In [two local probes](../../../wave-physical/surfing/optimized/recovery/README.md#check-early-and-late-warnings-at-a-400-ps-period)
all 730 observed intervals reached reset, including 60 with fitted
warnings. Gate 1664 had a 189.71 ps output gap but only 8.77 ps of
ready time before its next trigger. These probes cover selected gates.

The [area calculation](../../../wave-physical/surfing/area/compact.json)
gives 157,451 µm² for the held-input circuit and 159,672 µm² with
the register and clock allowance. The [TX4 route](../../../wave-physical/surfing/area/ROUTES.md)
matches the held-input area using the same cell dimensions but different
timing device widths. Its placement rows occupy 286,925 µm². No routed
clock or interconnect delays enter the 480 ps result.

### Fewer gates at the same period

The [compact tiles](../../../wave-physical/surfing/compact/README.md)
use a three-input XOR with keepers. At 480 ps spacing all three
TT circuits returned all 240 bits at 3T, or 1,440 ps. The 2T and
2½T controls both failed. To see overlap beyond the transmitters, wait
until all 256 new partial products have risen. The last column reports
the time still left before the first result of the previous word.

| TT circuit | Cells with register allowance (µm²) | Q before / after (ps) | pJ per launch | Minimum product lead (ps) |
| --- | ---: | ---: | ---: | ---: |
| [Three-input XOR](../../../wave-physical/surfing/compact/tt_480.json) | 116,090 | 112.5 / 192.5 | 286.22 | 181.03 |
| [Pruned with static relays](../../../wave-physical/surfing/compact/pruned_psbuf_tt_480.json) | 98,643 | 97.5 / 242.5 | 215.28 | 230.76 |
| [Remove another 60 relays](../../../wave-physical/surfing/compact/cut2_psbuf_tt_480.json) | 95,891 | 97.5 / 112.5 | 211.66 | 105.21 |

The supply integrals cover the full 5 ns including startup and drain.
The [area estimates](../../../wave-physical/surfing/area/COMPACT.md)
add 2,220.88 µm² for boundary flops and clock distribution to the held
circuits. Those devices and their energy are absent from the transients.

At each changing input, compare the start of the next 30 ps ramp to the
previous local launch pulse's falling crossing. The smallest differences
at 50% of supply were +22.02 ps in the first circuit and +19.85 ps
in the other two. At 10% they were **−10.37 ps and −12.38 ps**.
All three miss the input guard. At [720 ps](../../../wave-physical/surfing/compact/tt_720.json)
the first circuit cleared the 10% test by 182.58 ps with the same 1,440 ps
read delay, now 2T. Its last input still led the old result by 13.03 ps,
but some new partial products arrived up to 59.62 ps after that result.

### How much area survives the read guard?

The [smaller data cells](../../../wave-physical/surfing/area/dense.json)
reduce the `cut2_strong` tile to 59,076.66 µm² plus 2,220.88 µm² for flops
and clock distribution. The six-word test of four loaded 12-tap chains
uses a 30 ps input ramp centered **70 ps after** the clock edge.
The table compares two views of the same 18,064-transistor circuit.
Only the arithmetic gates and relays change to extracted devices and
internal capacitances. The I/O, timing circuit and inter-cell wires
retain their schematic models.

| TT `cut2_strong` view | Read delay (ps) | Q before / after (ps) | TX clearance at 10% (ps) | pJ per launch |
| --- | ---: | ---: | ---: | ---: |
| [Schematic](../../../wave-physical/surfing/lean/traces/cut2_strong_tt_480_d70_s-80.json) | 1,360 | 62.5 / 52.5 | +79.85 | 186.95 |
| [Extracted data cells](../../../wave-physical/surfing/lean/traces/cut2_strong_gds_tt_480_d70_s20.json) | 1,460 | 27.5 / 27.5 | +79.86 | 201.76 |

At 3T, the [extracted case](../../../wave-physical/surfing/lean/traces/cut2_strong_gds_tt_480_d70.json)
had the correct values but only 7.5 ps of margin before the read.
Moving the observation 20 ps later on the same transient clears
the ±20 ps guard with 7.5 ps to spare. The 5 ns supply integral was
1,210.55 pJ including startup and drain. It excludes input drive and
the register allowance. New inputs led the first old output by at
least 116.89 ps. Two complete words overlapped.

Receiver latches store each bit separately. In the extracted case the
shortest low interval on any one output pair was **138.99 ps** at half
supply. Across the whole word, a new pulse rose **40.37 ps before**
the last old pulse fell. A circuit expecting every output pair to be
low at once would miss that boundary.

The smaller 54,030.57 µm² `cut2_inset` variant missed bit 8's voltage
window at [3T](../../../wave-physical/surfing/lean/traces/cut2_inset_gds_tt_480_d70.json)
and [3T + 20 ps](../../../wave-physical/surfing/lean/traces/cut2_inset_gds_tt_480_d70_s20.json).
At [3T + 40 ps](../../../wave-physical/surfing/lean/traces/cut2_inset_gds_tt_480_d70_s40.json)
all 240 bits matched, but the shared margins were only 12.5 ps on
each side. That area does not qualify for the 480 ps comparison.

Two changes recovered margin. [Slowing `cut2` to 520 ps](../../../wave-physical/surfing/lean/traces/cut2_inset_gds_tt_520_d70_s-60.json)
allows a common read at 1,500 ps. The [`tail3` circuit](../../../wave-physical/surfing/lean/README.md)
adds 16 output relays, two on bit 0 and one each on bits 1 and 2
of every dot product. It also narrows the timing inverters after the
first two pairs from 1.15 to 0.95 µm. Cell area increases 400.38 µm² to
54,430.95 µm² including the same register allowance.

| Inset cells at TT | Period (ps) | Read (ps) | Q before / after (ps) | TX guard at 10% (ps) | Min. TX lead (ps) | pJ per launch |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `cut2`, 1.15 µm | 520 | 1,500 | 57.5 / 32.5 | 80.06 | 80.14 | 207.15 |
| [`tail3`, 0.95 µm](../../../wave-physical/surfing/lean/traces/tail3_w095_inset_gds_tt_480_d70_s100.json) | 480 | 1,540 | 102.5 / 42.5 | 79.86 | 209.25 | 204.27 |
| [`tail3`, reset failure on other inputs](../../../wave-physical/surfing/lean/traces/tail3_w095_inset_gds_tt_460_d70_s120.json) | 460 | 1,500 | 62.5 / 62.5 | 79.66 | 229.68 | 199.97 |
| [`tail3`, failed on other inputs](../../../wave-physical/surfing/lean/traces/tail3_w095_inset_gds_tt_440_d70_s180.json) | 440 | 1,500 | 62.5 / 47.5 | 79.36 | 250.96 | 194.79 |

The table reports the original **six-word** trials. Each had two
complete words in flight. An [eight-word test at 440 ps](../../../wave-eda/surfing/inset/tail440_witness.json)
found a counterexample. On launch index 2, `t1231` peaked at 1.335 V
and stayed above half supply for only 63.73 ps. The receiver never
changed state. Bit 18 remained wrong at reads from 1,480 through
1,540 ps. A later read cannot recover a missing write. The same
trial recorded 24 incomplete relay resets and four incomplete
majority resets.

With [the same eight inputs at 460 ps](../../../wave-eda/surfing/inset/tail460_witness.json),
bit 18 was unsettled at 1,500 ps. At 1,540 ps all 320 bits matched
with 27.5 ps on each side. However, 17 relay pulses missed reset,
including gate 1214 at 0.499 V against a 0.18 V limit. Both 440 and
460 ps are excluded from the throughput comparison for this tile.

In the original six-word trial at 440 ps,
all 256 new partial products arrived at least 170.62 ps before the
first old result. Each result pair had a low gap of at least 90.94 ps
at half supply, but different bits of successive words overlapped by
27.08 ps. The [gap and recovery study](../../../wave-physical/surfing/lean_fitted/README.md)
shows why a half-supply gap overstates the time available for recharge.
The timing-pulse minimum of 1.6208 V leaves just 0.8 mV above the
required 1.62 V at a 5 ps maximum step. At 460 ps the minimum
was 1.65761 V, leaving 37.61 mV. The
[440 ps control with wider clock pulses](../../../wave-physical/surfing/lean/traces/tail3_h240_inset_gds_tt_440_d70_s180.json)
used 1.15 µm drive and 240 ps root high time. It lost four parity pulses.
The successful run used 0.95 µm drive and a 220 ps high time.
Its full 4.8 ns transient drew 1,168.73 pJ, including
startup and drain. No clocked receiver or external drive power is included.

At 480 ps, the [original 1,500 ps observation](../../../wave-physical/surfing/lean/traces/tail3_w095_inset_gds_tt_480_d70_s60.json)
had 62.5 / 82.5 ps margins over the six words. A [second set of eight words](../../../wave-eda/surfing/inset/tail480_witness_plan.json)
targeted limited setup and hold in the fitted model. The [transistor
trace](../../../wave-eda/surfing/inset/tail480_witness.json) still returned
320 correct bits at 1,500 ps but left only 5 / 87.5 ps around that read.
At 1,538 ps the eight-word margins were 43 / 49.5 ps. At **1,540 ps**
they were 45 / 47.5 ps. The comparison uses 1,540 ps, which leaves
at least 42.5 ps on either side across both streams. Both delays were
selected before measuring the second burst.

The [0.95 µm `cut2` corner study](../../../wave-physical/surfing/lean_pvt/README.md)
kept the same device sizes and changed the period, input phase and read
phase. Each row passed all 240 bits with two complete words in flight.
Data and read times are relative to the launch root, in ps.

| Corner | Period | Data center | Read | Q before / after | Min. TX lead | Million tiles/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TT | 520 | 70 | 1,510 | 77.5 / 42.5 | 100.10 | 1,923.08 |
| FF | 330 | 40 | 950 | 57.5 / 38.5 | 68.47 | 3,030.30 |
| SS | 1,800 | 120 | 4,700 | 172 / 200 | 93.20 | 555.56 |

Using the same data phases, [`tail3` at FF](../../../wave-physical/surfing/lean_pvt/traces/ff330_tail3_w095.json)
passed at 330 ps, with a 970 ps read and 74.5 / 51.5 ps margins.
[`tail3` at SS](../../../wave-physical/surfing/lean_pvt/traces/ss1800_tail3_w095.json)
passed at 1,800 ps with a 4,800 ps read and 272 / 450 ps margins.
The minimum transmitter leads were 102.07 and 418.22 ps respectively.
The last new partial product also beat the first old result by at
least 52.24 ps at FF and 148.32 ps at SS.

At SS, 2,040 ps spacing also produced six correct words with reads at 4,800 ps.
The first old output had already risen when the last new input arrived.
The last old output followed by at least 723.57 ps. This is partial overlap.

In [matched TT transistor runs](../../../wave-physical/surfing/lean_ocv/README.md)
3,032 evaluation NMOS devices per row received opposite ±25 mV shifts.
The [480 ps `tail3` circuit](../../../wave-physical/surfing/lean_ocv/tt480_tail3_w095.json)
returned 240 correct bits at 1,540 ps with 87.5 ps before and
42.5 ps after each read. Intersecting the nominal six-word window,
the split window and the separate eight-word window leaves a common
interval of **1,495 to 1,582.5 ps**. Any observation from 1,515 to
1,562.5 ps meets the ±20 ps guard in these sampled windows. Only
the six-word latch test used the split. The clocked circuit and
eight-word run used nominal thresholds.
The [six-word 440 ps split](../../../wave-physical/surfing/lean_ocv/tt440_tail3_w095.json)
passed with 37.5 / 42.5 ps margins at 1,500 ps. The
[460 ps split](../../../wave-physical/surfing/lean_ocv/tt460_tail3_w095.json)
passed with 62.5 / 42.5 ps margins at 1,520 ps. The separate
eight-word failures still rule out both periods.
Both `cut2` variants at 480 ps lost data pulses. In the 520 ps inset
case with 0.95 µm timing inverters, the 1,510 ps read retained 57.5 /
42.5 ps margins under the split, down from 77.5 / 42.5 ps nominally.
The six-word result covers that offset pattern. The [longer inset
replays](../../../wave-eda/surfing/inset/README.md) screen the fitted
timing model for other operand histories. For example, at the 1,510 ps
read the model flagged a late bit in a separate [eight-word sequence](../../../wave-eda/surfing/inset/trim520_witness.json).
In the transistor simulation all 320 bits matched with at least
32.5 ps before and 42.5 ps after each read.

For `cut2` at 520 ps, a [common 1,520 ps read](../../../wave-physical/surfing/lean_pvt/intersection.json)
covers the nominal six words, a 100 °C run, the ±25 mV split and
the extra eight words. It leaves at least 27.5 / 32.5 ps across
the four independent trials. The ±20 ps guard permits read offsets
from 1,512.5 to 1,532.5 ps.
The [replica sensor](presets/README.md) also selected that setting at
[1.75 and 1.85 V](../../../wave-physical/surfing/lean_pvt/README.md).
At 1.75 V only 7.5 ps remained before sampling. At 1.85 V the next
word arrived early and four bits were unsettled. No single read
delay covers all three voltages with the ±20 ps guard.

### Clocked capture at 480 ps

The [connected `tail3` test](../../../wave-physical/surfing/readout/tail3.json)
adds 64 transparent-low input latches, 40 output flops, 20 clock buffers
and 72 clock inverters. An ideal root drives a 225 ps high and 255 ps
low clock with 80 ps ramps. The [single-bank budget](../../../wave-physical/surfing/lean/README.md#area-and-capture)
needs at least 209 ps high and 247 ps low, ruling out a 440 ps period
for this capture bank.

The last new input preceded the first old output by 209.44–224.60 ps
across five handoffs. The local capture clocks derive from root edge
`n+3`. All 40 registered outputs were stable together from 2,067.5 to
2,302.5 ps after launch. **All 240 bits matched at 2,120 ps**.
Setup and hold cleared their 10/90% limits by 22.62 and 20.20 ps.
Clock low width and slew cleared by just 2.01 and 1.02 ps. Both
margins are smaller than the 5 ps simulation step. A
[1 ps receiver replay](../../../wave-physical/surfing/readout/precision.json)
on the first dot product passed 60 bits with 1.95 and 1.55 ps
respectively. It retained the original arithmetic waveforms. The
[shorter `cut2` control](../../../wave-physical/surfing/readout/README.md#why-the-shortened-paths-missed-timing)
returned the same values but missed setup and hold by 13.06 and 1.01 ps.

Three further clocks repeated the last input to drain the six useful
results. The 6.44 ns run drew 1,902.55 pJ, or 317.09 pJ per useful tile
including startup and drain. Ideal root and input drive energy are
excluded. [Cell costs](../../../wave-physical/surfing/readout/README.md#area-at-the-boundary)
replace the allowance in the latch-only rows with the actual 2,542.44 µm²
boundary and clock cells plus 138.88 µm² distribution reserve. The total
of 54,891.40 µm² just fits the 54,905 µm² parity budget from the 2,400 ps
grid. The [2,385 ps routed control](#routed-controls) lowers the budget
to 54,561.84 µm². Clock routing, source drive and variation can change
these margins.

### How fast can the gates recover?

The [longer TX4 replay](../../../wave-physical/surfing/optimized/rates/README.md#check-longer-sequences)
uses the fitted cell model and a timing-chain measurement at each
period. The first four clock trajectories are measured. Later launches
repeat the fourth trajectory. Each run checks 10,240 inputs and a
separate 324-word stream covering 27,888 local input transitions.

| Corner | Period (ps) | Read (ps) | Worst recovery margin (ps) | 10,240 words | 324 words |
| --- | ---: | ---: | ---: | --- | --- |
| TT | 520 | 1,560 | +67.22 | Pass | Pass |
| TT | 480 | 1,560 | +26.68 | Pass | Pass |
| TT | 460 | 1,610 | +7.34 | Pass | Pass |
| TT | 450 | 1,575 | −2.33 | Fail | Pass |
| FF | 330 | 990 | +34.87 | Pass | Pass |
| SS | 1,600 | 4,800 | +112.59 | Pass | Pass |

At [450 ps](../../../wave-physical/surfing/optimized/rates/tt450/replay.json)
the first of 64 recovery violations occurs at gate 1779 on launch
203. A receiver can still have a positive nominal sampling margin
after an internal failure. The combinations exercised by the short
transition stream do not reproduce every timing history.

A [separate four-transmitter test](../../../wave-physical/surfing/optimized/rates/launch_window.json)
checks when the next binary input begins to change relative to the
previous launch pulse's falling midpoint. At 480 ps the clearance
is 22.78 ps. It falls to 6.34 ps at 460 ps and −1.87 ps at 450 ps.
This uses the 50% voltage crossing. The transmitter can still be
clearing as the input starts to move. A held-input source and
repeatable read phase are part of the fast burst assumptions.

### Does a timing perturbation shrink in the full tile?

The [paired load test](../../../wave-physical/surfing/review/phase_tile_grouped.json)
applies identical operands to all four sums over four TT launches at
900 ps. Add 20 fF to each rail of the eight transmitters that drive
the low bit of dot `[0,0]`. Dot `[1,1]` uses none of those inputs.
Subtract its simultaneous crossing time from the corresponding loaded
path. Grounding the internal assist pins leaves the timing trees
connected to the transmitters with a 3 fF replacement load per detached
gate.

| Paired low-bit arrival difference (ps) | Assisted | Grounded |
| --- | ---: | ---: |
| Transmitters | 33.12–33.42 | 33.19–33.47 |
| Last arithmetic XOR | 9.35–11.62 | 52.47–52.76 |
| Last relay | 2.52–2.92 | 52.62–52.86 |
| Stored rising / falling edges | 2.51 / 2.64 | 52.65 / 52.71 |

The [sample brackets](../../../wave-physical/surfing/review/tile_samples.json)
put the final relay differences in −5 to 10 ps with assistance and
45 to 55 ps with it grounded. The assisted tile passed all 8,000 data
pulse checks. The two measured low-bit paths remained readable in
the grounded control, but other paths failed. That control establishes
how much the skew changed on the paired paths only.

### Capture with 104 real flops

The [synchronous circuit](../../../wave-physical/surfing/sync/README.md)
uses the original grouped 0.95 µm chains. A clock tree drives
64 launch and 40 capture flops. Four delay and driver pairs start
the timing chains. Each capture edge comes two periods after launch.
Read the energy columns over eight root periods with the same six
useful words and two drain clocks on both designs.

| Corner | Launch spacing (ps) | Setup / hold slack (ps) | Latest Q from launch (ps) | Surfing / cut (pJ) | Ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| [TT](../../../wave-physical/surfing/sync/tile_tt.json) | 1,200 | 179.4 / 617.8 | 3,215.9 | 3,562.19 / 163.24 | 21.82× |
| [FF](../../../wave-physical/surfing/sync/tile_ff.json) | 800 | 195.9 / 312.8 | 2,124.5 | 4,072.32 / 188.46 | 21.61× |
| [TT split clock](../../../wave-physical/surfing/sync/split/tile_tt.json) | 1,000 | 76.0 / 538.5 | 2,802.5 | 3,601.75 / 163.24 | 22.06× |

In the first two rows the prior result had already started at the last new input rise.
At TT, 18–20 gates from the earlier arithmetic remained high and
four of five handoffs still had a result bit pending. At FF, 4–9
remained high and all earlier result bits had risen. Both runs
therefore have peak one by the [complete-word definition](check/README.md).
The clock tree borrows lumped wire loads from the much smaller
`tile_cm3100`. The tile needs a new clock route. The supply comparison
excludes energy from ideal external drivers.

The [split clock](../../../wave-physical/surfing/sync/registered.py) moves
four launch-buffer inputs to the external root. Capture keeps two buffer
stages and starts at least 275.15 ps later than launch on each edge.
At 1 GHz all new inputs precede the first old result by 128.24–148.88 ps.
The tile now has two complete words in flight with real flops. Cell area
is unchanged. The ideal 30 ps root now drives five buffer inputs and
71.51 fF of estimated wire load instead of one input and 35.76 fF.

### What changes on routed wires

Changing the [routing guides](../../../wave-physical/surfing/compact_repairs/README.md)
cut the load on rail `n574` from 31.64 to 11.93 fF. The circuit, placement
and first six inputs stayed fixed. At TT 640 ps, the original route
left `n574` at 0.222 V between pulses, above the 0.18 V limit. Both
sinks also missed reset. The revised route pulled it down to 0.019 V
on these inputs. A different sequence exposed another failing rail.
**All 240 Q bits were correct in both runs.** Checking only the latches
would have missed the [reset failure](../../../wave-physical/surfing/compact_rc/recovery.svg).

Each row uses a six-word burst and a ±20 ps read guard. TX lead runs
from the last new encoded input to the earliest prior receiver edge,
using interpolated half-supply crossings on a 5 ps simulation grid.
Supply energy per word includes startup and drain.

| Route and inputs | Period (ps) | Latch read (ps) | Shared Q interval (ps) | TX lead (ps) | pJ/word | Pulse checks |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [Original](../../../wave-physical/surfing/compact_rc/evidence/tile640_coupled.json) | 640 | 1,920 | 1,892.5–1,967.5 | 79.38–116.17 | 271.98 | Reset failed |
| [Original](../../../wave-physical/surfing/compact_rc/evidence/tile650_coupled.json) | 650 | 1,950 | 1,892.5–1,977.5 | 69.65–105.85 | 273.72 | First burst passed, later reset failed |
| [Original](../../../wave-physical/surfing/compact_rc/evidence/tile680_coupled.json) | 680 | 1,950 | 1,892.5–2,007.5 | 40.75–76.09 | 278.30 | Pass |
| [Original, six unseen](../../../wave-physical/surfing/compact_rc/evidence/tile680_heldout.json) | 680 | 1,950 | 1,897.5–2,012.5 | 48.33–78.40 | 276.93 | Pass |
| [Revised](../../../wave-physical/surfing/compact_rc/evidence/guide640_coupled.json) | 640 | 1,920 | 1,882.5–1,967.5 | 110.16–122.91 | 271.34 | First burst passed, later reset failed |
| [Revised, six unseen](../../../wave-physical/surfing/compact_rc/evidence/guide640_heldout.json) | 640 | 1,920 | 1,892.5–1,975.0 | 113.41–128.37 | 270.21 | This burst passed |
| [Revised](../../../wave-physical/surfing/compact_rc/evidence/guide660_coupled.json) | 660 | 1,940 | 1,887.5–1,987.5 | 90.73–104.19 | 274.80 | Pass |

At 640 ps on the revised route, **all 256 new partial products** rose before
any old result reached its receiver on all ten handoffs across the two
bursts, with a minimum lead of 5.835 ps. At least 200 old arithmetic
gates were still high at launch. Each burst passed 7,344
driver events, 12,816 receiving logic inputs, 6,576 local assists,
288 timing taps and 240 receiver pulses. The weakest timing leaf
cleared 1.62 V by 11.2 mV.

[Seven additional inputs](../../../wave-physical/surfing/compact_rc/evidence/guide640_complement.json)
passed the same read with a shared Q interval of 1,897.5–1,972.5 ps.
Across these three bursts the 1,920 ps read left only 2.5 ps
beyond the required 20 ps setup guard.

**The revised 640 ps setting fails on [nine stress inputs](../../../wave-eda/surfing/transfer/routed/guide640_extremes_observed.json).**
The third word had a wrong bit 18 at the lower guard, 1,900 ps.
The shared Q interval was 1,912.5–1,962.5 ps. All 360 bits passed
at 1,940 ±20 ps, but `n331` retained 0.222 V between pulses.
Its two loads also missed reset. No read phase repairs the internal
failure. The timing below for a single folded dot concerns a separate
circuit.

Increasing spacing to **660 ps** on that same layout restored the
internal pulses in the [same nine-word sequence](../../../wave-eda/surfing/transfer/routed/guide660_extremes_observed.json).
Rail `n331` reached 0.132 V, clearing the 0.18 V reset check.
The shared Q interval was 1,912.5–1,982.5 ps. The 1,940 ±20 ps
observation passed both this sequence and the original six inputs.
On the six inputs all 256 transmitters beat the first old receiver
on every handoff, but only 1,258 of 1,280 new products did.

A separate [ten-word burst](../../../wave-physical/surfing/compact_rc/evidence/guide660_extended.json)
at 660 ps ends with three successive zero-product words. All 400 bits
passed at 1,940 ±20 ps. The weakest sink returned to 0.16343 V,
16.57 mV below the limit. At 640 ps on this route even the
[29-word burst](../../../wave-physical/surfing/compact_rc/evidence/guide640_directed.json)
passed. It missed the fault found with the nine targeted inputs.

At 680 ps on the original route, the [29-word burst](../../../wave-physical/surfing/compact_rc/evidence/tile680_directed.json)
passed all 35,496 driver events and 1,160 output bits at each of
1,930, 1,950 and 1,970 ps. The last new input preceded the first
old receiver by 40.75–83.37 ps. Of 7,168 new partial products,
6,354 arrived before the first old receiver and all beat the last.
The supply averaged 277.30 pJ per useful launch including startup
and drain. These 29 inputs exercised 5,064 of the 5,136 possible
gate and Boolean operand combinations. Seven additional inputs
covered the rest. That count does not cover transition histories.

At 680 ps, reading the original route at 2T or 3T missed 118 or
three bits on the first burst. Keeping the 1,950 ps delay fixed
passed both bursts, [seven more operands](../../../wave-eda/surfing/transfer/routed/tile680_complement_observed.json)
and a [nine-word stress test](../../../wave-eda/surfing/transfer/routed/tile680_extremes_observed.json).
Reset headroom at `n574` dropped from 103.73 mV on the first burst to
3 mV under stress. At 650 ps the first burst already left only 3.19 mV.

The [10,240-word model](../../../wave-eda/surfing/transfer/routed/stream.md)
uses the first measured burst to fit delays separately for each route
and period. It predicted [no violations at 680 ps](../../../wave-eda/surfing/transfer/routed/tile680_stream.json),
[985 reset violations at 650 ps](../../../wave-eda/surfing/transfer/routed/tile650_stream.json)
and [106 storage violations on the revised route at 640 ps](../../../wave-eda/surfing/transfer/routed/guide640_stream.json).
The last prediction concerns the 20 ps guard at a 1,920 ps read.
The [650 ps stress trial](../../../wave-eda/surfing/transfer/routed/tile650_extremes_observed.json)
shows why the model alone cannot certify or reject a period. The
[predicted worst rail](../../../wave-eda/surfing/transfer/routed/tile650_extremes_plan.json)
`t574` reached 0.036 V in SPICE, well below the 0.196 V prediction.
Rail `n332` came closest to failure at 0.178 V, just 2.39 mV below
the reset limit. All 240 bits passed at 1,950 ±20 ps.

**The original 650 ps setting fails.** Replaying the sequence around
the weakest 680 ps reset in a [second targeted 650 ps test](../../../wave-eda/surfing/transfer/routed/tile650_neighbor_observed.json)
left `n574` at 0.343 V. Both sinks also missed reset.
All 240 output bits still matched at 1,930, 1,950 and 1,970 ps.
Changing the read delay cannot restore this internal pulse.

### Corner and local variation checks on TX2

The [coupled tile variation tests](../../../wave-physical/surfing/routed_pvt/README.md)
keep the original six operands. At TT, shifting 3,032 operand NMOS
thresholds by +25 mV in one row and 3,032 by −25 mV in the other
passed at [680 ps](../../../wave-physical/surfing/routed_pvt/split.json).
The common interval for the 1,950 ps read narrowed to
1,902.5–2,002.5 ps. The [revised route](../../../wave-physical/surfing/routed_pvt/guide_split.json)
also passed the split and its [reverse](../../../wave-physical/surfing/routed_pvt/guide_reverse.json)
at 640 ps, but still fails the separate nine-word test above. Timing
and precharge devices were nominal. The registered layout uses a
different signal route and clock network.

The [opposing logic and timing shifts](../../../wave-physical/surfing/routed_pvt/guide_fast_clock.json)
raised all 6,064 operand NMOS thresholds by 25 mV while lowering the
threshold magnitudes of the 224 timing spine devices by 25 mV.
All six words passed at 640 ps with a 1,920 ±20 ps read. Reading
20 ps later missed the late guard on bit 30. This control uses
the six nominal inputs, so the nine-word reset failure still applies.

At FF (1.95 V, −40 °C) the [revised route](../../../wave-physical/surfing/routed_pvt/guide_ff.json)
passed at 430 ps after an explicit power ramp and clear. All 240 bits
passed at 1,230 ±20 ps. The last new input preceded the first old
receiver by at least 52.78 ps. The [original FF test](../../../wave-physical/surfing/routed_pvt/ff_auto.json)
with automatic startup recorded a solver warning, so that run is
excluded from the comparison. With an explicit supply ramp and clear,
the [original route](../../../wave-physical/surfing/routed_pvt/ff.json)
passed at 450 ps. The 1,250 ps read left 54.5 ps before and 47.5 ps
after sampling. Both routes passed a common 1,240 ±20 ps read.

At SS (1.40 V, −40 °C), both layouts used 2,160 ps spacing.
Reading the [original route](../../../wave-physical/surfing/routed_pvt/ss.json)
at 6,120 ps returned all 240 bits. The early guard found bit 18
unsettled on the last launch. A 6,170 ps read chosen from this
measurement passed both guards. The [revised route](../../../wave-physical/surfing/routed_pvt/guide_ss.json)
passed at 6,140 ps.

### What the TX2 cell area includes

The [TX2 layout](../../../wave-physical/surfing/compact_route/cut2_tx2.json)
has four local dots and 128 two-pair transmitters. Its 1,548 generated
cells and 112 capacitor proxies occupy 52,830.67 µm² in a 108,253.82 µm²
core. The revised route uses 8,827 wire resistors and 28,193 inter-net
capacitors. The [assembled layout](../../../wave-physical/surfing/assembly/README.md)
passed Magic and KLayout checks after row assembly. The original
route retains two Magic square-corner markers. The capacitor slots
in both layouts reserve sites and contacts. The simulated padding
still needs physical capacitors.

Each of 64 shared D inputs drives two transmitters. One root drives
eight clock inputs. Ideal sources enforce 30 ps ramps, with data
centered 70 ps after launch. The revised layout gave 76.49 ps setup
and 118.59 ps hold at the 10% launch thresholds. The [largest original
input wire](../../../wave-physical/surfing/compact_route/ports.json)
loads the source with 94.03 fF before transistor capacitance.
The [comparison allowance](../../../wave-physical/surfing/area/powered.json)
of 2,220.88 µm² brings the total to 55,051.55 µm². It does not model
the source drive, phase generator or output capture. The separately
priced registered layout requires 57,845.48 µm² of cells.

### Routed launch and capture

**The six-word 624 ps result does not qualify under stress.**
The [nine-word test](../../../wave-physical/surfing/readout/registered-tile-stress.json)
returned all 360 bits at 2,656 ±20 ps. Four driver pairs missed
18 resets and eight sink pairs missed 36. Between launches 6 and 7,
`n379` stayed at 0.41381 V and the two loads reached 0.41438 and
0.41419 V against a 0.18 V limit. The [guard samples](../../../wave-physical/surfing/readout/registered-tile-stress-guards.json)
show why a correct port read alone misses this failure.

The [registered 2×2 layout](../../../wave-physical/surfing/registered_route/tile_reg.json)
includes 64 launch latches, 40 capture flops and the clock and data
buffers. Its 57,845.48 µm² of cells occupy 113,666.52 µm² of rows.
The [624 ps test](../../../wave-physical/surfing/readout/registered-tile.json)
uses one 303 ps high / 321 ps low clock with 80 ps ramps. The ideal
source drives 24 inputs and about 213 fF including wire and pin loads.
Input ramps are centered 135 ps before launch. From −103 to +457 ps
relative to each launch edge, data stays within 10% of the rails.

The first rising edge is at 200 ps. Six useful launches, including a
repeated last word, are followed by three clocks holding that operand.
All 11,016 driver pulses passed. Over the five useful handoffs, the
last new input led the first prior receiver by 130.94–146.42 ps.
Even the last new partial product led by 21.09–37.11 ps.

For word 0, the capture root rises at 2,072 ps, three periods after
launch. The capture flops see this edge another 223.17–414.81 ps later.
The first output was sampled at 2,856 ps. Across all six words the
common stable output interval was 2,613.5–2,886.5 ps relative to launch,
including the 2,656 ps read. The guarded setup and hold margins were
76.46 and 8.24 ps. The launch latches cleared transmitter setup
and hold by 8.65 and 10.37 ps.

The 7.792 ns transient drew 2,534.31 pJ from VDD, averaging **325 mW**
over the measured startup, burst and drain. That gives 422.39 pJ
per useful tile. Continuous switching power depends on traffic
and excludes the idle tail in this experiment. The supply integral
omits energy from the ideal external drivers.

Adding [two upstream clock cells](../../../wave-physical/surfing/root_drive/README.md)
moves the read to 2,960 ps. The [six original inputs](../../../wave-physical/surfing/root_drive/tile.json)
passed there. The [carry challenge](../../../wave-physical/surfing/root_drive/carry.json)
also returned all 240 bits, but `t815` only reset to 0.20766 V and
both loads missed reset. That circuit also stays off the frontier.

The [640 ps test](../../../wave-physical/surfing/readout/registered-tile-640.json)
passed all 11,016 driver pulse checks across six useful launches and
three drain clocks. The last new input arrived 115.36–128.81 ps before
the first previous receiver pulse. Capture used the third rising clock
after launch. The 40 clock pins saw that edge 223.05–414.55 ps after the
root. Every word read correctly at 2,720 ps.

**The 640 ps trial fails its hold requirement.** On bit 30, the
previous data lasted 18.37 ps against a 38 ps requirement. Timing
between half-supply crossings alone would have shown 2.91 ps to spare,
but the [capture check](../../../wave-physical/surfing/readout/REGISTERED.md)
uses settled data and the first sign of contamination. It found a
19.63 ps shortfall. The supply delivered 2,550.97 pJ across startup,
nine clocks and drain, or 425.16 pJ per useful launch.

The shorter period helps hold because capture follows launch by
**three** clocks, whereas the next input arrives just **one** clock
later. Reducing the period by 16 ps advances capture by 48 ps
and the next launch by 16 ps. At fixed propagation delays this
adds 32 ps of hold margin and reduces setup margin. Measured hold
improved by 27.87 ps. The input phase also moved from −143 to −135 ps,
so these runs do not isolate period alone.

### Extra clock loads at three corners

The [registered corner tests](../../../wave-physical/surfing/registered_pvt/README.md)
add a `clkinv_2` input at bits 6 and 9 of each dot. At FF the original
clock reached eight pins faster than the Liberty table covered. The
added transistors bring the fastest measured slew to 10.108 ps against
the 10 ps table minimum. They add 40.0384 µm² to the routed base,
for 57,885.52 µm². Their wiring is unmodeled. The testbench supplies
a different clock and input phase at each corner.

| Corner | Period / high / data phase (ps) | Capture | Read (ps) | Setup / hold margin (ps) | Overlap |
| --- | ---: | ---: | ---: | ---: | --- |
| FF | 595 / 255 / −130 | n+2 | 1,885 | 46.377 / 197.342 | Partial |
| TT | 624 / 303 / −135 | n+3 | 2,656 | 76.462 / 8.241 | Complete |
| SS | 3,290 / 1,400 / −1,060 | n+2 | 10,350 | 334.971 / 708.582 | Partial |

All three initial bursts passed six 40-bit reads. Only TT launched
all new inputs before the previous word's first receiver pulse. At FF
and SS, the previous word was already arriving. The mixed comparison
keeps the repeat at 624 ps outside the frontier because its six words
do not exercise the known reset failure.

### Lower-bias arithmetic on the same wires

Replacing 968 gates with [weaker cells](../../../wave-physical/surfing/power_tile/README.md)
changed the widths and pin locations. The simulation retained the old
coupled interconnect. Its 48,396.42 µm² footprint is a projection.
The input spacing was 1,095 ps, capture occurred on edge n+2, and
the read at 3,445 ±20 ps lies inside the common 2,935.5–3,675.5 ps
window. Both the [six original launches](../../../wave-physical/surfing/power_tile/evidence/matched/results.json)
and the [nine-word challenge](../../../wave-physical/surfing/power_tile/evidence/stress/results.json)
passed. The latter had 7.769 ps of transmitter lead margin, 251.311 ps
of register setup and 153.491 ps of hold margin. The first old receiver
rose before the last new input, so this is partial overlap.

The [matched supply measurements](../../../wave-physical/surfing/power_tile/evidence/comparison.json)
on the six inputs give 216.09 pJ per occupied cycle and 321.04 pJ per
useful result including startup and drain. Those are 9.02× and 11.75×
the corresponding `pipe2d` values. Both the clock schedule and the
cells changed relative to 624 ps. The experiment does not isolate how
much of the energy difference came from resizing alone.

The [independent 46,684.77 µm² placement](../../../wave-physical/pareto/stream/README.md)
would need a period below 560.990 ps to beat `pipe2d` per occupied
area on a steady stream. Four conventional lanes fit in 43,924 µm²
and can take turns every 596.25 ps before steering and collection.
Assuming three capture cycles, the placement needs at most 894, 631
or 582 ps to beat the best equal-area pool on 6, 32 or 256 results.
None of these crossover times is a measured operating point.

The [DOT8 gate](../../../wave-physical/surfing/burst_energy/README.md)
uses one registered dot engine. With 9.41 fF select trim, suppressing
three redundant arithmetic launches reduced supply energy from 369.97
to 171.59 pJ per command across two adjacent processor commands.
Both versions returned the two expected partial sums on time. The
measurement excludes host writeback and uses a different workload,
so it stays outside the tile frontier.

### Energy on the same six inputs

The [matched supply integrals](../../../wave-physical/surfing/matched_power/README.md)
cover TT, 1.80 V, 25 °C, 80 ps ramps, coupled routed wires and 6 fF
per output. Both designs use clocked boundaries and 40 output flops.
The 624 ps circuit accepted inputs 3.82× as often on this specific
burst. Its later reset failure limits what can be inferred from it.

| VDD measurement | `pipe2d` at 2,385 ps | Registered TX2 at 624 ps | TX2 / `pipe2d` |
| --- | ---: | ---: | ---: |
| Whole burst including drain (pJ) | 163.96 | 2,534.31 | 15.46× |
| Whole burst per completed tile (pJ) | 27.33 | 422.39 | 15.46× |
| Occupied cycles 3–5 (pJ/cycle) | 23.95 | 282.32 | 11.79× |
| Changing inputs on cycles 3–4 (pJ/cycle) | 29.79 | 285.16 | 9.57× |
| Mean power over cycles 3–5 (mW) | 10.04 | 452.44 | 45.06× |

Counting the first edge as zero, both designs accept useful inputs
and retire outputs on cycles 3, 4 and 5. The last input repeats.
On that cycle `pipe2d` drew 12.27 pJ and the pulse circuit drew
276.66 pJ. The two designs retire different words during these
cycles because they have different depths. This short occupied
interval does not establish steady-state power at equal throughput.

The burst totals include two drain clocks on `pipe2d` and three on
TX2, plus the final settling interval through 2,600 ps after the
last rising edge. The tail beyond the last complete period contributed
0.002 pJ and 317.36 pJ respectively. The simulation excludes energy
from the ideal port drivers. Both use the same approximate SKY130 HD
models for the registers and omit supply drop.

### Shared four-pair transmitters

The earlier TX4 tile passed with a 960 ps period and a
2,130 ps read in the [routed `cut2` transient](../../../wave-physical/surfing/compact_wire/evidence/heavy.json).
The test used extracted cells, 2,946 signal nets and grounded coupling.
A stronger transmitter, altered timing ladder and wider clock inverter
fit the [pin-compatible route](../../../wave-physical/surfing/compact_route/cut2_short.json).
The 59,076.66 µm² of cells occupied a 108,253.82 µm² core.
The area comparison adds 2,220.88 µm² for the unmodeled clock and flops.
All 7,344 driver pulses, 12,816 logic inputs, 6,192 timing inputs,
240 receiver events and 240 Q bits passed. The common Q interval
was 1,975.605–2,284.666 ps. Reads at 2T and 3T missed 9 and 118 bits.
The supply provided 325.19 pJ per launch including startup and drain.

This was **partial overlap**. Across five boundaries, the final new
input arrived 237.75–266.23 ps after the first previous result bit and
196.48–272.33 ps before the last at their drivers. Measurements at
the [receiver pins](../../../wave-physical/surfing/compact_wire/evidence/heavy_handoff.json)
gave 237.72–266.20 ps after the first and 196.60–272.34 ps before
the last. Even the last new partial product
preceded the last old result by 84.23–160.08 ps. The compact route
does not establish a routed rate for `tail3`.

In the [compact full-tile comparison](../../../wave-physical/surfing/compact_wire/README.md)
all cells include extracted devices and internal capacitances. Both
480 ps runs use three words and the same `strong` cells. With estimated
loads the 1,570 ps read passed. With 8,106 wire resistors and 10,842
grounded capacitors the receivers saw 54 of 120 expected rises. No
read delay recovered all bits. The separate [two-adder comparison](../../../wave-physical/surfing/compact_rc/README.md)
isolates failures at the transmitters and first adders.

A revised transmitter and timing chain at 920 ps recovered 160 of
160 bit samples on four words at a 2,120 ps read. The 2T read had
21 bad bits. Despite the later correct reads, `t249` peaked at 1.579 V
and both of its loads missed 1.62 V. This case fails the pulse check.
[Extra parallel inverters at 720 ps](../../../wave-physical/surfing/compact_wire/evidence/assisted.json)
gave 240 correct reads at 2,030 ps, but `t1194` merged the last two
pulses on the repeated operand. The last result persisted in its
latch. This drive experiment reused the original wires without routing
the added inverters.

Adding a second output finger on the 140 rails above 22 fF
restored all stored bits with [690 ps](../../../wave-physical/surfing/compact_wire/evidence/split690.json)
and [710 ps](../../../wave-physical/surfing/compact_wire/evidence/split710.json)
spacing and 1,980 and 2,000 ps reads. The last new transmitter
preceded the first old output on every handoff, but 22 and 30
timing pulses missed the 1.62 V minimum. Neither trial qualifies.

Another [timing ladder at 700 ps](../../../wave-physical/surfing/compact_wire/evidence/split700.json)
passed the first six words. All new transmitters rose 16.22–41.60 ps
before the first prior [receiver input](../../../wave-physical/surfing/compact_wire/evidence/split700_handoff.json).
Alternating 511 and 512 in one dot product [exposed a reset failure](../../../wave-physical/surfing/compact_wire/evidence/carry700.json).
Rail `n1202` only fell to 0.416 V and both sinks missed reset.
All 480 output checks across these two bursts still passed at
[2,000 ±20 ps](../../../wave-physical/surfing/compact_wire/evidence/common700.json).
This failure excludes the original buffer sizing.

Narrowing the evaluation transistors in the eight buffers feeding
the last adders from 1.00 to 0.55 µm [recovered both bursts](../../../wave-physical/surfing/compact_wire/evidence/common_trim700.json).
The worst voltage at the affected sink fell from 0.416 V to 0.079 V.
All 480 bits passed at 2,000 ±20 ps in the common 1,965.6–2,040.6 ps
interval. The last new input preceded the first prior receiver by
11.50–41.59 ps. Supply energy per word was 293.01 pJ on the original
inputs and 292.85 pJ under carry stress.

### How fast is one routed dot?

A [single routed dot product](../../../wave-physical/surfing/compact_rc/evidence/dot720_rc.json)
passed all six 10-bit sums at TT, 720 ps spacing and a 1,890 ps read.
The same sums passed with [explicit coupling](../../../wave-physical/surfing/compact_rc/evidence/dot720_coupled.json).
Across five handoffs the last new input led the first old result by
27.35–30.61 ps in the coupled case.
The [640 ps coupled test](../../../wave-physical/surfing/compact_rc/evidence/dot640_coupled.json)
also passed all six sums at a 1,840 ps read, with leads of 107.08–108.88 ps.
A [630 ps burst](../../../wave-physical/surfing/compact_rc/evidence/dot630_coupled.json)
passed at that same read delay. At [620 ps](../../../wave-physical/surfing/compact_rc/evidence/dot620_coupled.json)
`t167` missed the reset threshold.
The same circuit passed at [FF 460 ps](../../../wave-physical/surfing/compact_rc/evidence/dot460_ff.json)
and [SS 2,160 ps](../../../wave-physical/surfing/compact_rc/evidence/dot2160_ss.json).
The dot occupies 13,728.17 µm²
of cells in a 25,689.64 µm² core. Four copies would need their own
interconnect and timing distribution.

Adding [32 launch latches and ten capture flops](../../../wave-physical/surfing/readout/routed.json)
to the 640 ps coupled dot gave all 60 correct bits at a 2,640 ps
observation. Setup and hold had 25.24 / 61.11 ps to spare. The
slowest reset reached 0.176 V against a 0.180 V maximum. The
modeled boundary adds 1,951.87 µm² to the routed core cells,
for 15,680.04 µm² in all. Its extra wires are estimated.

A [second dot product](../../../wave-physical/surfing/compact_rc/README.md#generated-cells-with-routed-wires)
uses [automatically generated cell layouts](../../../wave-physical/surfing/autocell/README.md)
for all 387 active instances plus 28 pad instances. Its 15,905.25 µm²
of cells occupy a 29,323.12 µm² core. With 6,228 coupling capacitors,
the [720 ps trial](../../../wave-physical/surfing/compact_rc/evidence/auto720_coupled.json)
passed six sums at a 1,990 ps read with ±20 ps guards. The last new
input preceded the first old receiver pulse by 49.00–90.25 ps.
At [640 ps](../../../wave-physical/surfing/compact_rc/evidence/auto640_coupled.json)
the stored sums still matched at 1,940 ps, but pair 302 only reset
to 0.269 V. This misses the 0.18 V limit.

Reducing the generated gate pitch from 690 to 480 nm shrank the
[cell area](../../../wave-physical/surfing/compact_route/dot4_tight.json)
to 13,207.67 µm². The [640 ps routed trial](../../../wave-physical/surfing/compact_rc/evidence/tight640_coupled.json)
passed all 60 bits with a 3T read at 1,920 ps. The last new input
led the first old receiver pulse by at least 129.49 ps. OpenRCX
skipped one self-loop on a reset pin. The [layout checks](../../../wave-physical/surfing/compact_route/README.md)
show that the reset net still reaches all ten receivers.

This generated design also passed at [TT 600 ps](../../../wave-physical/surfing/compact_rc/evidence/tight600_coupled.json),
[FF 460 ps](../../../wave-physical/surfing/compact_rc/evidence/tight460_ff.json)
and [SS 2,160 ps](../../../wave-physical/surfing/compact_rc/evidence/tight2160_ss.json).
Read offsets were 1,900 / 1,250 / 6,070 ps. These three trials used
the on-cell receiver latches with ideal scheduled reads.

Adding [32 launch latches and ten output flops](../../../wave-physical/surfing/readout/tight.json)
to this generated 640 ps dot increased its total cell budget to
15,217.09 µm². All 60 registered bits matched at 2,640 ps.
Setup and hold cleared their limits by 62.20 / 28.98 ps. The
input and clock networks use modeled cells and estimated boundary wiring.

With [all boundary wires routed](../../../wave-physical/surfing/readout/REGISTERED.md),
the same 15,217.09 µm² of cells returned all 60 bits at 2,720 ps.
The output flops capture on the third clock after launch. Their clock
pins see the edge 206.24–387.94 ps after the root. Setup and hold
cleared their budgets by 113.42 and 6.63 ps. Applying input data
174 ps before the root gave all 60 bits but missed the transmitter
hold requirement by 17.99 ps. Moving the transition center to 135 ps
before the root restored 22.72 ps of hold margin.

A [folded transistor layout](../../../wave-physical/surfing/folded_rc/evidence/routed_tt640.json)
occupies 10,978.03 µm² for one dot with no timing-tree padding.
On the initial 640 ps burst the final new transmitter led the first
old receiver by 155.70–164.30 ps. All 60 bits passed at 1,920 ±20 ps,
within a common interval of 1,832.5–2,002.5 ps. Energy was 68.51 pJ
per dot in that burst. The [carry sequence](../../../wave-physical/surfing/folded_rc/evidence/routed_carry640.json)
also passed. Both used distributed wire resistance and coupling.

The [flat Magic extraction](../../../wave-physical/surfing/rc_crosscheck/tt640/folded_flat.json)
with capacitances and no wire resistance **failed** on the original
six inputs. Rail `n92` retained 0.217 V, eight timing pins shared a
weak pulse and one bit missed the 1,900 ps early check. This makes
the folded dot result extraction-dependent. At [680 ps](../../../wave-physical/surfing/rc_crosscheck/tt680/folded_flat.json)
the flat model passed the first six words at 1,960 ±20 ps.
An eight-word challenge produced a weak `n216` pulse in both extractions.
The [distributed model](../../../wave-physical/surfing/rc_crosscheck/tt680/challenge_distributed.json)
peaked at 1.603 V and the [flat model](../../../wave-physical/surfing/rc_crosscheck/tt680/challenge_flat.json)
at 1.611 V against the 1.62 V minimum. Both sinks also failed.
Correct output reads at 2,000 ±20 ps do not qualify 680 ps on this
folded circuit. Both tests use ideal
boundary sources and direct latch reads. Neither gives a 2×2 rate.

### Why the original larger route missed pulses

In a [complete fixed-spine tile](../../../wave-physical/surfing/extracted/README.md#test-the-complete-tile),
ngspice used the distributed resistors and ground capacitances from the
[routed proxy](../../../wave-physical/surfing/wires/spines.json) at TT.
The first three inputs match `v1b`. The circuit uses a tapered chain,
stronger data and timing drivers, and 1.2 ns spacing. It tests the
combined changes, so it cannot isolate wire delay alone.

All 68 timing taps and 2,000 timing pins passed. Missing or weak pulses
affected 161 of 2,000 data driver pairs and 15 of 40 receiver pairs.
The [stored words](../../../wave-physical/surfing/extracted/evidence/spines_sized_tt.json)
had 0, 5 and 8 wrong bits. A zero first read can come from the initial
clear. At the first wrong bit, XOR 1960 received only 35.69 ps of input
overlap and its true output reached 0.257 V.

For area, the [raised-pin route](../../../wave-physical/surfing/area/ROUTES.md)
uses drawn pin geometry. It enlarges 20 timing drivers and seven
transmitters, adding 402.89 µm² to the nominal held-input circuit.
The resulting 190,224.94 µm² of cells occupy 341,657.68 µm² of placement
rows. Adding the same unplaced clock and register allowance as for
`v1b` gives 192,445.82 µm² of cells. These measurements describe a
different layout from the fixed-spine timing test.
The [partial simulation of edits on that layout](../../../wave-physical/surfing/extracted/README.md#what-the-interrupted-trace-shows)
stopped before the first read. Its good partial products cannot establish
the final sums.

### Where the tile timing model fails

Use [the live-load tables](../../../wave-physical/surfing/fitted/README.md)
to account for input skew and the changes in delay and width when a gate
drives other gates. With the original timing chain, the [first TT failure](../../../wave-eda/surfing/native/results/fitted.json)
is at the final XOR on node 1961. On launch 162 the two required pulses
overlap for 44.625 ps. The gate model requires 54 ps. This is a timing
violation in replay. It does not show a missing pulse in ngspice.

The [tapered chain](../../../wave-physical/surfing/pulses/sizing.json)
keeps the first two timing inverter pairs at 0.80 µm NMOS width and
widens the rest to 0.95 µm. At the same TT launch and read clocks, the
[10,240-word replay](../../../wave-eda/surfing/native/results/tapered.json)
passes with **12.54 ps** of overlap margin. At FF with 700 ps spacing,
it first falls short by 0.39 ps on launch 2,987. At SS and 3,000 ps
spacing the original and tapered runs both pass, with 50.92 and 75.53 ps
margin respectively. All tapered runs stay within the measured phase
range. Original TT timing puts 365,615 gate events outside that range,
where replay uses unassisted delay.

### Compare with the isolated-cell model

The [original model](../../../wave-eda/surfing/native/results/bursts.json)
uses 6 and 11 fF lumped loads. It passed 10,240 tile samples per corner,
including the 10,000 inputs used by the routed controls. Sampling one
period early missed the correct launch index at every bit. All replays
repeat the last measured timing pulse for the rest of the stream.
Overlap margin is the time when both required inputs are high, less
the gate's overlap requirement. Launch indices start at zero.

| Corner | Period (ps) | Two-period sample (ns) | Million tiles/s | Overlap margin (ps) | First failed check with assistance off |
| --- | ---: | ---: | ---: | ---: | --- |
| TT | 1,000 | 2.0 | 1,000.00 | 34.19 | Input overlap on word 84 |
| FF | 700 | 1.4 | 1,428.57 | 10.06 | Input overlap on word 84 |
| SS | 3,000 | 6.0 | 333.33 | 195.76 | Receiver setup on word 1 |

The [CPU and CUDA checks](../../../wave-eda/surfing/gpu/README.md)
agree on the nominal and stressed isolated-cell runs. After a failure
replay propagates ideal logic to locate other timing problems. A hold
failure on launch `i` can spoil the read of launch `i−1`. Only a stream
with no violations counts as passing.

## Routed controls

These are the [CAE gate runs](../calibration/README.md) at TT, 1.80 V
and 25 °C. Each run checked the same 10,000 consecutive launches on all
40 receiver pins. The capture edge is two periods after launch in all
three cases. Area counts routed standard cells including local clock
trees, before fillers. The separately routed sensor, controller and
bridge add 1,506 µm² to either calibrated wave.

| Layout | Area (µm²) | Period (ps) | Capture (ns) | Million tiles/s | Billion tiles/s/mm² |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Registered cut](../calibration/compact_cut15/fixed.json) | 10,453 | 3,000 | 6.0 | 333.33 | 31.89 |
| [`tile_cm3100`](../calibration/tile_cm3100/measured.json) | 12,075 | 3,200 | 6.4 | 312.50 | 25.88 |
| [`tile_cm2700`](../calibration/tile_cm2700/measured.json) | 12,271 | 2,800 | 5.6 | 357.14 | 29.10 |

The [deeper pipeline study](../pareto/README.md) uses the same unsigned
operation. On its 100 ps grid, [`pipe2d`](../../../wave-physical/pareto/gate/results/pareto_pipe2d_tt.json)
captures after two 2,400 ps periods and [`pipe6`](../../../wave-physical/pareto/gate/results/pareto_pipe6_tt.json)
after six 1,400 ps periods. Both VCS runs matched all 10,000 inputs.
At 23,234 µm², `pipe6` delivers 714.29 million tiles/s or 30.74 billion
tiles/s/mm². It also passes the separate ±5% static screen at 1,400 ps.

Tighter [`pipe2d`](../../../wave-physical/pareto/gate/results/pareto_pipe2d_floor.json)
and [`pipe6`](../../../wave-physical/pareto/gate/results/pareto_pipe6_floor.json)
gate runs passed at 2,385 and 1,379 ps. In addition to 10,000 matched
outputs, the tests checked 840,000 and 6,920,000 intermediate register
samples. The [2,361 ps control](../../../wave-physical/pareto/gate/pipe2d_2361.json)
stopped at the setup-or-unknown monitor on `m1_80/D`. It supplies no
numerical negative slack or arithmetic error count.

The [coupled transistor test of `pipe6` at 1,379 ps](../../../wave-physical/surfing/matched_power/PIPE6.md)
read all 240 output bits correctly but missed setup by 56.842 ps in
bank 4 and 147.105 ps in bank 5. Three launch-flop outputs missed the
next-edge voltage check. This setting remains in the model-specific
STA and VCS results and stays off the mixed frontier.

The [eight-stage control](../../../wave-physical/pareto/gate/results/pareto_pipe8_edge.json)
passed 10,000 inputs at 1,360 ps, with seven intermediate banks
checked and output capture at 10,880 ps. Its static data floor was
1,250 ps and its clock pulse floor was 1,348 ps. Both `pipe8` and
`pipe2d` use [280 µm square dies](../../../wave-physical/surfing/area/COMPACT.md#compare-area-at-the-same-scope).
Their active cells occupy 38.8% and 16.4% of the placement rows.
Ranking by die area therefore depends on the unused space in these
particular floorplans. The comparison above uses occupied cell area.

### Same inputs on the routed tiles

The [transistor reference](../../../wave-physical/surfing/reference/README.md)
uses the six packed words of the `v1b` surfing experiment and two drain
clocks. It keeps the clock tree and represents each routed wire by its
total SPEF capacitance. The cut tests 984 register samples per corner.
All returned the expected sums without extra output transitions.
The [TT split](../../../wave-physical/surfing/reference/results/compact_cut15_tt_split.json)
also passed after shifting 1,916 arithmetic NFET thresholds by +25 mV
in one row and 1,916 by −25 mV in the other.

| Registered cut | Period (ps) | Latest Q settlement after capture root (ps) | Eight-clock supply energy (pJ) |
| --- | ---: | ---: | ---: |
| [TT](../../../wave-physical/surfing/reference/results/compact_cut15_tt.json) | 3,000 | 1,087.5 | 163.23 |
| [FF](../../../wave-physical/surfing/reference/results/compact_cut15_ff.json) | 1,900 | 710 | 188.45 |
| [SS](../../../wave-physical/surfing/reference/results/compact_cut15_ss.json) | 12,800 | 4,701.77 | 95.58 |

At [TT and 3,200 ps](../../../wave-physical/surfing/reference/results/tile_cm3100_tt.json)
`tile_cm3100` produced nine wrong bits using schematic cells. In
the [cell extraction repeat](../../../wave-physical/surfing/reference/README.md#why-the-tt-result-changes),
all 624 checks passed. On the same nine pins, the next change at D
moved from 70.78–182.56 ps before the capture edge to 710.19–1,695.51 ps
after it. Both views keep the routed net capacitances and use regular
NFETs for four special pass devices per flop. Internal capacitance and
junction models differ. FF and SS schematic runs missed 11 and 7 output
bits, respectively. The TT correction cannot establish their margins.

### Area needed to match the registered cut

The [estimated circuit](../../../wave-physical/surfing/area/results.json)
occupies **189,822 µm²** including conversion, timing distribution and
capacitive padding. The pulse model uses held inputs and output latches.
Budgeting for 64 launch flops, 40 capture flops and a local clock tree
as on `tile_cm3100` brings the total to **192,043 µm²**, 18.4 times
the registered cut. Relays account for 78,796 µm² of the 166,720 µm²
of data logic. The [estimate](../../../wave-physical/surfing/area/estimate.py)
combines drawn cell footprints and standard-cell equivalents for
padding. It excludes routing space, calibration and the external clock.

At one word per launch, equal throughput per area requires the same
area × period. The registered cut gives `10,453 × 3,000 = 31,359,000`
µm²·ps. At 1,000 ps a competing tile would need to fit in 31,359 µm².
Even the lowest [standard-cell packing estimate](../../../wave-physical/surfing/area/results.json)
of 97,542 µm² would require a period of 321.49 ps or less.
The [pulse model](../../../wave-eda/surfing/model.py) allows
[388 ps to recover](../../../wave-physical/surfing/cells/tt.json)
at each first-stage relay, for either input rail. Under that model the
relays alone preclude a density win. The recovery check uses the worst
sampled reset time across input phases.

## Variation across a tile

The [isolated-cell pulse replay](../../../wave-eda/surfing/variation/results.json) and
[gate replay](../../../wave-eda/surfing/variation/controls.json) use the
same 10,000 launches. Ten tests apply both signs of a 5% change to
each of five delay patterns. These are a common shift, opposite shifts
in data and timing, horizontal and vertical gradients, and opposite
shifts in the two halves. Each count requires a full passing stream.
A separate test draws 32 sets of independent Gaussian delay changes with
5% standard deviation, holding each set fixed for 512 launches.
Each cell lists **TT / FF / SS**. A dash denotes an untested corner.

| Circuit | Period (ps) | Patterns passed out of 10 | Independent draws passed out of 32 |
| --- | ---: | ---: | ---: |
| Registered cut | 3000 / 1900 / 12800 | 4 / 6 / 4 | 21 / 26 / 19 |
| `tile_cm3100` | 3200 / 2100 / 12400 | 10 / 10 / 10 | 32 / 32 / 32 |
| `tile_cm2700` | 2800 / — / — | 10 / — / — | 32 / — / — |
| Surfing, graph order | 1000 / 700 / 3000 | 7 / 7 / 9 | 22 / 11 / 7 |
| Surfing, grouped by output | 1000 / 700 / 3000 | 9 / 9 / 10 | 27 / 12 / 6 |
| Surfing, graph order with taper | 1000 / 700 / 3000 | 9 / 9 / 9 | 30 / 30 / 7 |
| Surfing, grouped with taper | 1000 / 700 / 3000 | 10 / 10 / 10 | 30 / 31 / 7 |

At 3,200 ps TT the registered cut passed all ten patterns. On the
original surfing tile, sharing a timing spine among gates that feed
the same dot product removed a split-field failure at TT launch 99.
Both assignments lost overlap on launch 162 with data 5% faster and
timing 5% slower. A vertical gradient exposed a failure at launch
641 in graph order, beyond the short test.

Switch to the [live-load fit](../../../wave-eda/surfing/variation/fitted.json)
on the grouped, tapered tile and repeat just the **512-word prefix**.
It passes **9 / 6 / 9** of the ten patterns and **5 / 0 / 0** of the 32
independent draws. With 5% faster data and 5% slower timing, overlap fails
on TT launch 145. In that pattern 47,706 TT and 54,381 FF events fall
outside the measured phase range. The model uses unassisted delay there.

To isolate the effect of feedback, [freeze the phase](../../../wave-eda/surfing/native/pulses.cpp)
of each gate's delay lookup at its nominal value for that launch.
With grouping and the original TT timing, this control passes 4 of 32
independent draws, compared with 27 when the gates respond to phase.
The frozen version also passes the differential pattern that defeats
active correction. A coherent timing shift can move many gates away
from their useful phase range.

The [gate replay](../../../wave-eda/surfing/variation/README.md)
uses routed locations and checks register timing with 20 ps uncertainty.
The pulse model places cells by tree position, varies the shared spine,
branches, data and receiver limits, and uses a fixed assist width.
It samples latches directly. The smallest setup or hold margin among
passing signed runs was 94.48 ps with lumped loads and 177.92 ps with the
fit. A ±20 ps read guard would preserve those verdicts. These draws have
no associated yield estimate.

### Compare the guarded tile clocks

The [matched comparison](../../../wave-eda/surfing/variation/README.md#compare-the-delayed-launch-bank-and-the-faster-pulse-clock)
uses the ten signed fields and two sets of 32 independent draws. The
second set uses a fresh 512-word stream and new random seeds. Every row
samples at two periods. The routed gate models include 20 ps uncertainty.
For the surfing model, the entire ±20 ps read interval must fit inside
the receiver's valid window. Each triple gives **TT / FF / SS**.

| Circuit | Period (ps) | Signed passes / 10 | Independent passes / 32 | Confirmation passes / 32 |
| --- | ---: | ---: | ---: | ---: |
| Registered cut | 3200 / 2000 / 13500 | 10 / 10 / 10 | 32 / 32 / 32 | 32 / 32 / 32 |
| [Wave `tile_r3`](../calibration/robust/validation/README.md) | 3000 / 1900 / 12400 | 10 / 10 / 10 | 32 / 32 / 32 | 32 / 32 / 32 |
| Four-pair transmitters | 800 / 550 / 2450 | 7 / 9 / 6 | 30 / 21 / 0 | 27 / 27 / 1 |
| Same transmitters, revised receivers | 800 / 550 / 2450 | 5 / 9 / 3 | 29 / 31 / 0 | 27 / 28 / 1 |

The `tile_r3` screen includes its three extra launch clock buffers.
The minimum input hold margins were 311.26 / 166.88 / 1,281.65 ps.
The [nominal replay](../../../wave-eda/replay/results/auto_tile_r3_ocv.json)
matched 883,681 receiver input transitions and 1.2 million CAE captures.
The routed designs also have [static bounds](../calibration/robust/validation/tile_r3/bounds.json).
The pulse screen tests a different circuit from the full TT `v1b` run
and lacks an equivalent static bound.

### Shared transmitters and read guards

The [15-tap model](../../../wave-eda/surfing/variation/TX4.md)
uses measured four-pair transmitters and timing pulses at each period.
Sharing the transmitters removes 412 relays. With 1.15 µm later timing
inverters, [159,672 µm² of cells](../../../wave-physical/surfing/area/FANOUT.md)
and an 800 ps period, the TT projection gives 1,250 million tiles/s or
7.83 billion tiles/s/mm². The [CPU and CUDA calculations](../../../wave-eda/surfing/gpu/README.md)
agree. At SS the [2,300 ps run](../../../wave-eda/surfing/native/results/accelerated.json)
first missed setup on launch 163. The [2,450 ps run](../../../wave-eda/surfing/native/results/ss2450.json)
passed all 10,240 launches. The minimum leads over [all adjacent words](../../../wave-eda/surfing/native/results/flight.json)
at 800 / 550 / 2,450 ps were 123.74 / 21.94 / 475.55 ps.

The revised receiver characterization assumes 6 fF at Q. With slower
edges and 9 fF, the [TT receiver](../../../wave-physical/surfing/io/APERTURE.md)
took up to 251.87 ps to settle, exceeding the modeled 250 ps limit.

The faster points below keep the original receiver. Each column
counts full passes out of ten signed ±5% patterns over 10,000 launches.

| Corner | Period (ps) | At 2T | ±20 ps guard | ±40 ps guard |
| --- | ---: | ---: | ---: | ---: |
| TT | 800 | 10 | 7 | 5 |
| FF | 550 | 9 | 9 | 9 |
| SS | 2,450 | 6 | 6 | 5 |

At TT, moving the read 100 ps later restores 10/10 with a ±40 ps
guard in the [phase sweep](../../../wave-eda/surfing/variation/windows.json).
That requires a different sampling edge.

The [longer periods](../../../wave-eda/surfing/variation/TX4.md)
give the revised receiver more time to settle. Here each signed count
applies to both receivers with a ±20 ps guard. The mismatch counts
use the original and revised limits at an exact two-period read.

| Corner | Period (ps) | Signed passes / 10 | Independent passes / 32 | Confirmation passes / 32 |
| --- | ---: | ---: | ---: | ---: |
| TT | 850 | 10 | 30 → 32 | 27 → 29 |
| FF | 600 | 9 | 21 → 31 | 27 → 28 |
| SS | 2,600 | 9 | 0 → 23 | 1 → 17 |

### How much variation fits at the same rate?

At 3,200 ps TT the [bounded model](../../../wave-eda/variation/README.md)
allows ±6.7907% data delay on the cut and ±9.3837% on `tile_cm3100`.
That period is too long for `tile_cm2700` because the next word can
overwrite the current one. At 2,800 ps the faster wave allows ±6.0418%.
No single TT clock code meets all three layouts' guarded checks.

Re-spacing the grouped, tapered pulses to the same 3,200 ps interval in
the isolated-cell model requires moving the read to **one period**.
At that edge the first 512 words pass all ten patterns. Leaving it at
two periods picks up the wrong launch on every pattern. This test shifts
the measured pulses in time without remeasuring their shapes.

A separate [clock gate test](clocking/README.md) with 104 flops at SS
passed all 832 samples using 4,800 ps spacing and 52.5% duty. It tests
clock delivery without arithmetic. The same period with 50% duty fell
68.49 ps short on a capacitive load model.

For each layout, the table gives the **shortest passing period in ps**
on a 100 ps grid. Each cell lists TT / FF / SS. The model allows early
and late paths to shift in opposite directions. It includes the routed
20 ps uncertainty, another 20 ps of differential clock skew, 5 ps jitter
and 1,000 ppm drift. Even the 0% column includes these clock allowances.
The registered cut misses setup by 2 ps at its nominal 3,000 ps TT
setting under the extra skew allowance.

| Layout | 0% | ±2% | ±5% |
| --- | --- | --- | --- |
| [Registered cut](../../../wave-eda/variation/results/compact_cut15_bounds.json) | 3100 / 1900 / 12900 | 3100 / 2000 / 13100 | 3200 / 2000 / 13500 |
| [`tile_cm3100`](../../../wave-eda/variation/results/tile_cm3100_bounds.json) | 2900 / 1900 / 11600 | 3000 / 2000 / 11800 | 3100 / 2000 / 12500 |
| [`tile_cm2700`](../../../wave-eda/variation/results/tile_cm2700_bounds.json) | 2700 / 1700 / 10500 | 2700 / 1700 / — | 2800 / — / — |

A dash means no code passes. Each layout reuses one extracted interconnect
model across corners. See the [variation report](../variation/README.md) for
timing failures that a successful finite stream can miss.

## Reproduce the comparison

From `wave-lab` with the sibling checkouts and Python 3.10+, run

```sh
make surfing-check
python3 -B -m unittest discover -s reports/surfing
python3 -B reports/surfing/check/verify.py --physical tile/v1b/tile.json --json
python3 -B reports/surfing/check/verify.py --physical optimized/traces/fanout_tt_tile_taper_wn1.15_480ps.json --json
```

The [audit](audit.py) recomputes the [comparison](comparison.json)
offline. It checks the gate capture intervals, reruns the static timing
sweep from saved constraints, regenerates the settled tile equations and
[decodes the pulse traces](check/decode.py). The [viewer](../../traceview/surfing/README.md)
shows the launch, local timing and result rails together.
The individual trace checks report two words in flight. The TX4 check
also lists the alternative read times and the counts of wrong and
unsettled bits.

For coupled TX2, add a suite to `TX2_INPUTS` in [audit.py](audit.py)
once its archive is in [compact_rc/evidence](../../../wave-physical/surfing/compact_rc/evidence/).
The audit checks the requested inputs, graph, wiring, clocks, guard
samples and local arithmetic coverage against that layout and read.
The viewer groups these runs under the same operating point. A failed
stress test excludes the point even if another sequence passes.

For other connected transistor archives, list the exact expected
file, operation, corner and revision in the [checker](check/verify.py).
Generate a candidate comparison and inspect changed results and hashes.

```sh
python3 -B reports/surfing/audit.py --json > reports/surfing/comparison.new.json
diff -u reports/surfing/comparison.json reports/surfing/comparison.new.json
```

The `case_sha256` fields bind the specific fitted and tapered tile cases
using sorted compact JSON. Other digests cover the original file bytes.
Use `make record-views` to regenerate the surfing and Pareto snapshots
together and rebuild both pages. Repeat `make surfing-check`.

With ngspice and a C++17 compiler, `make surfing` runs the TT adder
and all three TT tile models under `build/surfing_*/`. The test expects
the fitted model to fail and the tapered model to pass.

To repeat the functional test, run `make surfing-proof` with Yosys
and `make surfing-vcs` with [CAE access](../../README.md#run-vcs-on-cae).
For the transistor tests, install ngspice and run `make surfing-add2`,
`make surfing-dot4` and `make surfing-tile` separately. The first command
runs the short TT adder. The last runs the full TT `v1b` transistor deck.
Each command prints its own directory under
`../wave-physical/build/surfing/`.
