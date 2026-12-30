# INT8 array with registered carries

The [2×2 array](../../../../wave-array/rtl/int8/README.md) accepts
one outer product on every edge, including across matrix boundaries.
It accumulates four signed INT8 products into independent 32-bit sums.
Splitting the additions across eight clocks makes the multipliers
the slowest part of both layouts.

## Routed results on SKY130 HD

Single rail delivers **10% more MACs per second** and **5.5% more
MACs per second per unit of cell area**. At the same throughput it
uses **20% more estimated power**. The registered multiplier is more
energy efficient at both measured operating points.

| Full 2×2 array | Registered | Single rail | Change |
| --- | ---: | ---: | ---: |
| Cell area before fillers (µm²) | 37,965.16 | 39,577.96 | +4.25% |
| Main clock buffer load (pF) | 3.814 | 3.615 | −5.23% |
| Minimum period from timing estimates (ns) | 3.270 | 2.901 | −11.28% |
| Fastest passing period tested in VCS (ns) | 3.3 | 3.0 | −9.09% |
| Peak clock (MHz) | 303.03 | 333.33 | +10.00% |
| Peak GMAC/s | 1.212 | 1.333 | +10.00% |
| Million 2×16 by 16×2 products/s | 18.94 | 20.83 | +10.00% |
| Last input to valid output at peak (ns) | 39.6 | 36.0 | −9.09% |
| Estimated power at 3.3 ns (mW) | 30.49 | 36.59 | +20.03% |
| Energy at 3.3 ns (pJ/MAC) | 25.15 | 30.19 | +20.03% |
| Estimated power at each peak (mW) | 30.49 | 39.69 | +30.18% |
| Energy at each peak (pJ/MAC) | 25.15 | 29.77 | +18.35% |

Each peak uses the first 100 ps grid point above the modeled minimum.
One MAC is a signed multiplication and accumulation in one PE.
The steady rate is four MACs per period. At K = 16 the first matrix
takes 27 periods from its first term, then one completes every 16.

Compared with the original single-rail array at 7.0 ns, the redesign
delivers 2.33× the throughput at 40.0% more cell area. The extra
registers carry product bits forward and align the eight digits of
each sum. The faster clock nearly offsets the longer pipeline for
latency from the final term, which changes from 35 to 36 ns.

## Where the throughput comes from

In the [original array](../README.md), each processing element (PE)
propagates carry through a 32-bit sum in one clock. The next update
needs that sum. The longest path took 6.946 ns on the surfing layout
even though its multipliers could accept new operands much sooner.

The [new accumulator](../../../../wave-array/rtl/int8/int8_sliced.sv)
stores eight 4-bit digits and registers the carry between neighboring
digits. Each digit adds the matching part of the next product while its
carry advances to the next digit. For example, on the second update,
digit 0 processes term 1 and digit 1 processes term 0. Each digit
still updates every cycle. The product, first marker and partial
result all have matching delays. A bubble adds zero, so outstanding
carries keep moving. All four binary sums appear together twelve
clocks after the final input. The original latency was five clocks.

Both new variants use this accumulator, the same nearest-neighbor
operand forwarding and the same signed multiplier logic. The registered
multiplier must finish its first stage at a fixed midpoint edge. Its
slowest path ends at `pe3_l0_25/D` and requires 3.270 ns. In the
single-rail multiplier, 23 internal and 16 output relays per PE
let the two stages share the time to the product register. The
ordinary clock paths require 2.395 ns and the two-bank pulse schedule
requires 2.901 ns. The multiplier now determines the clock in both
layouts. Placement and routing still vary between the two layouts.

## Area and energy costs

The single-rail multiplier replaces 92 midpoint flip-flops across
the array with 92 internal and 64 output relays. Both versions keep
64 product registers. The removed flip-flops save 1,841.77 µm².
The relays occupy 2,147.06 µm², the 44 pulse buffers 330.32 µm² and
the 96 delay cells 960.92 µm². The remaining difference comes from
the main clock tree and other logic.

