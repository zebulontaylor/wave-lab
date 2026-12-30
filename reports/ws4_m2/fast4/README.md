# Fast M2 on the 4×4 array

Use `WS4_M2_FAST` for the four-column variant. At a **1.50 ns** launch interval it accepts a new vector every clock for **10.67 GMAC/s** peak. The routed array meets nominal TT timing there. With ±5% on-chip variation (OCV), the estimated TT window is **1.6825–2.8597 ns**. One internal replica generator drives all four dots, each of which produces E0 and E1 locally. The array has no external pulse inputs. The default build still selects v4.

The [compressor experiments](../three/README.md) compare path balancing, two more self-generated pulses and a Dadda tree in the same five-cycle shell.

## Matched routed timing

Both layouts use nominal extracted RC, SKY130 HD TT at 1.80 V and 25 °C, 100 ps clock transition and 20 ps uncertainty. Peak rates assume 16 useful 4-bit MACs per clock with weights resident. Loading weights, bubbles and the four-column output drain can reduce sustained throughput.

| Internal streaming metric | v4 | Fast M2 | Change |
| --- | ---: | ---: | ---: |
| Minimum nominal launch interval | 2.534 ns | 1.393 ns | −45.0% |
| Peak at nominal timing limit | 6.31 GMAC/s | 11.48 GMAC/s | +81.9% |
| Minimum interval with ±5% OCV | 2.800 ns | 1.683 ns | −39.9% |
| Peak at ±5% OCV timing limit | 5.71 GMAC/s | 9.51 GMAC/s | +66.4% |
| Routed cell area | 30,264 µm² | 37,726 µm² | +24.7% |
| Clocks from last input to first output | 12 | 15 | +3 |

The [v4 nominal](v4/tt.json) and [v4 OCV](v4/ocv.json) results use the same checker as the [fast nominal](tt.json) and [fast OCV](ocv.json) results. The older 2.425 and 2.682 ns v4 numbers covered the pulse schedule and shell estimate. The single-cycle path from `u_rt` through the slot mux to the accumulator raises both limits when checked with the receiving register's clock and library setup time.

| Fast M2 lower bound at TT | Nominal | ±5% OCV |
| --- | ---: | ---: |
| E0 hold against the next launch | **1,393.2 ps** | 1,530.4 ps |
| E1 hold against the next launch | 1,386.4 ps | **1,682.5 ps** |
| Three-cycle capture estimate | 1,387.7 ps | 1,455.4 ps |
| Compressor register path | 1,379.6 ps | 1,448.3 ps |
| Read selector to register | 1,144.4 ps | 1,304.3 ps |
| Shell register path | 1,205.1 ps | 1,305.6 ps |

The combined check keeps the conservative three-cycle estimate along with the explicit destination-register checks. At nominal TT, 1.35 ns misses by 43.2 ps. At ±5% OCV, 1.50 ns misses by 182.5 ps. In that case the next wave can reach the second latch bank before the previous pulse closes. Further improvement requires delaying the fastest branches without consuming the remaining E1 setup margin.

## What changed

- The [compressor](../../../../wave-physical/ws4_m2/fast.py) registers two intermediate cuts of 47 and 22 bits per column. The last cut still uses 15 pulse latches followed by two 10-bit static slots. Short branches have 37 delay cells per column to prevent data overtaking the preceding launch.
- The [replica chain](gen_meta.json) uses 8 stages to E0 and another 12 to E1. Two inverters delay the write toggle. An 8× driver distributes the read toggle to the four columns. The [4× driver](weak_driver_1500.json) missed two setup samples at 1.50 ns. A [6× trial](slow_read/ng1475.json) with the stronger E0 gate also missed two setup samples at 1.475 ns. The current route preserves at least 24 ps of register hold margin with the faster read transition.
- The [array](../../../../wave-array/rtl/ws4/ws4_m2_array.sv) registers each selected dot before accumulation. Its tags follow the five-cycle pipeline. The [drain](../../../../wave-array/rtl/ws4/ws4_m2_fast_shell.sv) uses local select registers and returns one 16-bit sum per clock for four clocks. Space final beats at least four cycles apart to retain every column.

## What the checks cover

The generator, dot, array and separate four-dot fixture [routed](route.log) with zero OpenROAD DRC and antenna violations and connected VDD/VSS. The [array summary](summary.json) excludes fillers, taps, decaps and diodes. The [route hashes](route.sha256) identify the [archived netlists, layouts and parasitics](routed.tar.xz).

