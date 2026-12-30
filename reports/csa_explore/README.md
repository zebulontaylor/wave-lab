# Shortening the carry-save wave

**For the smallest carry-save layout with a tested period at each corner, use `csax_latchleanfix`.** Four rising-edge flops, six high-transparent latches and 15 delay cells bring routed area to 3578 µm². That saves 161 µm² (4.3%) against the registered cut. It needs a corner-specific clock and controlled duty cycle. For a TT-only target, `csax_mux_tt` reached 2900 ps with no intermediate storage.

Each rising edge launches four unsigned 4×4 products. All ten sum bits must reach the output flops together two rising edges later. The [route comparison](routes.csv) separates the arrival spread at each pin from the period range that meets that contract. [Gate results](gates.csv) give the tested periods and launch IDs for failures. Each `csax_` name below identifies its own layout in `wave-physical/build/trials/`.

| Configuration | Area (µm²) | Delays | Clock sinks | TT (ps) | FF (ps) | SS (ps) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Registered cut, static minimum | 3739 | 0 | 64 | 3444 | 2069 | 15682 |
| Original csa5, tested | 5087 | 185 | 42 | 3200 | 2000 | 12800 |
| [mux_tt](plans/mux_tt.json), tested | 3790 | 51 | 42 | 2900 | 1860 | Empty |
| [group_sym_tt](plans/group_sym_tt.json), tested | 3615 | 51 | 42 | 3000 | 1902 | Empty |
| [group_mux_mix](plans/group_mux_mix.json), tested | 4247 | 98 | 42 | 3400 | 2200 | 13600 |
| [latchleanfix](../../../wave-physical/build/vcs/run.73gDG1HK/summary.log), tested | 3578 | 15 | 52 | 3400 | 2000 | 14700 |

