# Local delay variation in the 2×2 tile

**For a ±5% data-delay budget, use `tile_cm3100` with
[`--ocv-ppm 50000`](../../../wave-eda/calibration/README.md#reserve-margin-for-on-chip-variation).**
The tile launches four dot products per period and captures them two
edges later. [CAE VCS](../calibration/tile_cm3100/ocv/measured.json)
verified automatic selection, 10,000 consecutive results per output and
four more after recalibration at each corner. For a fixed period across
corners, the smaller [registered tile](../calibration/README.md) clears
the same bounds at 13,500 ps.

## Choose a period with room for variation

The [bounded sweep](../../../wave-eda/variation/README.md) shortens early
paths and lengthens late paths simultaneously. On top of the routed 20 ps
uncertainty it budgets 20 ps differential skew, 5 ps jitter and 1,000 ppm
drift. Each entry below gives the **fastest passing period in ps** on a
100 ps grid. The wave layouts use zero capture phase. A dash means no
code passes. Areas exclude fillers and calibration circuitry.

| Layout at ±5% | Area (µm²) | TT | FF | SS |
| --- | ---: | ---: | ---: | ---: |
| [Matched 15-bit cut](../../../wave-eda/variation/results/compact_cut15_bounds.json) | 10,453 | 3,200 | 2,000 | 13,500 |
| [`tile_cm2700`](../../../wave-eda/variation/results/tile_cm2700_bounds.json) | 12,271 | 2,800 | — | — |
| [`tile_cm3100`](../../../wave-eda/variation/results/tile_cm3100_bounds.json) | 12,075 | 3,100 | 2,000 | 12,500 |

The [default table](../calibration/tile_cm3100/table.json) targets the
interior of the nominal windows at 3,200 / 2,100 / 12,400 ps. Its slow
corner (SS) tolerates ±4.7460%. The [guarded table](../calibration/tile_cm3100/ocv/table.json)
raises that to ±5.0356% at 12,500 ps. At ±5% this leaves 12.319 ps on
the pulse check and 49.15 ps on next-wave hold. The [automatic gate runs](../../../wave-eda/replay/results/auto_tile_cm3100_ocv.json)
use nominal SDF. The ±5% envelope is a static check. These stresses use one
extracted interconnect model per layout and cannot predict yield.

## How the next wave overwrites a result

Launch `0xbfffffffffffffff` then `0x7fffffffffffffff` on `tile_joint2`.
The first result needs bit 16 high and the second needs it low. In
[SS replay](../../../wave-eda/replay/VARIATION.md) at 18,200 ps, the fall
at `_2096_/D` arrives **862.105 ps after** the first capture. Decreasing
cell delays by 5% above the die center moves it to **90.859 ps before**
capture. [CAE VCS](../../../wave-eda/replay/results/synthetic_ss18200.json)
caught the wrong bit on launch 142.

The [spatial test](../../../wave-eda/variation/SPATIAL.md) scales cell
delays including clocks and timing checks, holding wire delays fixed.
These SS bounds include 20 ps uncertainty before source error.

| Layout | Upper half 5% faster | Also slow lower half by 5% | Default preset |
| --- | ---: | ---: | ---: |
| [`tile_joint2`](../../../wave-eda/variation/results/spatial_tile_joint2.json) | 17,597–17,716 ps | Empty (18,476 > 17,716 ps) | 18,200 ps |
| [`tile_clone_robust`](../../../wave-eda/variation/results/spatial_tile_clone_robust.json) | 16,287–17,464 ps | 16,859–17,523 ps | 17,300 ps |
| [`tile_cm2700`](../../../wave-eda/variation/results/spatial_tile_cm2700.json) | 10,471–10,624 ps | Empty (11,158 > 10,624 ps) | 10,700 ps |
| [`tile_cm3100`](../../../wave-eda/variation/results/spatial_tile_cm3100.json) | 11,530–12,593 ps | 12,106–12,593 ps | 12,400 ps |

* **Finer period steps.** With only the upper half changed, `tile_joint2`
  captures correctly at 17,700 ps but leaves just 16 ps for 23 ps of source
  error. A 50 ps grid reaches 17,650 ps. [VCS and replay](../../../wave-eda/replay/results/synthetic_ss17650.json)
  agreed on all 400,000 bit captures there. The presets use a 100 ps grid.
* **Training.** Under opposing changes, bit 16 on `tile_joint2` falls early
  at [18,200 ps](../../../wave-eda/replay/results/split_ss18200.json).
  At [18,000 ps](../../../wave-eda/replay/results/split_ss18000.json) bit 38
  arrives late on launch 1,264. A [256-word sweep](../../../wave-eda/replay/TRAINING.md)
  passed at 18,000 ps and both adjacent codes. Requiring four passing
  neighbors on each side rejected this case.
* **Rebalancing.** The same split and input sequence on
  [`tile_clone_robust`](../../../wave-eda/replay/results/split_clone_ss17300.json)
  passed all 400,000 VCS bit checks at its 17,300 ps preset, inside the
  predicted window. [`tile_cm2700`](../../../wave-eda/replay/results/split_cm2700_ss10700.json)
  also passed the stream, despite conflicting static bounds. A finite
  pass cannot establish margin on all paths.

On `tile_cm3100` both the [12,400 ps default](../../../wave-eda/replay/results/split_cm3100_ss12400.json)
and [12,500 ps guarded setting](../../../wave-eda/replay/results/split_cm3100_ss12500.json)
passed 400,000 split-field captures each in VCS and replay. The
[default periods](../../../wave-eda/replay/results/variation_tile_cm3100.json)
also passed four ±5% gradients and both step patterns at every corner
in CPU and CUDA replay.

## What the monitor can see

Scaling [tap arrivals](../../../wave-physical/sensor/results.json) by ±5%
preserves every capture index at a 10,000 ±15 ps reference. The
[controller and sensor route](../../../wave-physical/sensor/README.md)
also clears ±5% timing checks. A larger mismatch can look valid. At 83%
of nominal TT tap delay, both polarities report the FF code and would
select 3,100 ps on `tile_joint2`, below its 4,447 ps minimum.

In 512 [`tile_cm3100` SS draws](../../../wave-eda/variation/results/spatial_tile_cm3100.json)
with 5% common, 2% regional and 2% independent standard deviations, 369
passed at 12,400 ps. Scaling the period by an ideal center monitor’s delay ratio
raised this to 506. Averaging four regional ratios reached 512. Under
5% regional variation alone the average passed only 387. These
hypothetical monitors track shared drift but cannot bound every path.

## Could another capture clock help?

At SS ±2% on `tile_joint2`, the [pulse diagnostic](../../../wave-physical/gate/inertial/README.md)
misses by 6.533 ps at 18,200 ps. Changing capture cannot repair internal
spacing. At 18,300 ps the pulse check passes but next-wave hold misses by
72.2 ps. Advancing capture by 100–500 ps clears both checks.

The [phase search](audit.py) steps period and phase by 100 ps and
captures at `2T + phase`, keeping the offset within half a cycle.
At SS ±5%, `tile_cm2700` passes the static checks at 12,000 ps with
capture 1,600–1,900 ps early. This needs a separate receiver clock within
the skew budget and timing checks back to the rest of the system. `tile_cm3100` gains no SS
speed from phase control at this stress.

**One-cycle fallback.** At 24,300 ps the same `tile_cm3100` hardware
clears the ±5% static checks across all three corners with capture at
`n + 1`. [VCS with nominal delays](../calibration/tile_cm3100/fallback.json)
passed 10,000 words per corner. A two-cycle interpretation failed on
9,920 of the 9,998 comparable words per corner. The [current controller](../../../wave-array/calibration/wave_clock.sv)
uses two cycles. Switching modes would require draining the tile and
changing how the consumer tracks valid results.

## What surfing would change

[Winters and Greenstreet, §3](https://www.cs.ubc.ca/~mrg/mypapers/micro03.pdf#page=4)
send a timing pulse through the logic. The hop between stages must take
longer than the slowest assisted gate and less than the fastest unassisted
gate. The pulse then catches early data, and assisted data catches the
pulse. The tile's fixed delay buffers cannot provide this feedback.

In an [ngspice chain of six AND gates](../../../wave-physical/surfing/README.md)
at SS, two input phases 71.15 ps apart finished 19.60 ps apart with
assistance. Increasing pulse delay per stage by 15% reduced that to
2.98 ps at the same launch rate. A 20% increase narrowed it further but
exceeded the unassisted delay under a −25 mV threshold shift.

The [36-stage model](../../../wave-eda/variation/SURFING.md) repeats an
isolated gate response. At TT under ±2% gate and hop error, spread relative
to the pulse reached 8.57 ps versus 208.89 ps with fixed delay. A shared
2% shift still moves absolute arrival by 38.76 ps. Both experiments use
ideal timing sources at 1.8 V and 25 °C. Test a loaded timing chain,
independent input arrivals, pulse recovery and receiver timing before
trying this on an arithmetic path.

## Reproduce the comparison

From `wave-lab` with the sibling checkouts and Python 3.10+, run

```sh
make variation-check
python3 -B -m unittest discover -s reports/variation
python3 -B reports/variation/render.py
```

The audit matches the monitor, timing, placement and SDF hashes across
experiments and recomputes periods from the saved constraints. Tuples show
the period and first and last usable phase codes. `None` means no code
passed. Open `build/variation.html` to compare spatial bounds, inspect
bit 16 and see the effect of tracking the timing pulse.
