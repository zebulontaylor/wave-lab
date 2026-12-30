# Does the clock selector work between calibration points?

**The original controller can start the tile at an unsafe period.**
At SS (slow cells), −40 °C and 1.60 V both probes passed. The tile ran
at 3200 ps. [VCS](../../../../wave-physical/pvt/gate/README.md) found an
unknown first result. Repeating the stream with checks starting at
launch 8 found [`0xc030010110` instead of zero](../../../../wave-physical/pvt/gate/results.json).

**The four-tap design passed all 14 Liberty points used to fit the table**
in VCS (1.40–1.95 V). [Withholding FF 1.65 V](../../../../wave-eda/calibration/gaps/README.md)
gave an unsafe request there. Even at a fitted point, SS 1.44 V,
[ngspice](../../../../wave-physical/pvt/cellrc/four.csv) gave a sensor
reading that would select too long a period if repeated. The tests
establish no continuous operating range.

## Why the original reading fails

At TT (typical cells, 25 °C, 1.80 V), the [two taps](../../../../wave-physical/pvt/taps/README.md)
rise at 3.68 and 11.84 ns. At SS 1.60 V they rise at 7.24 and 23.18 ns.
Only the near tap changes within 10 ns. Both points read `01` rising
and `10` falling, but TT permits 2900–3600 ps and SS 6300–7200 ps on the
[guarded grid](../../../../wave-physical/pvt/datapath/README.md).
Manually setting 6800 ps fixed SS but would let the next word overwrite
the result at TT. Even a perfect sensor needs [eight periods](../../../../wave-eda/calibration/pvt/results.json)
to cover this tile at all 14 points.

The original table used TT, FF (fast cells) at 1.95 V and SS at 1.40 V.
At −40 °C **only FF 1.56 V meets static timing among six new points**.
Two pass VCS, including FF 1.65 V with a 57 ps guarded hold
violation. Five more points at 100 °C extend beyond the original
temperature range. Two pass both checks.

## Four taps and nine presets

The [controller](../../../../wave-array/calibration/pvt/README.md) counts
reference cycles to each [tap's](../../../../wave-physical/pvt/monitor/README.md)
first capture. Two rising and two falling probes must agree. TT gives
`1122` and SS 1.60 V gives `2233`. The request comes on reference edge
69 after reset. The period stays fixed until the tile drains.

All three designs share a sensor and controller. Each uses its own clock
table. [VCS](../../../../wave-physical/pvt/closedloop/README.md) checks
10,000 consecutive launches and four after restart per point. The last
two columns apply [static stress](../../../../wave-eda/variation/pvt/README.md)
with 20 ps extra clock skew and fixed readings.

| Design | TT (ps) | SS 1.60 V at −40 °C (ps) | Worst data delay tolerance | Points passing at ±5% |
| --- | ---: | ---: | ---: | ---: |
| [Compact tile](../../../../wave-physical/pvt/closedloop/results.json) | 3000 | 6700 | ±3.9116% | 8/14 |
| [Delayed-launch tile](../../../../wave-physical/pvt/closedloop/tile_r3.json) | 3000 | 6700 | ±3.4242% | 12/14 |
| [Binary dot product](../../../../wave-physical/pvt/closedloop/binary_dot.json) | 2800 | 6000 | ±2.9021% | 9/14 |

The routed controller matched RTL at all 14 points on the
[compact](../../../../wave-physical/pvt/closedloop/routed_tile_cm3100.json)
and [delayed-launch](../../../../wave-physical/pvt/closedloop/routed_tile_r3.json)
tiles. At SS −40 °C, 1.28 and 1.35 V, the RTL blocks startup but the
[routed controller misses setup](../../../../wave-physical/pvt/control/README.md).
At 1.28 V the compact tile run timed out without a request or fault.
Keep the source disabled independently outside the tested range.

The [longer chain](../../../../wave-eda/calibration/pvt/tap4.json)
tolerates ±1.0955% sensor delay change versus ±0.2148% for the selected
chain. It merges two SS readings, cutting compact tile data tolerance to
±1.3432%. At SS 1.44 V, [reducing only the selected sensor's delay by
1.784%](../../../../wave-eda/calibration/pvt/README.md#how-a-valid-reading-can-select-an-unsafe-period)
changes `3345` to `3344` on every probe. The request falls to 9300 ps
against a 10000 ps minimum.

## What happens between samples?

At −40 °C four voltages have measured neighbors on both sides. Refitting
without each one in turn gives two passes, one hold failure (FF 1.65 V)
and one missing entry (SS 1.44 V).

[Interpolating sensor and tile bounds](../../../../wave-eda/calibration/gaps/README.md#two-modeled-counterexamples)
between FF 1.95 and 1.76 V yields `1111` with 103 ps of sensor margin,
yet the 2100 ps preset misses setup by 63 ps. Between SS 1.60 and
1.44 V a modeled `2333` blocks startup. The model assigns no voltage
to either delay.

At [two supplies with no Liberty file](../../../../wave-physical/pvt/cellrc/intermediate.csv),
ngspice tested one rising and falling probe pair on the nine-code
sensor at −40 °C. SS 1.52 V gave `3334` both ways. FF 1.85 V gave `1111`
rising and `1112` falling. Each pair excludes every entry.

At [SS 1.44 V](../../../../wave-physical/pvt/cellrc/README.md#compare-four-tap-readings-with-the-preset-tables)
the extracted transistor model gave `3445` both ways, where Liberty
predicts `3345`. A second identical pair would select code 9. Its
12400 ps compact tile and 11300 ps binary periods exceed the respective
Liberty limits of 11400 and 10100 ps. This compares a sensor simulation
with static timing. Neither datapath ran in this ngspice test.

## Other ways to track delay

The [mixed delay chains](../../../../wave-eda/calibration/pvt/MIXED.md)
distinguish 11 readings and tolerate ±0.6265% sensor delay change.
At the 14 sampled points both tiles meet the [static ±5% data and
launch-clock stress](../../../../wave-eda/variation/pvt/README.md#keep-the-10-ns-reference)
with 20 ps extra skew. The binary table targets nominal delay only.
The [routed delayed-launch tile](../../../../wave-physical/pvt/closedloop/mixed4r/tile_r3_fastest.json)
passed all 14 points in VCS with the shortest qualifying presets and
nominal SDF delays. Initial validation exited 1 because a rounded
timing limit missed by 2 fs. [Exact replay](../../../../wave-physical/pvt/closedloop/README.md#reproduce-the-runs)
summed 92 SDF arcs and matched the observed 8,915,002 fs.

A [routed ring oscillator](../../../../wave-physical/pvt/replica/README.md)
fits 10 of 14 library points. Two ngspice bursts pass where the library
model predicts a miss.

## Check the evidence

Run `make pvt-check` from `wave-lab` with Python 3.10+ and the sibling
checkouts. The [offline checker](check_pvt.py) matches library and SDF
hashes, checks the 100 ps grid and reproduces the counterexamples. For the
[viewer](../../../traceview/pvt/README.md), run `make pvt-view` and open
`build/pvt.html`.

The [16 SKY130 HD libraries](../../../../wave-physical/pvt/lib/README.md)
sample three process models. The gate tests use fixed SDFs, one extracted
wiring model per layout and a modeled clock source.
They do not measure drift during operation or manufacturing yield.
