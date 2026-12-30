# Signed INT8 systolic array with 24-bit sums

The [two-lane array](../../../../wave-array/rtl/int8/int8_pair.sv)
accepted **one new outer product every 1.6 ns** across two independent
matrix streams. Each lane ran at 3.2 ns. The gate test also passed at
1.5 ns between launches with each lane running at 3.0 ns. Each launch
does four signed multiply-accumulates. At the 1.6 ns target that gives
2.50 GMAC/s, or 39.06 million 2×16 by 16×2 matrix products per second.

A [single lane](../../../../wave-array/rtl/int8/int8_array.sv)
requires 2.918 ns in the extracted timing model. The fastest passing
setting on the 100 ps test grid was 3.0 ns. The 1.6 ns single-lane
schedule failed timing analysis before gate simulation.

## Power, performance and area

At the fastest tested settings, the single-rail array sustains
**13.3% more MACs/s** than the registered design for **3.38% more
cell area**. At the same 3.4 ns lane clock, single rail uses
**15.7% more estimated power**. The registered pair needs at least
1.665 ns between aggregate launches under the timing model, so it
misses the 1.6 ns target.

| Design | Lanes | Launch interval (ns) | GMAC/s | Cell area (µm²) | Estimated mW | pJ/MAC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Registered | 1 | 3.40 | 1.176 | 43,114 | 35.03 | 29.78 |
| Single rail, same rate | 1 | 3.40 | 1.176 | 44,573 | 40.53 | 34.45 |
| Single rail, peak | 1 | 3.00 | 1.333 | 44,573 | 45.17 | 33.88 |
| Registered | 2 | 1.70 | 2.353 | 86,228 | 70.06 | 29.78 |
| Single rail, same rate | 2 | 1.70 | 2.353 | 89,145 | 81.06 | 34.45 |
| **Single rail, target** | **2** | **1.60** | **2.500** | **89,145** | **85.39** | **34.16** |
| Single rail, peak | 2 | 1.50 | 2.667 | 89,145 | 90.33 | 33.88 |

Each paired run uses two instances of the same routed layout with
separate ports and independent state. Paired area and power are
twice the single-lane cell area and power at that clock. The totals
include both local clock trees and both sets of pulse buffers. They
exclude external clock and pulse generation, source drivers and
wiring to and from the ports. No common top-level layout, stream
distributor or output multiplexer was measured.

The [power model](../../../../wave-physical/int8/power.py) uses
per-pin VCS activity over 10,016 occupied periods and OpenSTA
internal, switching and leakage estimates. At 3.4 ns the registered
layout uses 119.11 pJ per four-MAC update and the single-rail layout
uses 137.80 pJ. Relay bias accounts for 15.47 pJ of the 18.69 pJ
difference under the 38 µA model. At 3.2 ns the shorter pulses
reduce bias to 14.31 pJ. The model counts relay output switching once.

The 24-bit version uses more cell area than the [32-bit design with
four-bit digits](../sliced/README.md). Narrowing each digit from four
bits to two increases the number of stages. The product and result
alignment registers outweigh the eight bits removed from each sum.

## What moves each clock

The four PEs form a 2×2 array in each lane. A moves east and B moves
south. Each PE holds the bytes in two 8-bit registers. These registers
drive both the local multiplier and the next hop. The second row of A
and second column of B start one lane clock late. Inputs accepted on
edge n meet at PE (r,c) on edge n+r+c.

Each product takes two clocks from its registered inputs to the
product register. The baseline uses 23 midpoint flip-flops per PE.
The single-rail version uses 23 internal and 16 output relays.
Successive products overlap in both versions. Surfing lets the first
and second logic stages share the time before capture without a fixed
midpoint clock edge.

Each PE accumulates locally. The [24-bit accumulator](../../../../wave-array/rtl/int8/int8_fast.sv)
registers the carry after every two bits. One staging edge masks invalid
product bits before addition. Each digit receives its part of the
product and the previous digit's carry together. The first marker
clears the prior digit value, and a bubble adds zero. Lower digits and
earlier PEs delay their outputs so all four signed sums appear together
17 lane clocks after the last input. Consecutive matrices need no gap.
At 3.2 ns per lane, the last term reaches the output in 54.4 ns.

Each lane accepts a separate matrix stream. Lane 1's clock and
pulse roots follow lane 0 by half a lane period. For K = 16 the
two results arrive on adjacent aggregate slots every 32 slots.
The lanes share no partial sums. Spreading alternate terms of the
same matrix across them would require another addition.

## What sets the launch interval

