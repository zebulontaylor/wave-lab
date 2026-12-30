# How the surfing compiler scales

Both mapping policies proved and placed all 14 [public regions](cases.py).
On the 64-bit adder with carry-in, automatic selection reduced cell area
by **44.2%** and depth from 29 levels to 13. Relays still use 38,399 µm²,
or 58.5% of the new cell area. The five independent masked-XOR arrays
kept the same graph and area. These cases exercise compiler development.
Both [reserved circuits](#reserved-circuits) passed a frozen workflow
through routing and transistor simulation at 640 ps launch spacing.

In a [separate test without port manifests](MANIFEST_FREE.md), both
policies proved and placed four of five new regions. Exploring up to
two graphs reduced cell area by 8.5–15.5% and estimated energy per
launch by 9.5–21.1% on the four that placed.
The [streaming comparison](MANIFEST_FREE.md#streaming-arithmetic) covers
a three-tap filter, a weighted sum and a clipped distance reduction.

## Proof and placement

The [generic run](generic.json) chooses among gate-level rewrites by cell
count and depth. The [automatic run](automatic.json) also tries arithmetic
mapping, grouped Brent–Kung carries and the relay scheduler. It ranks by
total cell area, then depth and data cell count. Both runs use the same
[placement optimizer](../../../../wave-physical/surfing/compile_route/OPTIMIZER.md),
seed 37, a 55% occupancy ceiling and one placement attempt per region.

The table shows generic → automatic occupied cell area in µm². All other
measurements use automatic selection. I/O counts launch and capture bits.
The relay count is part of the data cell count. Area includes the timing
cells, transmitters and receivers. Occupancy divides cell area by the area
of full row sites. The [wire model](../../../../wave-physical/surfing/compile_rc/model.py)
estimates peak data-rail and all-net capacitances from the placed pins.
These 14 placements stop before routing. Timing and routability remain open.

| Region | I/O | Levels | Relays / data cells | Cell area (µm²) | Occupied | Data peak (fF) | All nets peak (fF) | Map / place (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| adc4 | 9/5 | 4 | 18/26 | 2,517 → 1,697 | 54.2% | 5.2 | 17.2 | 1.01 / 3.53 |
| adc8 | 17/9 | 8 | 84/100 | 6,213 → 4,362 | 54.7% | 5.7 | 17.3 | 0.86 / 4.74 |
| adc16 | 33/17 | 9 | 256/317 | 18,560 → 11,941 | 54.7% | 9.3 | 39.0 | 2.31 / 9.46 |
| adc32 | 65/33 | 11 | 684/821 | 47,788 → 28,202 | 53.8% | 9.9 | 63.0 | 4.94 / 18.89 |
| adc64 | 129/65 | 13 | 1705/1998 | 117,570 → 65,585 | 54.9% | 13.0 | 101.4 | 16.45 / 49.22 |
| mask4 | 12/4 | 2 | 4/12 | 1,269 → 1,269 | 41.9% | 3.0 | 19.6 | 1.76 / 3.75 |
| mask8 | 24/8 | 2 | 8/24 | 2,292 → 2,292 | 52.6% | 5.1 | 28.9 | 0.84 / 3.80 |
| mask16 | 48/16 | 2 | 16/48 | 4,584 → 4,584 | 52.8% | 6.1 | 56.0 | 0.62 / 3.48 |
| mask32 | 96/32 | 2 | 32/96 | 8,949 → 8,949 | 54.7% | 8.9 | 81.5 | 0.81 / 5.58 |
| mask64 | 192/64 | 2 | 64/192 | 17,897 → 17,897 | 54.9% | 10.2 | 135.3 | 1.11 / 8.78 |
| mul3x5 | 8/8 | 8 | 53/88 | 3,881 → 3,791 | 54.9% | 8.9 | 17.0 | 0.46 / 2.30 |
| mul5x7 | 12/12 | 12 | 149/240 | 10,092 → 8,718 | 54.5% | 9.3 | 25.0 | 0.71 / 4.13 |
| split | 27/11 | 8 | 89/122 | 5,710 → 5,493 | 54.7% | 8.3 | 24.0 | 0.61 / 3.01 |
| broadcast31 | 32/32 | 5 | 153/199 | 8,556 → 8,488 | 54.0% | 8.6 | 61.7 | 0.65 / 3.93 |

* `adc` adds two unsigned words and a carry-in with full precision.
  The 4- and 8-bit graphs use word arithmetic. Larger adders use
  Brent–Kung carries, with the relay scheduler selected at 64 bits.
* `mask` computes `a ^ (b & mask)` on independent bits. `broadcast31`
  uses one control to complement 31 bits and separately computes parity.
* `mul` produces the full unsigned product. `split` computes a 9+5-bit sum
  and parity of an unrelated 13-bit input, sharing one capture bank.

The [proof report](../../../../wave-eda/surfing/lower/pipeline.py) distinguishes
RTL SAT from a weighted arithmetic certificate with cell SAT. The latter
covers the two smallest adders and both automatic multipliers. Map time
includes proof. Place time includes C++ compilation and legal placement,
excluding the separate wire report. Wall times are single measurements
on one busy Linux CPU. Peak process RSS including compiler children ranged
from 128 to 130 MiB. Each result file also records CPU time, relay area,
worst wire resistance, pair imbalance, graph and placement hashes.

## Reproduce the public comparison

From `wave-lab` with the sibling checkouts, Python 3.10+, Yosys with ABC
and C++17 `g++`, choose fresh output directories.

```sh
python3 -B reports/surfing/scale/run.py build/scale_generic --optimize --optimize-placement
python3 -B reports/surfing/scale/run.py build/scale_auto --mapper auto --scheduler auto --optimize-placement
python3 -B -m unittest discover -s reports/surfing/scale
```

[The runner](run.py) verifies the [source, manifest and vector hashes](suite.json)
before it starts. Each region gets a generated `region.sv`, `region.json`
and independently computed `train.hex`, packed low port first. Read
`results.json` and `table.md` in each build. A failed proof skips placement
for that region. A failed stage keeps its log, the other regions continue
and the batch exits nonzero. Use `--map-only` to stop after proof.

## Reserved circuits

[The two reserved regions](challenge.py) use different operations.
`delta5x3` subtracts a three-bit unsigned operand from a five-bit one,
retaining the six-bit two’s-complement result. `swap3` conditionally exchanges
two three-bit words. Their [input hashes](holdout.py) were fixed separately
from the public suite before either region went through the compiler.

[The trial runner](holdout.py) records one [policy](policy.json) before
loading those regions. It invokes [the workflow](../../../scripts/surf_block.py)
once per region with `--auto --routed`, requiring the same policy hash.
The policy generates both bursts from the graph and allows up to three
physical attempts for recognized geometric failures. It can try several
training settings. The held-out burst gets one frozen setting. The runner
checks both sets of answers against independent functions, verifies that
inputs are disjoint and replays the electrical and read-window checks.

Both [routed trials](routed.json) passed on the first route with zero
router violations and coupled SPEF. Both selected the first TT candidate,
a 640 ps period, 320 ps high time and data changes centered 70 ps after
the rising edge. Each used six training and six new launches. The
[read reserve](../training/AUTOMATIC.md#launch-policy) is the margin
left after the guard on the nearer edge of the common output window.

| Region | Levels | Physical cells | Cell area (µm²) | Nets / sinks | Read (ps) | Training reserve (ps) | New burst reserve (ps) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [delta5x3](evidence/delta5x3/route.json) | 7 | 126 | 2,740 | 198 / 320 | 1,450 | 175.5 | [141.5](evidence/delta5x3/audit.json) |
| [swap3](evidence/swap3/route.json) | 5 | 101 | 2,210 | 158 / 260 | 1,260 | 210.5 | [180.5](evidence/swap3/audit.json) |

The subtractor showed partial overlap on all five handoffs in each burst.
At half supply, the last new transmitter rose after the first previous
output and before the last previous output. The swap completed all previous
output rises before the last new transmitter rose. Neither result shows
two complete words in flight. These short TT runs use ideal external
sources and timed reads of receiver latches. They do not establish a
registered interface, a maximum rate or tolerance to variation. See the
[assembly reports](../../../../wave-physical/surfing/assembly/compiled/)
for separate checks of the generated masks.

With the [routing environment](../../../../wave-physical/route/README.md)
and [ngspice setup](../../../../wave-physical/surfing/README.md#reproduce),
run the following from `wave-lab` to evaluate the current workflow. Use
a fresh build. Compare its `policy/policy.json` with the archived policy
before comparing results.

```sh
python3 -B reports/surfing/scale/holdout.py --out build/scale_routed
python3 -B reports/surfing/training/audit/check_run.py build/scale_routed/delta5x3/trial
python3 -B reports/surfing/training/audit/check_run.py build/scale_routed/swap3/trial
```

The last two commands replay the timing search from the raw traces.
The offline tests use the saved digital observations, route and pulse
reports to check both decisions without a new physical run.
