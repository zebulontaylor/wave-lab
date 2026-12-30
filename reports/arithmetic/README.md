# Routed arithmetic at one launch per clock

**Keep a midpoint register for a fixed three-corner clock.** The `csa4` dot product passes two-cycle gate tests at 3200 ps TT, 2000 ps FF and 12450 ps SS. All three periods beat the corresponding registered cut, with 24.3% more cell area. The smaller `csa2` repair saves 63 µm² and reaches 3000 ps at TT, but has no slow-corner window.

## Static windows

Each timing column gives inclusive integer periods in ps with zero capture offset. A single number is the minimum registered period. A lower bound greater than the upper bound rules out two-cycle operation. The last column intersects all three corners at one period. Areas are rounded routed cell areas before fillers, including the clock tree and added cells.

| Layout | Flops | Delay cells | Area (µm²) | TT | FF | SS | All |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Product registers](../../../wave-array/rtl/dot4.sv) | 74 | 0 | 3791 | 3963 | 2221 | 18165 | 18165 |
| [Low-sum cut](../../../wave-array/rtl/dot4cut.sv) | 64 | 0 | 3739 | 3444 | 2069 | 15682 | 15682 |
| [Original wave](../sky130/dot4_wave.json) | 42 | 0 | 3182 | 3524 > 587 | 2064 > 380 | 16213 > 2079 | 16213 > 380 |
| [b1](plans/b1.json) | 42 | 65 | 3842 | 3567–3833 | 2232–2481 | 15571 > 13836 | 15571 > 2481 |
| [b2](plans/b2.json) | 42 | 60 | 3787 | 3216–3411 | 2062–2237 | 14384 > 12090 | 14384 > 2237 |
| [Carry-save wave](../../../wave-array/rtl/dot4csa.sv) | 42 | 0 | 3233 | 3168 > 821 | 1862 > 487 | 14584 > 2937 | 14584 > 487 |
| [csa2](plans/csa2.json) | 42 | 44 | 3676 | 2885–3145 | 1816–2028 | 12588 > 10998 | 12588 > 2028 |
| [csa3](plans/csa3.json) | 42 | 80 | 4039 | 3548–4217 | 2294–2769 | 14614–15220 | 14614 > 2769 |
| [csa4](plans/csa4.json) | 42 | 141 | 4649 | 3058–3429 | 1927–2171 | 12428–12476 | 12428 > 2171 |
| [csa5](plans/csa5.json) | 42 | 185 | 5087 | 3057–3652 | 1899–2326 | 12431–13353 | 12431 > 2326 |
| [Hamming registers](../../../wave-array/rtl/small_hd.sv) | 44 | 0 | 1172 | 886 | 536 | 4192 | 4192 |
| [Hamming wave](hd.json) | 32 | 0 | 956 | 673 > 612 | 419 > 373 | 2899 > 2279 | 2899 > 373 |
| [hd25](plans/hd25.json) | 32 | 8 | 1008 | 739–876 | 466–540 | 3364 > 3185 | 3364 > 540 |
| [hdall50](plans/hdall50.json) | 32 | 8 | 1017 | 837–1086 | 525–680 | 3639–4127 | 3639 > 680 |
| [hd25cbm](plans/hd25cbm.json) | 32 | 12 | 1087 | 734–967 | 462–587 | 3259–3347 | 3259 > 587 |

The dot product returns the unsigned ten-bit sum of four 4×4 products. The first repair `b1` spends more area than either registered layout. The second saves 4 µm² against the product registers but costs 48 µm² more than the low-sum cut. Both change the original mapped branches. The `csa2` carry-save repair starts from a different mapped netlist and delays six internal loads and all ten endpoint loads. At the cut's 3444 ps TT period it misses next-wave hold by 299 ps. Running faster at 3000 ps leaves 231 ps setup, 145 ps hold and 502 ps internal slack. Even an unrestricted fixed capture offset shared across all corners needs a period of at least 22622 ps for this layout.

