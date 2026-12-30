# Replay the clock source on the routed tile

**With the schematic oscillator, the routed tile returned all 206 useful
2×2 matrix products two clock edges after launch.** The [CAE run](measured.json)
used the nominal propagation SDF for each corner. All 8,240 useful receiver
bits passed the D aperture and delayed Q checks. A one-cycle prediction
disagreed on all 203 adjacent pairs of useful words.

| Corner | Code | Gated pulses | Useful words | Measured period (ps) | Modeled preset range (ps) | Limiting static slack at ±5% (ps) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [TT](../../../../wave-physical/clock/oscillator/tt.json) | 2 | 74 | 70 | 3114.300–3115.989 | 3091–3109 | +233.635 setup |
| [FF](../../../../wave-physical/clock/oscillator/ff.json) | 1 | 73 | 69 | 1975.992–1979.598 | 1993–2007 | +34.618 setup |
| [SS](../../../../wave-physical/clock/oscillator/ss.json) | 3 | 71 | 67 | 12657.837–12693.286 | 12482–12518 | −126.136 hold |

All 215 full periods fall outside the [preset error bands](../tile_cm3100/ocv/table.json).
Every low phase is shorter than the preset allows, yet both high and low
phases clear the routed tile's pulse floor in all three corners.
At SS, nominal next-wave hold has 563.714 ps of slack. With ±5% data
delay and 20 ps extra skew, the longest period misses the static hold
bound at `d11_180_/D` by 126.136 ps.

## Where the models meet

[The source](../../../../wave-physical/clock/oscillator/) drives a load model of
the tile clock input in ngspice. VCS replays every gated rise and fall at
the `tile_cm3100` clock port, using integer femtoseconds from the same time
origin. Each source code must match the request in the [sensor and controller
run](../tile_cm3100/ocv/measured.json). The corner selects a matching source
trace and tile SDF. The analog source and digital tile run separately.
This test leaves source lock, controller handoff and electrical interactions
between the oscillator and the clock tree outside the replay.

## Sensitivity to clock slew

The [second CAE run](slew.json) passed the same 206 products.
The first run uses the [original SDF](../../../../wave-physical/scripts/measure.tcl)
with a 100 ps clock transition in each direction. The [new timing bounds](slew_bounds.json)
use the longest measured 20–80% rise and fall at the gated root. The
layout, extracted wires, libraries and half-supply crossing times stay
fixed. OpenSTA uses one pair of slews throughout each burst. It does
not reproduce the analog shape of individual edges.

| Corner | Root rise / fall (ps) | Receiver rising-edge shift (ps) | Minimum allowed half-cycle (ps) | Limiting static slack at ±5% (ps) |
| --- | ---: | ---: | ---: | ---: |
| TT | 77.358 / 83.101 | −8.376 to −8.375 | 531.5 | +233.635 setup |
| FF | 52.929 / 57.901 | −13.544 | 367.5 | +34.568 setup |
| SS | 303.149 / 206.287 | +119.615 to +119.617 | 2658.5 | −126.136 hold |

At SS the launch clocks shift by the same range as the receivers.
The setup and hold windows stay unchanged in whole ps. The pulse
check tightens by 53 ps per half-cycle.

## Static timing with oscillator cell parasitics

The [GDS-based sources](../../../../wave-physical/clock/oscillator/README.md)
include cell-internal parasitics. The [static comparison](gds.json) uses
their gated crossings with the tile's original 100 ps timing inputs.
The CAE runs above cover the schematic source only.

Each entry shows the smallest data-path slack in ps, first at nominal
delays and then at ±5% with 20 ps extra skew. The first two designs use
four or five pulses per corner. The retuned design uses 74 / 74 / 73.

