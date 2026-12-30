# Signed INT8 systolic array on SKY130

For higher throughput, see the [24-bit interleaved design](fast24/README.md)
and the [32-bit redesign with registered carries](sliced/README.md).
This page describes the original full-width accumulator.

The [2×2 array](../../../wave-array/rtl/int8/README.md) accepts a column
and a row every clock. Each PE holds a signed 32-bit sum and passes
its signed bytes to the next PE. For a 2×16 by 16×2 matrix product,
the four sums appear together 20 periods after the first input and
five periods after the last. With consecutive matrices, the next four
sums arrive 16 periods later.

## What changed in the multiplier

The [mapper](../../../wave-physical/int8/build.py) cuts each signed
8×8 product into two static logic cones. ABC checks the collapsed
multiplier against [signed RTL](../../../wave-array/rtl/int8/int8_mul.sv).
The two arrays use the same multiplier gates and the same cut.

* The baseline stores the 23 crossing bits per PE in flip-flops.
* The [P30-style](../../../wave-physical/surfing/single_rail/RESULTS.md)
  version carries each bit on one wire. It uses 23 internal pulse relays
  and 16 output relays per PE. FAST releases precharge, E samples D and
  the falling FAST edge returns X to zero. A product flip-flop samples
  the output two rising edges after operand launch. The accumulator,
  forwarding path and control registers use the ordinary clock.

One global set of offsets drives the four copies of each root through
separate ports. The layouts include the 44 local pulse buffers, 96
delay cells and product receivers in the surfing array. Both use the
same 67,039.296 µm² core, 6 fF output loads, 20 ps clock uncertainty,
50% duty and one extracted RC network per layout. Data and commands
change on falling edges. Cell area excludes taps and fillers.

## Routed results at 1.8 V and 25 °C

On these layouts, the single-rail array completes **11.4% more MACs/s**
at the fastest tested clocks. At equal throughput it uses **51.5% more
estimated power**. The registered array is the better choice when
energy or cell area matters more than this throughput difference.

| Full 2×2 array | Registered | Single rail | Change |
| --- | ---: | ---: | ---: |
| Cell area before fillers (µm²) | 26,734.39 | 28,272.12 | +5.75% |
| Main clock buffer load (pF) | 2.213 | 1.948 | −11.94% |
| Minimum period from timing estimates (ns) | 7.719 | 6.946 | −10.01% |
| Fastest passing period tested in VCS (ns) | 7.8 | 7.0 | −10.26% |
| Peak clock (MHz) | 128.21 | 142.86 | +11.43% |
| Peak MMAC/s | 512.82 | 571.43 | +11.43% |
| Million 2×16 by 16×2 products/s | 8.01 | 8.93 | +11.43% |
| Last term to valid output at peak (ns) | 39 | 35 | −10.26% |
| Estimated power at each peak (mW) | 8.42 | 13.95 | +65.53% |
| Energy at each peak (pJ/MAC) | 16.43 | 24.40 | +48.56% |
| Estimated power at 7.8 ns (mW) | 8.42 | 12.76 | +51.48% |
| Energy at 7.8 ns (pJ/MAC) | 16.43 | 24.88 | +51.48% |

Each peak uses the first 100 ps clock setting above that layout's
modeled minimum. The power comparison uses 512.82 million MACs/s on
both layouts. One MAC means one signed product added to one PE sum.

Replacing the 92 midpoint flip-flops saves 1,841.77 µm², but the
156 relays occupy 2,147.06 µm². Pulse buffers add another 330.32 µm²
and data delays add 960.92 µm². The remaining area difference comes
from clock trees, cell sizing and antenna repair.

The baseline uses 65.71 pJ per outer product. For single rail, OpenSTA
estimates 69.84 pJ, including switching at the relay outputs. Relay
charge adds 0.96 pJ and bias adds 28.74 pJ, for a total of 99.54 pJ.
The output bank stays active for 6,780 ps to hold its pulses through
the receiver edge. A zero draws bias current throughout that window.

## Why the dot product gains differ

The [P30 dot](../../../wave-physical/surfing/single_rail/RESULTS.md)
launches an independent sum of four unsigned 4-bit products every
1,220 ps and reads it 2,925.799 ps after launch. Three dots can be in
flight. The [tile projection](../pareto/README.md) counts four
copies of that block and excludes external registers and shared wiring.
The INT8 array includes the operand and product registers, skew and
alignment registers, and four 32-bit accumulators. Only the multipliers
use pulse relays. Each accumulator needs its previous sum on the next
clock, even if several products are in flight.

The longest register path runs from accumulator bit 1 to bit 30 in
both layouts, at PE (1,0) in the baseline and PE (0,0) in the surfing
array. Placement and routing change this path even with identical
accumulator RTL. The speed difference from one pair of layouts
doesn't isolate the effect of the pulse relays.