The [previous layout](../sliced/README.md) put four majority gates
in the carry path. The new two-bit path takes 1.454 ns, including
464 ps of clock-to-Q, 101 ps to mask the old value, 780 ps through
two majority gates and about 109 ps of setup, skew and uncertainty.
The falling-edge input contract also requires 2.118 ns on the
single-rail layout for input hold. Changing the input phase alone
cannot meet 1.6 ns.

FAST releases precharge in a bank, E samples the data, and the
falling FAST edge clears the outputs. The first bank must keep its
output stable until the second bank has evaluated. Summing the
following constraints cancels the adjustable pulse offsets and
gives the shortest possible time between successive launches under
the shared schedule.

| Constraint on the 24-bit layout | Time (ps) |
| --- | ---: |
| Prepare the internal bank before E | 215 |
| Propagate through the internal relays and remaining logic to output-bank setup | 1,996 |
| Hold the internal outputs through the output-bank sample | 275 |
| Clear and prepare for the next word | 304 |
| **Minimum interval before receiver constraints** | **2,790** |

The [timing check](../../../../wave-physical/int8/overlap.py)
also allows an independently adjustable capture time. The 2,790 ps
bound still applies. Sampling at n+1 needs 5,836 ps. Sampling at n+2
needs 2,918 ps. Sampling at n+3 or n+4 cannot satisfy all the hold
and reset constraints for any positive period. A later read cannot
recover a word that has already been cleared. These bounds describe
this two-bank layout, 180 ps E pulses and shared control offsets.

| Lane period (ps) | Bank | FAST rise (ps) | FAST high (ps) | E rise (ps) |
| ---: | --- | ---: | ---: | ---: |
| 3,400 | Internal | 4,449 | 2,942 | 4,816 |
| 3,400 | Output | 6,599 | 1,414 | 6,964 |
| 3,200 | Internal | 4,216 | 2,792 | 4,533 |
| 3,200 | Output | 6,316 | 1,247 | 6,631 |
| 3,000 | Internal | 3,966 | 2,642 | 4,233 |
| 3,000 | Output | 6,016 | 1,097 | 6,281 |

Offsets start at the external lane launch edge and repeat every
lane period. The scheduler uses the propagated clock at each
product register, a 30 ps data guard and 20 ps clock uncertainty.
The three schedules reserve another 152, 102 and 52 ps respectively
on the adjustable intervals.

## Checks and scope

Both 2×2 layouts use SKY130 HD at 1.8 V and 25 °C with a 112,345.248 µm²
core per lane. Both had connected supplies and zero detailed routing
or antenna violations. The [scheduler](../../../../wave-physical/int8/pulses.py)
uses a relay model characterized at 5–15 fF. The 156 routed loads
range from 1.997 to 18.014 fF, with 90 requiring extrapolation.
Other process corners, jitter and physical phase generators remain
unverified.

The [formal checks](../../../../wave-array/formal/int8/fast.ys) cover
the signed 24-bit recurrence, forwarding, output alignment and reset.
The multiplier proof covers all 65,536 signed pairs. The RTL and
functional pulse regressions each passed 1,190 matrices in 12,619
cycles, including the first positive and negative overflow boundaries.

CAE VCS ran four single-lane and four paired SDF tests. Each lane
processed 628 K = 16 matrices per test. The pair bench rotates the
second stream by one matrix and checks both the data and the time
of every launch and read. The gate model samples relay D on E and
clears X when FAST falls. Each routed copy uses its own SDF annotation.

The [ngspice test](../../../../wave-physical/int8/transient.py)
includes the extracted multiplier of PE (1,1), its local pulse
trees and receiver pin loads. It uses ideal boundary ramps and
median launch and capture timing. All eight signed operand pairs
passed at 3.0, 3.2 and 3.4 ns per lane. The minimum fixed-read
margins were 232, 282 and 341 ps respectively. Only this PE's
multiplier received a transistor-level check.

## Reproduce the results

Run `make int8-check` from `wave-lab` for the proofs, scheduler tests
and offline replay of all three comparisons. The
[comparison](comparison.json) contains unrounded values and the
timing constraints that rule out a 1.6 ns single lane. The
[archive](evidence.tar.xz) includes the RTL, routed Verilog, DEF,
SPEF, SDF, static timing, switching activity, power reports and
gate logs. The [checker](../compare.py) reconstructs both instances
from the verified single-lane netlist and checks the two SDF scopes,
all 20,096 launch times and all 1,256 paired results per run.

With the [OpenROAD, CAE and ngspice environment](../README.md#reproduce-the-comparison)
configured, run `make int8-fast-ppa` to build new layouts and repeat
the one-lane and two-lane tests. The [driver](../rebuild.py) prints
the path to the new report.
