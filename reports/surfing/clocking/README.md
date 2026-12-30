# Clock selection for the registered 2×2 tile

The [routed sensor](../../../../wave-physical/sensor/README.md) and
[controller](../../../../wave-array/calibration/README.md) can distinguish
the three tested library conditions using a 10 ns reference. The
[registered tile](../../../../wave-physical/surfing/sync/README.md) has a
separate clock input. The periods below are candidates for an external
source. The arithmetic transients drive the root directly. Adding a gate
changes the waveform, enough to miss the SS high-width requirement in
the isolated test below.

| Library | Rising / falling taps | Code | Period (ps) | Reference range at ±5% (ps) | Reference margin (ps) |
| --- | --- | ---: | ---: | ---: | ---: |
| TT | 01 / 10 | 2 | 1200 | 6234–11192 | 1177 |
| FF | 11 / 00 | 1 | 800 | 8441 and above | 1544 |
| SS | 00 / 11 | 3 | 4800 | 9350–10425 | 1640 |

The [selector](screen.py) builds the candidate table from the gate
measurements. For codes 1, 2 and 3 the required high times are 400, 600
and 2520 ps, respectively. Code 3 needs independent duty control.
The [50% divider model](../../../../wave-eda/calibration/README.md)
cannot supply it.

The ranges preserve both tap capture indices on the
[joint route](../../../../wave-physical/sensor/integrated.json).
Margins include 20 ps uncertainty and a 9985–10015 ps reference.
The controller waits eight reference clocks per probe phase, checks
both polarities and verifies that both taps settle. Only the code and
request drive the external preset selection. Code zero inhibits startup.
The [saved CAE runs](../../calibration/tile_cm3100/ocv/measured.json)
exercise the readings at startup and restart with **static arithmetic**
and other clock periods.

## Why the gate matters

The [bench](../../../../wave-physical/closedloop/source.sv.in) samples
`launch_enable || !drained` at the raw falling edge. Subtracting the
later [bridge output](../../../../wave-physical/clock/results.json)
at ±5% and 20 ps uncertainty from the shortest high phase leaves
negative time even before the external logic. A latch transparent
while the clock is low can wait until the next rising edge.

| 50% duty | Falling-edge budget (ps) | Latch setup / hold slack (ps) | Gated root slew (ps) | Leaf high / low slack (ps) |
| --- | ---: | ---: | ---: | ---: |
| TT | −153 | 115 / 762 | 55–103 | 121.65 / 192.60 |
| FF | −110 | 100 / 487 | 40–73 | 82.64 / 120.14 |
| SS | −166 | 802 / 2509 | 143–431 | **−68.49** / 937.09 |

Extending the SS high phase by 120 ps at fixed period (52.5% duty)
raises the minimum leaf high time from 1738.51 to 1862.23 ps. The
guarded minimum is 1807 ps. This leaves **55.23 ps high and 815.43 ps
low**, with the same 802 ps setup slack. The slowest 20–80% slew is
647.64 ps, close to the 650 ps endpoint of the Liberty screen. The
falling-edge interface would still miss its deadline by 46 ps.

[OpenSTA](gate.tcl) checks the extracted bridge with a proposed
`inv_1`, `a21oi_1` and `dlclkp_4`. The enable is
`!(rst || (!launch_enable && drained))`. The [probe](probe.py) adds
15 Ω stubs at the ports and 1 fF, 15 Ω per internal net. Output loads
are 3 fF on the bridge and 39 fF on the gate. Checks use ±5% early/late
timing derates, 20 ps uncertainty and periods shortened by 5 ps plus
1000 ppm rounded up. OpenSTA reports both widths on the five bridge
flops. For the gate input it omits the low-width row. Interpolating
the Liberty constraint over an assumed 10–20 ps raw slew gives
minimum low widths of 150 / 155 / 506 ps at TT / FF / SS. The
transistor test checks the output separately.

The three proposed cells total 30.03 µm² in HD Liberty. Adding the
separately routed joint monitor (1289 µm²) and bridge (164 µm²) gives
about 1483 µm² before any new buffers, interconnect, source or tile.