The [slow-corner repairs](../../../wave-eda/balance/README.md#target-the-slow-corner) `csa3`, `csa4` and `csa5` each open three separate static windows. The 141 delay cells in `csa4` bring each lower bound below the cut’s corresponding minimum period, but the SS bounds are just 48 ps apart. Spending another 438 µm² on `csa5` widens that gap to 922 ps. The clock still needs a way to select a period for the operating conditions. These measurements exclude that circuitry.

Hamming distance is a separate function. Each pair of 12-bit inputs yields four independent counts of differing bits in three-bit lanes. The unmodified TT data interval of 607–612 ps disappears when the minimum clock period of 673 ps is enforced. The `hd25cbm` edit delays the four sum and four carry inputs to the receivers differently, pads four XOR inputs and upsizes four XOR drivers. It saves 85 µm² relative to its own pipeline.

### Four dot products on a shared input bank

The [2×2 tile](../../../wave-array/rtl/tiled.sv) launches two rows and two columns each clock. The four ten-bit results share 64 launch flops. The same arithmetic uses a 260 µm core here and a 130 µm core in the single-kernel runs. The baseline registers the low-sum cut in each cone. Both repairs cost more area than this baseline.

| Layout | Flops | Delay cells | Area (µm²) | TT | FF | SS | All |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Registered](tiled_pipe.json) | 192 | 0 | 13661 | 3968 | 2370 | 18187 | 18187 |
| [Original wave](tiled.json) | 104 | 0 | 11382 | 3988 > 768 | 2335 > 502 | 19353 > 2467 | 19353 > 502 |
| [tiled2](plans/tiled2.json) | 104 | 292 | 14295 | 3574–3592 | 2231–2336 | 16444 > 12228 | 16444 > 2336 |
| [Carry-save wave](tiledcsa.json) | 104 | 0 | 11455 | 4031 > 944 | 2370 > 571 | 20029 > 3177 | 20029 > 571 |
| [tiledcsa4](plans/tiledcsa4.json) | 104 | 442 | 15868 | 3361–3513 | 2134–2190 | 16817 > 11932 | 16817 > 2190 |

The [timing model](../../../wave-eda/timing/README.md) uses 20 ps uncertainty per check and 20 ps guard at each mapped combinational output. Both high and low pulse widths at every flop constrain a 50% duty clock. The [routing assumptions](../../../wave-physical/route/README.md) and [frozen controls](../sky130/README.md) describe the cell corners and single extracted RC network per layout. These screens exclude clock selection circuitry, local variation and external I/O paths.

## Timed gate evidence

Each listed pass checks 10,000 consecutive launches in CAE VCS `Y-2026.03_Full64`, with every result bit checked at Q and every D trace checked for value, setup and hold. The two-cycle columns track launch `n − 2` at receiver edge `n`. The slow TT control deliberately tracks `n − 1`. All entries are periods in ps. A dash indicates no measurement.

| Trial | TT two cycles | FF two cycles | SS two cycles | TT one cycle |
| --- | ---: | ---: | ---: | ---: |
| [b1](gates/b1.json) | 3600, 3700 | 2400 | — | 9000 |
| [b2](gates/b2.json) | 3300 | 2100 | — | 9000 |
| [csa2](gates/csa2.json) | 3000, [3050](gates/csa2_3050.json) | 2000 | — | 9000 |
| [csa4](gates/csa4.json) | 3200 | 2000 | 12450 | — |
| [csa5](gates/csa5.json) | 3200 | 2000 | 12800 | — |
| [Hamming wave](gates/hd_raw.json) | — | — | — | 1500 |
| [hd25](gates/hd25.json) | 785, 800 | 490, 500 | — | 1500 |
| [hdall50](gates/hdall50.json) | 900 | 600 | **3900 failed** | skipped |
| [hd25cbm](gates/hd25cbm.json) | 800 | 500 | 3300 | 1800 |
| [tiled2](gates/tiled2_gate.json) | 3580 | 2300 | — | — |

The [`csa4` replay](../../../wave-eda/replay/results/csa4.json) matches 314,960 D transitions across 300,000 bit captures. At SS 12450 ps, the setup and next-wave hold slacks are just 44 and 26 ps. The [`csa5` replay](../../../wave-eda/replay/results/csa5.json) matches 306,986 D transitions and the same capture count. The `csa3` and `tiledcsa4` comparisons are static only.

At TT 3000 ps, `csa2` returned one result every 3 ns after the two-cycle fill, equivalent to 333 million results/s on this stream. At 9000 ps the same circuit took one cycle. [Forcing a two-cycle prediction](gates/csa2_wrong.json) at that period failed on launch 0, bit 9. The [unmodified dot product](gates/dot4_unbalanced.json) at 3963 ps failed on launch 0, bit 2.

The [directional pulse diagnostic](../../../wave-physical/gate/inertial/README.md) flags two `csa2` branches at TT 3000 ps even though the mapped output guard passes. At `_498_/Y` feeding `wp_delay_14_0/A`, the worst rising pulse has 533.905 ps available after uncertainty against 545.645 ps of delay. The first unflagged integer period is 3012 ps at TT and 1853 ps at FF. The TT 3050 ps gate test clears this extra check with 38.260 ps to spare. All three tested `csa4` points clear the same diagnostic, with minimum margins of 459.180, 286.629 and 84.122 ps at TT, FF and SS. The diagnostic ranks cancellation risk. It cannot predict analog pulse rejection or prove that a worst-case transition is reachable.