The 23 new routed layouts include eight trials without an aligned output bank. The other 15 went through 44 distinct timed gate tests. All 39 tests inside the stricter digital windows passed. Of five tests outside those windows, three passed and two failed. The [bit 4 trace](#a-longer-period-can-lose-the-word) explains both failures.

## Arrival spread on the same inputs

In a [separate gate comparison](../dispersion/matched/README.md), all nine layouts passed 10,000 launches at TT with a 3444 ps clock. For each result, measure the time between the first and last changing bits to settle at the output flops. The 15-delay latch layout narrowed this interval on 8,783 of 9,719 launches relative to `compact_mix2`. The median fell from 659 to 138 ps.

![Output arrivals by bit and by word at 3444 ps](matched.png)

Falling-edge flops held every pin's spread below 59 ps. The low and high bits arrived about half a cycle apart. Both latch layouts beat the falling flops on all 8,941 words with changes in both groups. The [figure collection](../../build/dispersion/carry-save.pdf) also compares the compressor, fork and storage experiments.

With the 15-delay layout, [increasing the period](../dispersion/clock_sweep/README.md) from 3250 to 4050 ps reduces the median from 324 to 37 ps at TT. The latch opening now triggers 97% of final changes on bits 4–9. The 95th percentile first falls below 100 ps at 3978 ps on the 2 ps gate-test grid. The layout has 110 ps left before the digital hold limit there.

![Word spread, latch opening and extra transitions as the clock period increases](clock.png)

Some individual words get wider. On the 97-delay layout at launch 1731, a 2 ps increase lets a glitch cancel a pending rise on bit 8. The [two gate traces](../dispersion/clock_sweep/adjacent/probes.csv) put that rise 547 ps later. This example depends on the digital pulse rejection rule.

![Effect of a late latch input reversal on launch 1731](glitch.png)

## Partial products and compressor choice

The best new unpadded arithmetic groups four partial products of the same multiplier bit and uses a mux to choose the carry. This narrows the widest pin by 167 ps compared with `csa1`. The whole bank gets 182 ps wider. Bit 0 starts 35 ps earlier and the last high bit settles 147 ps later. Two ordinary delay cells on the original design reduce the widest pin by 327 ps. Bit 8 becomes the limiter.

![Routed arrival spans at TT](spread.png)

The [arithmetic variants](../../../wave-array/rtl/csa_explore/dot4csa_explore.sv) use the same three reduction tiers and final addition. `group` puts the four lanes for multiplier bit j together. `sym` counts two pairs, sending a threshold of two to the next column. `mux` changes the split between that threshold and the other carry. With odd parity it selects the incoming threshold. With even parity it selects the AND of the first pair. The threshold never depends on its neighbor's threshold.

The [serial control](../../../wave-array/rtl/csa_explore/dot4csa_control.sv) preserves the original equations and grouping inside the new hierarchy. Remapping that alone increases the widest pin from 3128 to 3839 ps. Each new variant beats the remapped control. Only `group_mux` beats the original. The existing compact arithmetic still leads with 2659 ps. These are single layouts. The difference between equivalent serial layouts is larger than the gain over `csa1`.

## Competing paths at the carry fork

`fork1` delays both loads of `_493_/Y` through one `dlygate4sd3_1`. `fork2` also delays both loads of `_492_/X`. Rerouting the pair lowers the TT internal period floor from 3168 to 2842 ps. In the [fixed-wiring comparison](../../../wave-physical/csa_explore/fork/README.md), the pair gives 2845 ps. At a 3000 ps period the bit 0 capture interval still ends 388 ps before bit 8 opens in that model. A low-transparent latch on the first fork gives 2918 ps, close to the single fixed delay's 2923 ps on the same wiring. A second latch misses setup by 85 ps at that period.

The [transistor sweep](../../../wave-physical/csa_explore/cell/README.md) tests a weak inverter, a switched parallel drive and a restoring inverter. The input always has a DC path to the output. With four assist fingers, 20 fF and an ideal boost at 1600 ps, an early fall takes 439 ps and a late rise takes 161 ps. The 32 fF version narrows the TT crossing span from 1570 to 1235 ps. It loses 13 of 24 short test pulses at TT. None reaches full swing at SS. These short-pulse tests stress the cell separately from the dot-product stream.

Adding 10 or 20 kΩ in series with 20 fF widens the TT span. Adding only 20 fF between the inverters narrows it to 1495 ps. Even this modest change switches the earliest high-bit paths to other branches. With unchanged source arrivals and the original extracted fanout, the capacitor alone and the boosted versions all project to 2804 and 2883 ps at bits 8 and 9. The projections omit changes to upstream loading and the boost clock distribution. Only the two fixed-delay plans here have fresh layouts.

The [delay sweep](../dispersion/saturation/README.md) holds slew and wiring fixed. The earliest path bypasses `_493_/Y` after 232 ps of added delay for bit 8 and 246 ps for bit 9. Delaying both forks can also move a late path, which raises the required period again.

![Earliest and latest carry paths as delay changes on each fork](saturation.png)

## Aligning the results

The first five plans below target 3000 ps at TT with 110 ps requested slack and up to six delay stages per edit. The estimates use the unpadded routes. The table gives the signed Liberty windows **after rerouting**, in ps. The multi-corner plan uses two cell types, targets 3400, 2100 and 13600 ps, and allows four stages. Area includes the clock tree before fillers.

| Plan | Area (µm²) | Delays | TT | FF | SS |
| --- | ---: | ---: | ---: | ---: | ---: |
| [group_tt](plans/group_tt.json) | 3670 | 52 | 2948–3070 | 1812–1976 | Empty |
| [sym_tt](plans/sym_tt.json) | 3864 | 61 | 2872–2997 | 1809–1856 | Empty |
| [group_sym_tt](plans/group_sym_tt.json) | 3615 | 51 | 2901–3110 | 1840–1964 | Empty |
| [mux_tt](plans/mux_tt.json) | 3790 | 51 | 2859–3070 | 1800–1958 | Empty |
| [group_mux_tt](plans/group_mux_tt.json) | 3795 | 55 | 2927–2966 | 1859–1899 | Empty |
| [group_mux_mix](plans/group_mux_mix.json) | 4247 | 98 | 3241–3928 | 2090–2556 | 13313–13923 |

The raw spread leader has only 39 ps between its TT bounds after the first repair. `group_sym_tt` uses less area and leaves 209 ps between its bounds. `group_mux_mix` passes 10,000 two-cycle launches at 3400, 2200 and 13600 ps. It retains 42 clock sinks. The original [csa5](../arithmetic/README.md) uses 185 delays and 5087 µm², and passes 3200, 2000 and 12800 ps.

## Storage on the low and high bits

`low` replaces the last 49 delays of bits 0–3 with four flops that sample at `n+1`. The high six bits still travel directly to `n+2`. Slow-corner setup on bit 3 rules out this split. `low3` keeps bit 3 on the wave and passes the same 3200, 2000 and 12800 ps points as `csa5`. It saves 284 µm² with 37 fewer delay cells.

For the other [storage configurations](../../../wave-physical/csa_explore/storage/README.md), bits 0–3 use rising flops. Bits 4–9 use either high-transparent latches that close at `n+1.5` or falling-edge flops. `latch` and `fall` remove 91 of the 185 delays, but miss SS hold. Three more delays on bits 4–6 restore the SS window. At 50% duty both `latchpad` and `fallpad` pass 3200, 2000 and 14000 ps. The latch version costs 4395 µm² and the falling-flop version 4463 µm².

The `lean` layouts start with six internal delays from `csa2`. They use the same 52 clock sinks and replace most of the delay chains with actual storage. `latchlean` adds one delay to each high bit. `latchleanpad` adds short second delays on bits 4–6. The latter exposed a difference between signed Liberty timing and the digital latch.

### A longer period can lose the word

At SS the rising data hold check at `store_4` is −801.272 ps. The ideal digital latch takes changes right up to closure. On the same launch, increasing the period by 400 ps moves the next word 200 ps closer to that edge. At 14700 ps the latch accepts the next bit. Its Q rises 1368.251 ps after that input change, and the final flop captures 1 instead of 0. All three periods are inside the signed Liberty window of 14200–15264 ps.

| Period (ps) | Launch | Next rise at D relative to closure (ps) | Observed result |
| ---: | ---: | ---: | --- |
| 14300 | 1115 | +169.801 | [10,000 passed](../../../wave-physical/build/vcs/run.9xdqUzs8/summary.log) |
| 14700 | 1115 | −30.199 | [Bit 4 failed](../../../wave-physical/build/vcs/run.0TzXX3X9/summary.log) |
| 15100 | 233 | −122.618 | [Bit 4 failed](../../../wave-physical/build/vcs/run.oEMcRI5Y/summary.log) |

For the digital model we also require the correct D value through the sampling edge, clipping negative setup and hold to zero before applying the same 20 ps uncertainty. That lowers the SS ceiling to 13762 ps, below the 14200 ps floor. The 14300 ps pass therefore describes the sampled words only. The failure shows a mismatch with this digital model. It does not establish what a transistor-level latch would capture near its aperture.

An [isolated transistor replay](../dispersion/latch_race/README.md) captured zero on all three traces. Its nominal switching boundary lay between 675 and 650 ps before closure. Changing the assumed input slopes moved that boundary. The replay uses estimated pin ramps and a schematic latch and receiver.

### Repairing bit 4

`latchleanfix` keeps the second long `dlygate4sd3_1` on bit 4 in place of the short `clkdlybuf4s25_1`. Bits 5 and 6 keep their short second delays. Compare `store_4/D` and `store_4/GATE` near 16,464 ns in the [original trace](../../../wave-physical/build/vcs/run.0TzXX3X9/ss_14700_probe.log) and [repaired trace](../../../wave-physical/build/vcs/run.73gDG1HK/ss_14700_probe.log). On launch 1115 at the same 14700 ps period, bit 4 now rises **952.676 ps after closure**. The [midpoint checks](../../../wave-physical/build/vcs/run.73gDG1HK/midpoints.json) and [output checks](../../../wave-physical/build/vcs/run.73gDG1HK/pin_checks.json) pass for every bit over 10,000 launches per corner.

| Corner | Digital window (ps) | Tested period (ps) | Minimum setup slack (ps) | Minimum hold slack (ps) |
| --- | ---: | ---: | ---: | ---: |
| TT | 3238–4088 | 3400 | 243 | 190 |
| FF | 1960–2564 | 2000 | 61 | 112 |
| SS | 14142–14900 | 14700 | 837 | 100 |

At SS, bit 9 sets the new hold limit. Raising the clock's high fraction to 55% closes the digital SS window. The 45% and 55% cases use static clock shifts. Only 50% duty went through gate simulation.

![Bit 4 latch and slow-corner timing limits before and after the repair](repair.png)

## Reading the measurements

- All timing columns are in ps. TT, FF and SS use SKY130 HD at 25 °C and 1.80 V, −40 °C and 1.95 V, and −40 °C and 1.40 V respectively. Each layout has one extracted RC network. Periods assume a 50% high clock, no extra capture phase and 20 ps uncertainty. The internal floor includes another 20 ps of separation at each mapped combinational output.
- `tt_widest_ps` is the largest single D-pin span, using both polarities and rounding each end outward. For storage experiments it measures the first receiver on each bit. `tt_bank_ps` spans all ten receivers on the same edge. It is blank when different bits use different edges or paths begin at a registered cut. Static extrema can come from different input words.
- `min_ps` and `max_ps` use signed checks. Reversed bounds indicate an empty interval. The registered cut has no upper limit. The `digital` columns intersect the signed windows with the digital sampling constraint. `gate_ps` gives the shortest passing period tested inside that intersection for each new route. The [test table](gates.csv) retains cases outside it, including the two failures. Log IDs refer to `wave-physical/build/vcs/<run>/summary.log`.
- [Yosys](../../../wave-array/formal/csa_explore/check.ys) proved 49 arithmetic properties across seven tops. [RTL simulation](../../../wave-array/build/vcs/run.xFuewnYd/summary.log) covered 10,000 launches on all five new arithmetic variants. At the gate level each pass uses CAE VCS Y-2026.03 with maximum SDF path delays, 10,000 back-to-back launches, comparison to the expected two-cycle result, and D-pin trace checks. Mixed-edge runs also check all ten intermediate pins, both clock edges and Q propagation. The `low` and `low3` simulations check the output bank, with intermediate constraints checked statically.
- These tests use selected streams and individual periods. They exclude local variation, a clock calibration circuit, and analog validation of the full datapath. No wave design here covers all corners at one period. For a single fixed period, the [registered cut](../arithmetic/README.md) covers all three from 15682 ps. The [compact adder](../dispersion/tree_sta/README.md) uses 3342 µm² and admits 2705–3552 ps TT with signed checks. It [passed two-cycle capture](../dispersion/matched/cases.csv) at TT 3100 and 3444 ps, FF 2000 ps and SS 12000 ps.

[Rebuild the trials](reproduce.md) or inspect [the original proposals](../../build/dispersion/carry-save-ideas.md).