The baseline's two multiplier stages alone need at least 3,223 ps.
The [pulse scheduler](../../../wave-physical/int8/pulses.py) estimates
2,903 ps for the four multipliers together with their launch and
capture registers. Requiring E in the first bank to close before
the next operand can change at the launch Q raises the estimate to
3,340 ps. Both tested schedules include this extra restriction.
These are modeled multiplier bounds. The array must also meet the
accumulator timing.

| Period (ps) | Bank | FAST rise (ps) | FAST high (ps) | E rise (ps) | E high (ps) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 7,800 | Internal | 7,891 | 2,995 | 8,304 | 180 |
| 7,800 | Output | 10,020 | 6,780 | 10,419 | 180 |
| 7,000 | Internal | 7,091 | 2,995 | 7,504 | 180 |
| 7,000 | Output | 9,220 | 5,980 | 9,619 | 180 |

Times start at the PE's launch edge on the external clock. Each
schedule repeats once per period. For example, at 7,800 ps the next
clock edge comes before the first E pulse. Clock distribution and
clock-to-Q delay keep the original operands in place during E.
The scheduler includes the routed clock tree and checks the next
launch, reset, pulse widths, and both setup and hold at all 64
product D pins. It uses a 30 ps data guard and reserves another
200 ps on the adjustable timing intervals at these operating points.

## Evidence and limits

[OpenROAD](../../../wave-physical/int8/route.tcl) reported connected
supplies and no detailed routing or antenna violations for either array.
[OpenSTA](../../../wave-physical/int8/timing.py) checked the ordinary
paths, clock widths and electrical limits. At the typical cell corner
the pulse model extrapolates 88 of 156 relay loads beyond the isolated
probe's 5–15 fF range. The observed range is 1.925–21.664 fF.

The [CAE bench](../../../wave-array/tb/int8_tb.sv) checked 1,186
complete matrices in 272,166 cycles in both RTL and functional pulse
simulation. That includes reset in flight, bubbles, signed extremes,
10,000 consecutive random launches and wraparound. The
[formal check](../../../wave-array/formal/int8/check.ys) verifies valid
alignment and the signed sum recurrence at both RTL latencies.

The routed VCS tests used propagation delays from SDF with a digital
sample-and-clear model for each relay. All three runs matched the same
628 matrices of length 16. The [power calculation](../../../wave-physical/int8/power.py)
uses the middle 626 matrices, or 10,016 occupied periods, with input
seed `0x8c7d1253`. It checks each driven net's switching against
its extracted capacitance and VCS transition count. Liberty supplies
standard-cell internal and leakage estimates. The relay model adds
intrinsic charge and a 38 µA bias estimate while the dynamic node
waits for discharge. The pulse trees and main clock tree are included.
External input drivers, clock and pulse generators, and distribution
to the primary ports are excluded.

The [transistor check](../../../wave-physical/int8/transient.py) extracts
the multiplier at PE (1,1) from launch Q to product D. It retains
1,608 resistors and 1,846 coupling capacitors, grounds coupling to
outside nets and uses the receiver pin loads. It drives ideal ramps
with median launch and capture timing. At both 7.8 and 7.0 ns, ngspice
passed all eight signed pairs, including repeated products and both
signed extremes. The minimum read margin was 395 ps at each period.
This checks one extracted multiplier and its local pulse trees.

The results cover one TT layout per variant. Supply and temperature
variation, jitter, and a physical root generator that tracks the data
remain unverified.

## Reproduce the comparison

Run from `wave-lab`. With Python 3.10+, NetworkX and Yosys, run
`make int8-check` for the proofs and offline checks. The
[checker](compare.py) replays the saved timing constraints, signed
answers, per-pin activity, area and power tables from the
[archive](evidence.tar.xz). The [comparison](comparison.json) contains
the unrounded values. Extract the archive into an empty directory to
inspect `pipe/` and `surf/` for routed Verilog, DEF, SPEF, SDF and logs.
`fast/` reuses the surfing layout with the shorter period.

For a fresh run, configure the [OpenROAD environment](../../README.md#rebuild-the-arithmetic-experiment),
[CAE](../../README.md#run-vcs-on-cae), NumPy, SciPy and
[ngspice with KLU](../../../wave-physical/surfing/README.md).
Use `make int8-ppa` for the full-width accumulator or
`make int8-sliced-ppa` for the redesign. The [driver](rebuild.py) prints a fresh
`../wave-physical/build/int8_*/` directory. It writes the functional
pulse model to `../wave-array/build/int8/region.sv` for CAE and keeps
each run's sources and logs in its checkout's `build/vcs/run.*/`.
Read `report/comparison.json` in the new physical build for the result.