The [transistor test](burst.py) drives one eight-pulse burst at nominal
period per setting. It models bridge outputs as linear ramps with the
latest OpenSTA arrivals and largest reported slews. The raw input has
30 ps ramps (18 ps at 20–80%). The gate drives 35.7554 fF and the root
buffer of the [borrowed tree](../../../../wave-physical/surfing/sync/clock.json).
This test includes all nine buffers and six dummy loads and approximates
104 register and four spine input loads with Liberty pin capacitance.
Two 360 nm pass devices in the latch use the normal NFET bin as in the
[HD register model](../../../../wave-physical/surfing/reference/hd.py).
The [measurements](gate.json) count edges at 10%, 20%, 50%, 80% and 90%
of supply. Width margins at 50% reserve the
[Liberty minima](../../../../wave-physical/surfing/sync/limits.json),
20 ps and the half-period error allowance. This separate test includes
neither a routed gate nor the arithmetic. It does not inject jitter.

### Check the SS trim with transistor loads

The [loaded SS burst](flops.json) replaces the leaf capacitors with the
[clock probe's](../../../../wave-physical/surfing/sync/probe.py) 104 HD
flip-flops, 6 fF on each Q and four spine drivers with one loaded tap
each. At 4800 ps with 2520 ps high, all eight pulses reached all eight
clock leaves and four spine inputs. Leaf slews spanned 174.80–615.69 ps.
Minimum high and low times were 1876.57 and 2859.01 ps, leaving
**69.57 and 797.01 ps** after the width budgets.

A common D input goes high for the second gated edge only. All 832
samples of Q were in the expected 10% or 90% voltage band at the
following raw rising edge. This checks one data transition in each
direction under clock load. The full arithmetic and assist chain still
need a connected run with this gated waveform.

## Start, drain and recalibrate

Reset both clock domains with raw clocks running. Hold the arithmetic
clock low and clear the receiver before the first pulse. After a valid
request, wait for source lock and the synchronized run signal. Preload
the first input. The first two outputs are fill cycles. Edge `n+2`
captures launch `n`, readable by the following edge under the bridge
contract. The steady-state rate excludes startup and drain.
The three eight-cycle probe phases alone cost 240 ns at nominal
reference, before lock and synchronization.

On recalibration, stop accepting new words when launch enable drops,
hold the last input and keep the raw source locked. The bridge admits
three trailing pulses through last-result readout. With five inputs
this gives the same eight clock pulses as the registered fixture's
five inputs, one checked repeat and two drain clocks. Even invalid
clocks send physical pulses down the chain. Verify the tail has cleared
before resetting or retuning. The bridge tracks pending data only.
Loss of lock invalidates the burst and requires reset.

## Limits of calibration

Scaling only the standalone sensor's early and late arrivals while
holding setup and hold fixed preserves the original capture indices
for approximately −15.4/+68.0% at TT and −9.1/+11.9% at SS. These are
sensitivities of the probe. They provide no tile variation bound. At 83% of
the original TT sensor delay both taps can read fast on both probes.
A TT tile that did not track the sensor would then get the FF period.
A slower setting can also let a later word overwrite a result before
capture. The sensor cannot observe local assist alignment, narrow pulses
or a missing rail. For example, the separate
[capacitive chain experiment](../../../../wave-physical/surfing/pulses/README.md)
measured transmitter peaks of 88.8% and 83.9% of supply at TT and FF
on the faster spine. The [variation tests](../../../../wave-eda/surfing/variation/README.md#check-capture-placement)
also show how changing pulse spacing affects capture on a different
schedule. Neither experiment gives a safe frequency for a new load.
Verify startup, pulse survival and capture together with the target
clock route, placement and extracted parasitics.

## Reproduce

From `wave-lab`, check the archived readings and gate measurements.
Expect three candidates and a rejection at the untrimmed SS setting.

```sh
python3 -B reports/surfing/clocking/screen.py
python3 -B -m unittest discover -s reports/surfing/clocking
```

To repeat the gate experiment, use the original extracted
[bridge build](../../../../wave-physical/clock/README.md), OpenSTA,
ngspice and the [HD library environment](../../../README.md).
The tool checks netlist, SPEF and Liberty hashes, downloads pinned
SKY130 cell models and writes decks, waveforms and logs under a fresh
directory. Set `BRIDGE` to the route directory containing `routed.v`
and `routed.spef`. Only the SPEF `*DATE` timestamp may differ on a
fresh extraction.

```sh
mkdir -p build
python3 -B reports/surfing/clocking/probe.py "$BRIDGE" build/gate-probe \
    --periods 1200 800 4800 > build/gate.json
cmp build/gate.json reports/surfing/clocking/gate.json
nice -n 10 python3 -B reports/surfing/clocking/probe.py "$BRIDGE" build/gate-flops \
    --periods 1200 800 4800 --ss-flops > build/flops.json
cmp build/flops.json reports/surfing/clocking/flops.json
```
