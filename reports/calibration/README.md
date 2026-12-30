# Automatic clock selection for a 2×2 tile

[**`tile_cm3100`**](tile_cm3100/measured.json) ran 10,000 consecutive
2×2 products at each corner, stopped, recalibrated and passed four more
products. It uses 40.9% less tile area than the first working three-corner
wave. Including its separate calibration blocks brings the saving to 38.1%.
A conventional pipeline through the same compact logic remains smaller.

Each closed-loop run uses one routed tile, one routed delay sensor and one
table for all three SKY130 HD libraries. The VCS corner selects the two SDF
files. The clock source receives a two-bit request from the controller.
There is no period argument. The three settings cover three characterized
operating points. A two-cycle wave has no common period across them.

The [three-wave compact tile](three/) uses the same sensor and controller
with a longer drain. It ran at 2300, 1500 and 9000 ps in TT, FF and SS.
Its three-cycle windows close under the ±5% delay screen.

## Compare the layouts

Periods are in ps. Each tile accepts 64 operand bits per clock and returns
four 10-bit dot products two clocks later. Both reference pipelines use the
fastest legal preset on the same 100 ps grid. The waves use the preset with
the most remaining period margin. All areas count the tile alone.
Routed areas include the clock tree and exclude filler cells. See [all route and proof records](results.json).

| Implementation | Delay cells | Mapped µm² | Routed µm² | TT | FF | SS | Evidence |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| [Original low-sum cut](../arithmetic/tiled_pipe.json) | 0 | 13,278 | 13,661 | 4000 | 2400 | 18300 | STA |
| [Matched 15-bit cut](compact_cut15/fixed.json) | 0 | 10,135 | 10,453 | 3000 | 1900 | 12800 | Preset VCS |
| [Compact wave, `tile_cm3100`](tile_cm3100/table.json) | 288 | 11,896 | 12,075 | 3200 | 2100 | 12400 | Closed loop |
| [Faster wave, `tile_cm2700`](tile_cm2700/table.json) | 300 | 12,017 | 12,271 | 2800 | 1800 | 10700 | Closed loop |
| [Shared delay branches](tile_area52/fixed.json) | 208 | 11,096 | 11,292 | 2900 | 1900 | 11100 | Preset VCS |
| [Delayed launch clock](tile_cskew1/measured.json) | 170 | 10,366 | 10,671 | 4000 | 2500 | 15300 | Closed loop |
| [Compact wave with larger margins](tile_compact_robust/table.json) | 446 | 13,405 | 13,612 | 3800 | 2300 | 14100 | STA |
| [First three-corner wave](tile_joint2/table.json) | 896 | 20,246 | 20,425 | 4800 | 3100 | 18200 | Closed loop |
| [Replicated CSA](tile_clone1/table.json) | 863 | 20,044 | 20,232 | 3700 | 2400 | 14000 | Preset VCS |
| [Replicated CSA with wider margins](tile_clone_robust/table.json) | 719 | 18,622 | 18,799 | 4500 | 2900 | 17300 | Closed loop |

The [matched cut](compact_cut15/summary.json) uses the same compact kernel
as the compact waves. It adds 15 registers per dot for 164 flops total.
Its continuous minima are 2974 / 1872 / 12772 ps. The original cut needs
3968 / 2370 / 18187 ps. Both references have no data-path upper bound.
All 100 endpoints of the matched cut enter STA. VCS traces its final 40 D
pins, excluding the 60 midpoint pins.

Against the original cut, `tile_cm3100` saves 11.6% in tile area and
delivers 25.0% / 14.3% / 47.6% higher throughput at TT / FF / SS.
Against the matched cut on the same clock grid, `tile_cm3100` costs 15.5%
more tile area. Its throughput is 6.3% lower at TT and 9.5% lower at FF,
and 3.2% higher at SS. `tile_cm2700` costs 17.4% more and delivers 7.1% /
5.6% / 19.6% higher throughput. In [`tile_cm3100`](plans/tile_cm3100.json) the 64
launch flops change drive strength, and 64 `clkdlybuf4s25_1` plus 224
`dlygate4sd3_1` cells add 2,883 µm² of mapped area.