The [CPU and CUDA replay](../../../wave-eda/replay/results/csa2.json) matched 191,362 D changes and 300,000 bit captures across the original three `csa2` cases. A separate [CUDA stress test](../../../wave-eda/replay/STRESS.md) used the same 6,144 streams of 256 consecutive launches at TT 3000 ps and FF 2000 ps. [Each setting](../../../wave-eda/replay/results/csa2_stress.json) covered 1,572,864 launches with zero sample errors, aperture errors or queue overflows.

The `hdall50` receiver returned 1 instead of 0 on bit 0 for launch 198. The simulator stopped before the queued TT 2000 ps case. The [probe run](gates/hdall50_trace.json) and [replay](../../../wave-eda/replay/results/hdall50.json) identify a 1353.234 ps low pulse at `wp_delay_0_0/A`. The 1485.529 ps falling delay exceeded the pulse width, so the pending fall was canceled and D stayed high.

The [first `tiled2` run](gates/tiled2.json) stopped before simulating FF. VCS reported negative delays on the unconnected outputs of three clock loads. The [second export](gates/tiled2_gate.json) omitted those three arcs at `clkload1/Y`, `clkload4/Y` and `clkload6/Y` while keeping all 40 data receivers. Both settings passed, and the [tile replay](../../../wave-eda/replay/results/tiled2_gate.json) matches all 800,000 D captures.

At 3580 ps TT, `tiled2` yields four results every 3.58 ns, or 1.12 billion dot products/s during uninterrupted launches. It adds 634 µm² over the registered tile. The carry-save repair `tiledcsa4` adds 2207 µm². The directional diagnostic flags branches throughout the static windows of both tiles.

| Tile | Corner | Period (ps) | Flagged branches | Worst pulse margin (ps) | First unflagged period (ps) | Static upper bound (ps) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tiled2 | TT | 3580 | 25 | −206.834 | 3787 | 3592 |
| tiled2 | FF | 2300 | 7 | −124.547 | 2425 | 2336 |
| tiledcsa4 | TT | 3400 | 13 | −131.650 | 3532 | 3513 |
| tiledcsa4 | FF | 2160 | 4 | −36.059 | 2197 | 2190 |

In the [parity sweep](gates/parity_edges.json), Q matched all 16 predicted launch sequences. The D checker caught setup failures 1 ps below each lower bound, at TT 773, FF 490 and SS 3514 ps. The first affected launch was 2967 at TT and FF and 644 at SS. Both endpoints and the point 1 ps above each upper bound passed for this stream. A finite vector set need not exercise the limiting transition.

## Replay and regenerate

From `wave-lab`, run these checks with the sibling checkouts and Python 3.10+. They read the saved timing and gate summaries without EDA binaries or build directories.

```sh
make arithmetic
python3 -B -m unittest discover -s reports/arithmetic
```

[results.json](results.json) pairs each layout with its source, tool versions, router seed, clock loads, area, equivalence checks and input hashes. Each scenario records the limiting pins and slacks at the indicated registered period. The [tests](test_replay.py) recompute bounds from all pin inequalities, check pulse limits and reject changed inputs. Gate summaries retain annotation counts, seed, pin margins, launch comparisons and hashes. The raw traces remain in `wave-physical/build/vcs/run.*/`. Offline replay checks consistency of the saved evidence. A fresh simulation is needed to reproduce the traces.

To regenerate all layouts, set up [OpenROAD and SKY130](../../README.md) and use an empty `wave-physical/build/trials/`. From `wave-lab`, generate the commands from the saved layout list. Each command names its source files, register counts and core size. Tile commands include the additional RTL dependencies. The [trial driver](../../../wave-physical/scripts/trial.py) maps each top, applies the specified edit plan, routes and extracts it, and checks equivalence.

```sh
mkdir -p build
python3 -B reports/arithmetic/replay.py --routes >build/arithmetic-routes.sh
(cd ../wave-physical && bash -e ../wave-lab/build/arithmetic-routes.sh)
make trials
```

The new comparison goes to `wave-lab/build/trials/results.json`. Capture checks the control timing hashes against the frozen inputs. Changes to the mapped branch names or netlist hash require a matching plan.

To repeat the [carry-save gate run](gates/csa2.json) from `wave-physical`, use a fresh gate directory and the [CAE launcher](../../scripts/cae.sh).

```sh
python3 gate/trial.py build/trials/csa2/route/dot4csa_wave csa2 tt:3000:2 ff:2000:2 tt:9000:1
../wave-lab/scripts/cae.sh wave-gate csa2
```

Expect three passing launch checks and three sets of ten D-pin checks. The launcher prints the log directory containing `summary.log` and `pin_checks.json`. To reproduce the pulse margins, use the [diagnostic setup](../../../wave-physical/gate/inertial/README.md) and run `python3 -B gate/inertial/quiet.py build/gate/csa2 tt 3000 --directional`. The tile probes use exports named `tiled2_gate` and `tiledcsa4` with the periods in the pulse table.
