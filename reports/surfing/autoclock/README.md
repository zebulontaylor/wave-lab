# Drive a surfing path from the measured clock decision

The [CAE traces](evidence/cae.json) show the [clock controller](../../../../wave-array/calibration/README.md)
choosing a preset from a [routed two-tap sensor](../../../../wave-physical/sensor/README.md).
The [external source model](source.sv.in) reads only the request and code.
It uses the same [period and duty table](../clocking/README.md) for all three
runs. The library selection determines which SDF VCS applies to the sensor.

| Sensor SDF | Rising / falling taps | Code | Period (ps) | High (ps) | Enabled words per burst |
| --- | --- | ---: | ---: | ---: | ---: |
| [TT](evidence/tt.events) | 01 / 10 | 2 | 1200 | 600 | 25 |
| [FF](evidence/ff.events) | 11 / 00 | 1 | 800 | 400 | 37 |
| [SS](evidence/ss.events) | 00 / 11 | 3 | 4800 | 2520 | 9 |

Each run starts, drains, repeats the measurement, restarts and drains again.
After the controller asserts `run`, the bench requests recalibration at the
first falling reference edge. The controller waits for the bridge's busy
acknowledgment before withdrawing `run`. This takes several 10 ns reference
cycles, so faster presets launch more words. The bridge supplies three
trailing clocks after each last enabled word.

The [checker](check.py) uses the actual sensor D-pin transitions, local
clock edges and registered readings to verify both decisions. It checks
every raw edge, including blocked clocks, and both bridge pins before and
after each rising edge. The controller and bridge use RTL. Their
[physical timing](../../../../wave-physical/clock/README.md) is separate.
The source models a lock delay of four reference periods plus 137 ps.
It supplies ideal periods and does not model a PLL.

## Connect the clock gate and arithmetic at SS

In the [SS transistor experiment](evidence/ss.json), all 18 enabled words
produced the expected low bit two capture edges later, including the
first word after restart. The gate passed 24 raw clocks across both
bursts, including six drain clocks, and blocked eight. The TT and FF
measurements cover the sensor and digital interface only.

| SS measurement | Worst case (ps) | Margin (ps) |
| --- | ---: | ---: |
| Clock high | 1876.590 | 69.590 |
| Clock low | 2859.079 | 797.079 |
| Clock slew | 614.949 | 35.051 |
| Receiver setup | 3093.748 | 2125.748 |
| Receiver hold | 1394.251 | 1245.251 |

[The SPICE adapter](transient.py) converts the verified raw edges and
bridge changes to ramps. It uses the [gate probe's](../clocking/burst.py)
30 ps raw edges, latest bridge arrival times and maximum slews. Transistor
models of the `dlclkp_4` latch and two logic cells drive the
[borrowed clock tree](../../../../wave-physical/surfing/sync/clock.json).
The [registered cone](../../../../wave-physical/surfing/sync/cone.py)
retains 64 launch and 40 capture flops. Eight transmitters and 36 gates
compute `sums[0]`. The other 39 capture inputs are grounded. Each spine
starts with `clkdlybuf4s25_1` and `clkbuf_4` and uses the uniform 0.95 µm
inverters. The three spines outside the first sum stop after three taps.

Both bursts share one transient. It retains the full active and drain
intervals and two blocked raw pulses on each side of them. The gap from
the last drain edge to the next first launch shrinks from 377.2 to
33.6 ns. This saves simulation time and excludes long-idle leakage behavior. The
[measurement](measure.py) requires the clock, data rails, assist pulses
and spine inputs to return below 10% of supply within three periods of
each final drain edge. Both bursts settled within 9.498 ns, before the
source released the clock.

The inputs change one fifth of a period before each raw launch edge.
The last input stays fixed during drain. Each enabled word must reach
the output register at its second subsequent local clock edge. Q must
settle by the earlier of 90% of a period after the gated root or 20 ps
before the next raw edge. The receiver clears only at initial startup.
The last useful low bit is 1 before the pause. The two restart fill edges
must retain 1, then the first new result must be 0.

The checks use the [registered timing budgets](../../../../wave-physical/surfing/sync/README.md#capture-checks)
at each local flop clock. Each high and low phase has its own error
allowance. The gate and clock leaves must deliver every pulse at 10%,
20%, 50%, 80% and 90% of supply. Every active data pair must emit a full
pulse of the expected polarity even for repeated values. The
`tx_before_prior_output` range measures how long the last input pulse
leads the previous result pulse at half supply. Only positive values
demonstrate that overlap. In the SS run, the previous result rose
1081.780 to 1147.458 ps before the last new transmitter pulse.
The `between_words` range shows a gap of 536.620 to 602.076 ps from
the last falling data rail across all 44 active pairs to the next first
transmitter rise within a burst. These measurements show no overlapping
data pulses at half supply. This experiment establishes the startup,
drain and restart behavior of the low-bit path. It provides no evidence
of a throughput gain or full-tile timing.

## Reproduce

From `wave-lab`, check the saved decisions and SS cone measurements
with Python 3.10+ and the sibling checkouts.

```sh
python3 -B reports/surfing/autoclock/archive.py
python3 -B -m unittest discover -s reports/surfing/autoclock
```

For a fresh run, use the [lab CAE setup](../../../README.md#run-vcs-on-cae)
and an existing [sensor export](../../../../wave-physical/sensor/README.md#rebuild-or-replay)
matching the recorded hashes. Replace `monitor1` with the matching build
name and use a fresh trial name in place of `probe`.

```sh
suite=reports/surfing/autoclock
python3 -B "$suite/stage.py" probe ../wave-physical/build/sensor/monitor1/gate
./scripts/cae.sh wave-autoclock probe
```

Look for three `PASS autoclock_tb` markers and a checked startup and restart
for each setting. Replace `run.EXAMPLE` below with the printed run directory.
Use ngspice with KLU and the [pinned HD models](../../../../wave-physical/surfing/reference/hd.py).
The first command fetches missing models and writes the deck, log and raw
samples to a new directory. The second writes `results.json` with timing
margins and returns nonzero on a failed check.

```sh
logs=build/vcs/run.EXAMPLE
out=build/autoclock/ss_probe
nice -n 8 python3 -B "$suite/transient.py" ss "$logs" "$out"
python3 -B "$suite/measure.py" ss "$logs" "$out"
```

To build a separate archive from the same run, use a fresh directory.

```sh
python3 -B "$suite/archive.py" --capture "$logs" --cone ss "$out" --evidence build/autoclock/local
```

The offline replay verifies the digital trace, regenerates the circuit
and checks recorded arrival order, arithmetic and margins. Rechecking
individual analog samples requires the original raw waveform or a fresh
simulation.
