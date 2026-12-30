# When carry-fork delays stop narrowing the output window

At TT on the routed `csa1` dot product, a fixed 246 ps delay at `_493_/Y`
reduces the arrival spans of sum bits 8 and 9 from 3036 and 3128 ps to
2804 and 2883 ps. The fork itself still spans 1569 ps. Both early paths
have switched to other branches, so further delay at this fork leaves
both spans unchanged through 1310 ps.

| Delay at `_493_/Y` (ps) | Delay at `_492_/X` (ps) | Bit 8 span (ps) | Bit 9 span (ps) | Internal floor (ps) | Limiting output |
| ---: | ---: | ---: | ---: | ---: | --- |
| 0 | 0 | 3036 | 3128 | 3168 | `_501_/Y` |
| 232 | 0 | 2804 | 2896 | 2936 | `_501_/Y` |
| 246 | 0 | 2804 | 2883 | 2923 | `_501_/Y` |
| 330 | 80 | 2804 | 2798 | 2845 | `_498_/Y` |
| 360 | 110 | 2804 | 2777 | 2845 | `_498_/Y` |
| 500 | 500 | 2804 | 2777 | 2845 | `_498_/Y` |
| 1000 | 1000 | 3069 | 3141 | 3181 | `_501_/Y` |

## Where the paths switch

The earliest bit 8 arrival starts at `a[3]` and reaches `_510_/D` through
`_493_/Y` in 1496.896 ps. A path from `a[15]` reaches the same receiver
through `_491_/Y` in 1728.002 ps. The first path wins until the added
delay exceeds their 231.106 ps difference. The sweep first sees the
second path at 232 ps.

Bit 9 has three competing early paths. With offsets `d493` and `d492`
in ps, the earliest arrival at `_511_/D` is the minimum of
`1360.625 + d493`, `1605.327 + d492` and `1711.662` ps. The first
path passes through `_493_/Y` and `_494_/Y`. The second passes through
`_492_/X` and `_495_/Y`. The third reaches `_501_/Y` through `_497_/Y`
and bypasses both forks. Delaying only `_492_/X` leaves the faster first
path in place.

On the 10 ps grid from 0 to 500 ps, 600 of 2601 settings attain both
minimum bit spans. They delay `_493_/Y` by at least 360 ps and `_492_/X`
by at least 110 ps. The internal floor reaches its minimum sooner, at
330 and 80 ps respectively. At that point `_498_/Y` sets the floor
even though bit 9 can still narrow by 21 ps.

## Fixed delay and early-only compression

An ideal 500 ps early-only shift reduces the `_493_/Y` span to 1069 ps.
The two receivers have the same spans as with the fixed 500 ps delay.
The [cell comparison](../../../../wave-physical/csa_explore/fork/README.md)
shows the same saturation when a switched drive narrows the fork's
crossing interval.

The late paths set the upper limit on useful fixed delay. The latest
bit 9 arrival is the maximum of `4487.239`, `3173.291 + d493` and
`3851.642 + d492` ps. With equal delays, the bit 9 span reaches 2777 ps
at 360 ps per fork and holds through 630 ps. At 640 ps the latest bit 9
path switches to `_492_/X`. Bit 8 follows at 740 ps. With 1000 ps on
both forks, fixed delay widens the two spans to 3069 and 3141 ps.
Early-only control holds them at 2804 and 2777 ps.

## How the sweep works

OpenSTA reads the original TT netlist and SPEF once. For each setting,
[sweep.tcl](sweep.tcl) adds the offset to each original timing arc into
a fork output. Both fanout wires retain their extracted delay. The source
slew, cell load, clock tree and downstream cell delays stay fixed. The
timing graph propagates both polarities and selects fresh min and max
paths through the joins. All times use the clock input as the origin.

- `fixed` adds the same offset to early and late arrivals. Each fork
  keeps its original spread. The two-dimensional grid covers 0–500 ps
  on both forks in 10 ps steps.
- `early` moves the minimum arrival of each polarity while holding
  the maximum fixed. This gives an idealized reference for compression
  with independent early and late control. The script checks that early
  arrivals never pass late arrivals of the same polarity.

Both modes sample the `_493_/Y` axis every 2 ps through 500 ps, then every
10 ps. The `_492_/X` axis and the equal-delay diagonal use 10 ps steps.
The fixed sweeps extend to 1800 ps to expose late path changes. The
early-only sweeps stop at 1000 ps.

The [summary](sweep.csv) gives one row per setting. The compressed
[paths](paths.csv.gz) retain all 206,752 pin arrivals and their routes.
The [wire checks](wires.csv) compare the original and restored branch
delays with the [saved pin snapshot](../tree_sta/pins.json.gz).
The [receiver checks](checks.tsv) include setup, hold and capture
latency at selected settings. The [manifest](manifest.json) records
the OpenSTA version and hashes.

## Run the sweep

From `wave-lab`, use Python 3.10+, OpenSTA 2.7.0 on `PATH` and `SKY130HD`
set to the Liberty directory used for `csa1`. The driver reads
`../wave-physical/build/trials/csa1/route/dot4csa_wave` and checks the
netlist, SPEF, timing data and Liberty against the archived hashes.

```sh
python3 -B reports/dispersion/saturation/sweep.py
```

Each run prints a fresh `build/dispersion-saturation-*` directory. It
contains the OpenSTA log, the input hashes and the following tables.

- `sweep.csv` gives one row per setting. `d493_ps` and `d492_ps` are
  the offsets at the two outputs. The bit spans round the earliest D
  arrival down and the latest up to whole ps. Each bit’s `min_period_ps`
  assumes its own capture phase and includes the per-transition setup
  and hold checks with 20 ps uncertainty on each side. The internal
  floor adds 20 ps guard and 20 ps uncertainty to the widest logic
  output span across all 252 gates. The eight affected outputs use the
  new arrivals. The others retain their original bounds.
- `paths.csv` gives the launch-to-pin route, arrival and slew for
  each sense and polarity at both forks, their four loads, the six
  downstream logic outputs and the two receivers. `via` identifies
  the fork on the winning path. `other` marks a path outside both
  forks. A path switch can occur even when the launch flop stays the same.
- `wires.csv` compares arrival differences across each fork wire
  against the [saved pin snapshot](../tree_sta/pins.json.gz). It includes
  the original route and the restored zero setting after the sweep.

The driver checks the original 40 receiver checks and 252 internal
bounds. At each setting it checks the branch offsets and fixed slews.
It also repeats the full receiver checks at selected settings to verify
the capture latency and margins used in the period calculation.
These are static timing envelopes. The model has no physical delay cell
or pulse mechanism and does not establish a common capture phase.

To refresh the saved tables, pass the printed directory to
`record.py`. For example, if the directory is
`build/dispersion-saturation-abc123`, run

```sh
python3 -B reports/dispersion/saturation/record.py build/dispersion-saturation-abc123
```

The offline tests recompute every span and period bound from the saved
paths and TT checks. The early and late arrival equations match the
OpenSTA extrema to within 0.001 ps at every sampled setting. These
checks require the sibling `wave-physical` checkout and Python 3.10+.

```sh
python3 -B -m unittest discover -s reports/dispersion/saturation
```