[OpenSTA](../../../../wave-physical/ws4_m2/check_fast.py) intersects the two slot windows with [register setup, hold and overwrite checks](../../../../wave-physical/ws4_m2/audit.py). All 16 libraries have a usable interval at ±5% OCV and 1× RC. The clock must follow the corner and stay within the interval. For example, FF at 100 °C and 1.95 V allows 0.942–1.641 ns, while SS at 100 °C and 1.60 V requires 3.080–5.584 ns. The narrowest latch setup margin is 4.9 ps in slot 0 at FF, 100 °C, 1.95 V. The minimum register hold margin is 24.0 ps. Each row's `passed` checks its own interval. The nested `audit_at_1500_ps` evaluates the register paths at a fixed period. These checks cover internal streaming timing. External I/O timing, RC extremes, and full-array transistor simulation remain unverified.

The [extracted ngspice test](../../../../wave-physical/ws4_m2/spice_cluster.py) models the generator, cluster clock tree, one outer dot and the input stages of its three neighbors. It drives ordinary clock, reset, weight and data inputs. It samples the ten output bits 100 ps before and 80 ps after the fifth local clock edge following each launch, with 12 fF per output. This fixture excludes the accumulator and drain. The reported `min_csa_setup_slack_ps` measures how far before the local edge the output last crossed the 10% or 90% rail threshold. Subtract 100 ps to compare it with the early sample.

| Extracted fixture at 1.50 ns | Setup / hold words correct | Margin to early sample | Minimum E0 / E1 pulse width |
| --- | ---: | ---: | ---: |
| [TT, 25 °C, 1.80 V](ng1500.json) | 8/8 and 8/8 | 47.1 ps | 297.9 / 257.7 ps |
| [FF, 100 °C, 1.95 V](ngff1500.json) | 8/8 and 8/8 | 623.3 ps | 208.4 / 166.2 ps |

Both tests used nominal RC without a mismatch offset. The directed vectors include 511 ↔ 512, which flips all ten output bits. The write slots alternated throughout each trace. The 1.393 ns lower bound is an STA estimate. The extracted tests establish the 1.50 ns point for these vectors.

An earlier layout reached [1.386 ns in nominal STA](weak_e0/tt.json) and passed the [1.45 ns TT vectors](weak_e0/ng1450.json). At [FF, 100 °C, 1.95 V](weak_e0/ngff1450.json), E0 peaked at 1.637 V against the required 1.755 V. All eight words were correct, but the pulse failed the amplitude check. The selected layout doubles the E0 NAND drive strength and retunes the replica chain. E0 now peaks at 1.981 V at the fast test point.

## How to reproduce the checks

From the workspace root, run the saved-result check, RTL proofs and CAE regression.

```sh
python3 -B wave-lab/reports/ws4_m2/fast4/check.py
wave-array/formal/ws4/fast.sh
(cd wave-array && yosys -s formal/ws4/check_m2_fast_drain.ys)
(cd wave-lab && ./scripts/cae.sh wave-m2-fast)
```

The [testbench](../../../../wave-array/tb/ws4_m2_fast_tb.sv) compares the array with a latency-matched reference and a numerical scoreboard. [CAE VCS](simulation.log) checked 4,004 output words over 13,421 cycles, including wraparound, bubbles, back-to-back four-beat matrices and cancellation of a pending drain. The reference drain emits two existing constant-index warnings at `ws4_macro.sv` lines 207–208. The [30-step bounded check](../../../../wave-array/formal/ws4/check_m2_fast.sv) starts with four reset/load edges and a valid first beat. Separate induction checks the drain. ABC checks the combinational dot with storage bypassed, and the generator checks the register depth on every path.

For a fresh layout, use the [lab environment](../../../README.md) with the compact dot input at `wave-physical/build/trials/compact1/dot4compact_wave/mapped.json`, the 16 SKY130 HD Liberty files and the cached SKY130 SPICE models. The run used Yosys 0.59+110, OpenROAD v2.0-27801-ge06ca0f5f2, OpenSTA 2.7.0 and ngspice 45.2. Choose an unused output path. Run physical jobs one at a time.

```sh
cd wave-physical
out=build/ws4_m2/fast4_repeat
python3 -B -m ws4_m2.fast "$out" --cluster
python3 -B -m ws4_m2.check_fast "$out"
python3 -B -m ws4_m2.spice_cluster "$out" "$out/ng1500" --period-ps 1500
python3 -B -m ws4_m2.spice_cluster "$out" "$out/ngff1500" --period-ps 1500 \
    --n-corner ff --p-corner ff --vdd 1.95 --temp 100
```

To replay timing and SPICE without routing, replace the `ws4_m2.fast` command above with `mkdir -p "$out" && tar -xJf ../wave-lab/reports/ws4_m2/fast4/routed.tar.xz -C "$out"` in a fresh directory.

To repeat the baseline measurement, use a fresh directory with `gen` and `dot` links to the v4 macros and an `array4` link to `v4_array4`. Run `ws4_m2.check_fast` on that directory. This keeps the original physical results intact.