At 3.3 ns the registered layout uses 100.60 pJ per four-MAC update.
The single-rail estimate is 120.75 pJ, including 14.84 pJ of relay
bias and 0.96 pJ of intrinsic charge. At 3.0 ns the shorter pulses
reduce bias to 13.16 pJ. The [power calculation](../../../../wave-physical/int8/power.py)
uses observed transitions and duty cycles over 10,016 occupied clocks,
OpenSTA cell and net estimates, and a 38 µA relay bias model.
The [original comparison](../README.md#evidence-and-limits) describes
the input stream and power accounting.

## Pulse schedule

All four PEs share the following offsets, measured from the external
operand launch edge. The [scheduler](../../../../wave-physical/int8/pulses.py)
checks the propagated clock, local pulse trees and the data at each
relay and product receiver. The pulses repeat every period. A new
operand can start propagating through the first stage while the
preceding product is still in the second.

| Period (ps) | Bank | FAST rise (ps) | FAST high (ps) | E rise (ps) | E high (ps) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 3,300 | Internal | 4,341 | 2,838 | 4,696 | 180 |
| 3,300 | Output | 6,452 | 1,349 | 6,780 | 180 |
| 3,000 | Internal | 3,966 | 2,613 | 4,246 | 180 |
| 3,000 | Output | 6,002 | 1,124 | 6,255 | 180 |

At 3,000 ps, the second E pulse starts 255 ps after the external
capture edge. Clock distribution delays that edge to the receiving
registers. The earliest possible data change at each relay D pin
bounds the hold check. Both schedules rely on the minimum logic
delay between operand Q and relay D. Closing the first E pulse before
any launch Q can change would instead require a 3,437 ps period.
The scheduler includes a 30 ps data guard, 20 ps clock uncertainty
and an additional 61 ps at 3,000 ps or 136 ps at 3,300 ps on the
adjustable intervals.

## Verification and limits

This comparison uses one extracted SKY130 HD layout per design at
1.8 V and 25 °C. The core is 98,707.168 µm² for each layout. OpenROAD
reported connected supplies and zero detailed routing and antenna
violations. The relay timing model extrapolates 98 of the 156 output
loads beyond the probe's 5–15 fF range. Actual loads span 2.093–19.951 fF.
The layouts include the local pulse and clock trees. Input drivers,
external waveform generation and distribution to the primary ports
are outside the comparison. These results cover the typical corner only.

The [formal checks](../../../../wave-array/formal/int8/sliced.ys)
prove the signed recurrence modulo 2³² within each accumulator and
across all four aligned output lanes. They also check reset and
completion timing. The multiplier proof checks all 65,536 operand pairs.
CAE VCS checked 1,186 matrices in 272,180 cycles in each of the RTL
and mapped functional tests, including consecutive one-term matrices,
bubbles, reset in flight and overflow.

With routed SDF delays, the registered array passed at 3.3 ns and
the single-rail array passed at both 3.3 and 3.0 ns. Each run checked
628 complete matrices with K = 16. The gate model samples D on E
and clears X when FAST falls. All unconnected outputs reported by
VCS belong to dummy clock loads.

The [ngspice check](../../../../wave-physical/int8/transient.py)
tested the extracted multiplier and local pulse trees of PE (1,1)
with ideal boundary ramps and the product register loads. All eight
signed operand pairs passed at both periods. The smallest fixed-read
margin was 253 ps at 3.0 ns and 328 ps at 3.3 ns. This check uses
median clock timing for one PE. The full array uses the per-pin
timing model and gate simulation.

## Reproduce the results

From `wave-lab`, run `make int8-check` to prove the RTL and recompute
both comparisons. The [archive](evidence.tar.xz) contains the RTL,
mapped multipliers, routed layouts, extracted wiring, pulse schedules,
SDF, activity and power reports, and transistor test results. See
[comparison.json](comparison.json) for unrounded values. With the
[physical tools and CAE environment](../README.md#reproduce-the-comparison),
run `make int8-sliced-ppa` for a fresh matched pair of layouts.