### Operating points for `tile_cm3100`

Period and slack columns are in ps. Each row shows the continuous window
before source error, the nominal preset with duration error and remaining
setup / hold / internal slack. The last two columns assume uninterrupted
launches. Latency counts two full periods to the capture edge.

| Corner | Window | Preset | Setup / hold / internal | Latency (ns) | Million dots/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| TT | 2848–3648 | 3200 ±9 | 686 / 439 / 1277 | 6.4 | 1250.0 |
| FF | 1859–2268 | 2100 ±8 | 467 / 160 / 864 | 4.2 | 1904.8 |
| SS | 11544–13257 | 12400 ±18 | 1676 / 839 / 3450 | 24.8 | 322.6 |

[CPU and CUDA replay](../../../wave-eda/replay/results/auto_tile_cm3100.json)
matched VCS on 666,527 D and 531,858 Q changes, 1,200,000 receiver bit
captures and 480 more on restart. The [duration sweep](../../../wave-eda/replay/results/tile_cm3100_stress.json)
tested 16,384 additional vectors per setting at nine periods. Separate
[variation bounds](../../../wave-eda/variation/results/tile_cm3100_bounds.json)
give ±4.7460% at SS, versus [±1.1683% for the faster wave](../../../wave-eda/variation/results/tile_cm2700_bounds.json).
Both limits come from the directional pulse screen. Those bounds include
an extra 20 ps differential skew. At the matched cut's fastest guarded SS
grid point, this extra skew [exceeds its remaining setup slack by 10 ps](../../../wave-eda/variation/results/compact_cut15_bounds.json).

### Two other policies on the same tile

* The [variation-aware table](tile_cm3100/ocv/table.json) requests
  3100 / 2000 / 12500 ps. The selector checks ±5% data variation and
  20 ps extra differential skew. At SS this leaves 12.319 ps on the directional
  check and 49.150 ps on hold. The [automatic run](tile_cm3100/ocv/measured.json)
  and [CPU/CUDA replay](../../../wave-eda/replay/results/auto_tile_cm3100_ocv.json)
  used the nominal SDF files at these new periods. The ±5% result comes
  from the static model.
* The [fixed fallback](tile_cm3100/fallback.json) uses 24,300 ps at all
  three corners. VCS passed 10,000 words at each corner with **one**
  cycle of latency. This mode requires an explicit protocol change at
  the consumer. The controller does not enter it automatically.

[Other layouts](alternatives.md) show how sharing delay cells and shifting
the launch clock reduce area. The smallest data path used 10,274 µm² but
missed input hold on the 100 ps grid. For a fixed pipeline depth, check
the launch interface as well as the internal window.

## What the sensor measures

The [chain](../../../wave-physical/sensor/delay_sensor_wave.v) uses four
inverters in pairs to exercise both transition polarities. Tap 0 follows
six delay cells and two inverters. Tap 1 follows 21 delay cells and four
inverters. At a 10 ns reference, the sensor launches a step and captures
both taps one cycle later. Two reference cycles after launch, the
[controller](../../../wave-array/calibration/README.md) registers the pair.
It holds each level for eight cycles, checks settling, repeats with the
opposite step and compares the first reading to the complement of the second.

| Library | Cycles to capture near / far | Rise / fall tap bits | Request |
| --- | --- | --- | ---: |
| TT, 25 °C, 1.80 V | 1 / 2 | `01` / `10` | 2 |
| FF, −40 °C, 1.95 V | 1 / 1 | `11` / `00` | 1 |
| SS, −40 °C, 1.40 V | 2 / 5 | `00` / `11` | 3 |

Disagreement blocks startup. A correlated slip can still mimic another
valid code. The first request arrives on reference edge 26 out of reset.
The [source model](../../../wave-physical/closedloop/source.sv.in) takes
40.137 ns to assert lock. After synchronization, the bridge admits complete
tile pulses. On recalibration, the bridge drains for three clocks after the
last enabled launch. The source stops and unlocks. The controller repeats
the measurement before the next burst. The bench shifts the RTL probe
driver to the falling reference edge to avoid racing the sensor's extracted launch clock.
With reset released at 30 ns, the first `tile_cm3100` source pulses rise at
371.537 / 370.287 / 393.337 ns. Retuning takes 391.537 / 390.287 /
453.337 ns from the recalibration pulse to the first restart launch.