| Ring delay cells and feedback taps | TT | FF | SS |
| --- | ---: | ---: | ---: |
| Two, taps 10 / 12 / 16 | −297.146 / −500.996 | −233.354 / −367.254 | −3356.692 / −4046.542 |
| Two, taps 2 / 4 / 10 | +376.529 / +172.679 | +198.862 / +64.962 | −1590.278 / −2280.128 |
| One, taps 14 / 16 / 18 | +497.787 / +279.444 | +132.535 / −71.365 | +868.873 / −95.386 |

The retuned ring clears nominal timing at all three corners. At [FF](../../../../wave-physical/clock/oscillator/adjusted/ff.json)
its first two periods total 3849.535 ps, missing the stressed setup
bound by 71.365 ps. At [SS](../../../../wave-physical/clock/oscillator/adjusted/ss.json)
the stressed hold check passes by 179.023 ps, but the directional check
flags a possible pulse cancellation at `wp_delay_135_2/A`.

## What the replay checks

The [bench](oscillator_tb.sv.in) primes the launch bank with zero on the
first rise, then changes the input at root falling edges. Useful launches
start with four full-scale and zero pairs, followed by xorshift64 words.
Three zero launches drain the tile. The last useful result arrives on the
second drain edge. The third checks that the first zero also returns.

The [checker](check.py) follows the maximum rise and fall delays from the
root to all 104 clock pins and verifies the corresponding VCS transitions.
It checks each launch D against the driven word and each receiver D
against four independent unsigned dot products from two edges earlier.
The [aperture check](../../../scripts/verify_trace.py) uses the original
launch timing checks and routed receiver requirements, adds 20 ps
uncertainty and clamps negative budgets to zero. Each expected Q transition
must arrive at its annotated clock-to-Q delay. The timing model stops at Q.

For the separate [static screen](../../../../wave-eda/variation/README.md),
setup uses the shortest pair of consecutive periods, hold the longest
single period, and internal and directional separation the shortest single
period. Both polarities must clear half the routed pulse-width period
floor. The stressed screen adds ±5% data delay and 20 ps differential skew.
The measured durations replace the preset error budget. The burst does
not establish a jitter distribution or a bound on future clock drift.

## Repeat the replay

From `wave-lab`, run the offline checks to regenerate the bench, timing
screens and expected transition counts from the saved inputs.

```sh
python3 -B -m unittest discover -s reports/calibration -p test_replay.py
python3 -B -m reports.calibration.oscillator.gds
```

To rerun VCS, use [CAE access](../../../README.md#run-vcs-on-cae)
and the matching export under `../wave-physical/build/gate/tile_cm3100/`.
Choose a fresh trial name. [Staging](stage.py) checks the archived netlist,
cell models, timing, propagation SDFs and original SDF timing checks.

```sh
python3 -B reports/calibration/oscillator/stage.py ring_demo
./scripts/cae.sh wave-oscillator ring_demo
```

Inspect the printed `build/vcs/run.*/` directory. Each `*_events.log`
records the root clock, leaf clocks and D and Q changes. Look for the
three per-corner pin checks in `summary.log`. In `pin_checks.json`, read
`cases` for the digital results and `manifest.cases` for the static
margins and comparison to the [preset table](../tile_cm3100/ocv/table.json).

To repeat the slew study, keep the [local route, SKY130 libraries and
GPURTL checkout](../../../README.md#rebuild-the-arithmetic-experiment)
available. [The exporter](slew_export.py) first requires the 100 ps
control to reproduce both SDF hashes and the timing checks. It uses
the [clock transition override](../../../../wave-physical/pvt/replica/slew.tcl)
and [variation extractor](../../../../wave-eda/variation/pvt/extract.py)
in a new build. Staging checks that the new SDFs and bounds match the
saved slew study.

```sh
folder=reports/calibration/oscillator
gate=build/oscillator_slew/demo
python3 -B "$folder/slew_export.py" "$gate"
python3 -B "$folder/stage.py" slew_demo --mode slew --gate "$gate"
./scripts/cae.sh wave-oscillator slew_demo
```