## Clock and area accounting

The [preset generator](../../../wave-eda/calibration/autotune.py) checks
setup, hold, internal separation, both clock pulse widths and a
[directional pulse screen](../../../wave-physical/gate/inertial/README.md).
The routed inputs include 20 ps timing uncertainty and a 20 ps internal
guard. The allowed error for each full or half period is 5 ps plus 1000 ppm
of its duration, rounded up. Check setup with two short periods, hold with
one long period and pulse widths with a short half-period. The directional
screen flags possible pulse cancellation. It cannot validate analog behavior.

| Support circuit | Flops | Routed µm² | Coverage |
| --- | ---: | ---: | --- |
| [Sensor](../../../wave-physical/sensor/results.json) | 3 | 315 | Routed SDF in VCS |
| [Controller](../../../wave-physical/clock/README.md) | 22 | 1,027 | RTL in VCS, standalone STA |
| [Bridge](../../../wave-physical/clock/results.json) | 5 | 164 | RTL in VCS, standalone STA |
| Total | 30 | 1,506 | Sum of separate routes |

The selected tile plus those three blocks totals **13,581 µm²**. That is
80 µm² below the original 13,661 µm² pipeline, and 29.9% above the matched
10,453 µm² pipeline. The faster wave totals 13,777 µm², 31.8% above the
matched pipeline. Both comparisons charge the support blocks only to the
wave. The small difference against the original pipeline is sensitive to
clock integration cost.

An [integrated sensor and controller](../../../wave-physical/sensor/integrated.json)
uses 1,289 µm². With the bridge this gives 1,453 µm², saving 53 µm².
This supplemental STA study retains the three codes with ±5% early/late
derates and 1,177 / 1,544 / 1,640 ps of guarded sensor margin at TT / FF /
SS. The closed-loop runs use the standalone sensor. Neither sum includes the
external programmable source, lock implementation, clock gate, distribution
between blocks or a final integrated route. If N tiles operate in lockstep
with one representative sensor and one controller but separate bridges, the
standalone support cost per tile is `164 + 1342/N` µm². That estimate assumes
the same calibrated settings cover all N tiles.

## Check the evidence

From `wave-lab` with the sibling checkouts present, run the offline checks.

```sh
make calibrated-check
python3 -B -m unittest discover -s reports/calibration
```

Expect the comparison followed by three PASS lines with the observed
taps, request codes, periods and throughputs. [The audit](audit.py) checks
source and artifact hashes, equivalence links, edit counts, all timing
windows and clock tables. It regenerates the closed-loop bench and checks
the recorded sensor samples, handoffs, output indices, aperture requirements
and capture timestamps. The compact summaries retain hashes of the CAE
traces. Repeating the route, SAT proofs and simulation requires the
[lab tools and CAE](../../README.md).

```sh
make calibrated
python3 -B scripts/calibrated.py --ocv-ppm 50000
python3 -B scripts/calibrated.py --layout tile_joint2
```

These commands run the selected design, its variation-aware clock table
and the first three-corner implementation in separate builds. The [closed-loop
procedure](../../../wave-physical/closedloop/README.md) explains how to
inspect the generated source and logs. [Capture helpers](capture.py) collect
the verified files from existing builds. Each layout's `fixed.json` records
separately specified periods, while `measured.json` records two sensor
measurements, startup, 10,000 consecutive words and four restart words per
corner. VCS Y-2026.03_Full64 annotates both blocks at MAXIMUM. Each run
checks all 40 receiver D pins and the result after the two-cycle latency.
Some FF SDF exports list omitted open clock dummy outputs in
`annotation.ff.omitted_open_outputs`. The omitted outputs have no loads.

The [controller tests](../../../wave-array/calibration/README.md) cover 83
launches, three codes and 20 rejected cases. Six bounded SAT checks
and one interleaved-clock witness cover control and drain behavior.
See [variation and surfing](../variation/README.md) for perturbations that
a global probe cannot detect.
