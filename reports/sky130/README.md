# SKY130 wave timing experiment

**Keep the midpoint registers in the dot product and shifter.** Each has a short path that advances the next word before the current result can be safely sampled. The parity tree has a legal two-cycle interval at each of the three simulated cell corners individually. No candidate has one zero-phase period that satisfies all three corners.

## Routed timing

Every input bank launches one word per period. The reference takes one period per registered stage. In the trial, a single combinational region spans two periods. The bounds below use the same launch and capture clock, 20 ps of uncertainty per check and an illustrative 20 ps stability guard at each mapped combinational output. All entries are integer picoseconds. The guard and uncertainty are experiment parameters, not measured variation.

| Region | Cell corner | Reference minimum | Wave lower bound | Wave upper bound | Common-phase floor | Zero-phase window |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Four products | TT | 3963 | 3524 | 587 | 4161 | Empty |
| | FF | 2221 | 2064 | 380 | 2461 | Empty |
| | SS | 18165 | 16213 | 2079 | 18773 | Empty |
| | All three | 18165 | 16213 | 380 | 20472 | Empty |
| Left shifter | TT | 2086 | 2098 | 681 | 2326 | Empty |
| | FF | 1331 | 1327 | 435 | 1484 | Empty |
| | SS | 9869 | 9425 | 2182 | 10494 | Empty |
| | All three | 9869 | 9425 | 435 | 12241 | Empty |
| 64-bit parity | TT | 1012 | 774 | 1029 | 518 | Open |
| | FF | 645 | 491 | 656 | 325 | Open |
| | SS | 4426 | 3515 | 3637 | 3393 | Open |
| | All three | 4426 | 3515 | 656 | 6374 | Empty |

TT is typical at 25 °C and 1.80 V. FF is fast at −40 °C and 1.95 V. SS is slow at −40 °C and 1.40 V. The common-phase floor allows an arbitrary single capture offset shared by the selected corners. It is an optimistic lower bound, without a model of the phase generator, clock pulse limits or the next stage. Even that floor is slower than the reference minimum for all three combined-corner comparisons.

### Why the controls differ

- **Dot product.** At TT the shortest path reaches `sum[0]` through two logic cells, while the slowest reaches `sum[9]`. At 3963 ps the two-cycle hold slack is −3376 ps. Setup has only 3178 ps to trade. Selective balancing must improve their spread by at least 198 ps even if phase is free. At zero phase, increasing the fastest path alone by 198 ps would still fall far short.
- **Shifter.** A path from `shamt[3]` to `result[5]` crosses one NOR gate. At the TT reference period, hold misses by 1405 ps and the internal node `_281_/Y` misses by 12 ps. Adjusting capture phase leaves that internal failure unchanged.
- **Parity.** The launch bits traverse six levels of XOR or XNOR. With a 900 ps period at TT, setup, hold and internal slack are +253, +129 and +413 ps. At 900 ps the fast corner fails hold and the slow corner fails setup. Slowing a fixed two-cycle receiver can let it sample a newer word.

For the exact tests, see [the period solver](../../../wave-eda/timing/README.md). It checks arrival and signed setup or hold requirements per transition and compares the latest transition of one wave with the earliest transition of the next at each internal output.

## Area and cost

| Region | Flops, reference → trial | Pre-filler cell area, µm² | Reduction before repair |
| --- | ---: | ---: | ---: |
| Four products | 74 → 42 | 3791 → 3182 | 16.1% |
| Left shifter | 103 → 69 | 3717 → 3035 | 18.3% |
| 64-bit parity | 73 → 65 | 2167 → 1983 | 8.5% |

OpenROAD reports these rounded design areas after clock tree synthesis and routing. All six layouts have the same die size. The reductions exclude future balancing cells, elastic storage, tags and calibration. They are area budgets for those changes. Neither failing design earns a throughput or power claim. No power measurement was made.

## Reproduce and interpret the result

The [routed comparison](routed.json) and [mapped comparison](mapped.json) contain the tool inputs' hashes, limiting pins and signed slacks at the reference period. These solver inputs preserve the routed bounds with the launch and capture clock paths included.

| Region | Reference | Candidate | Internal outputs checked |
| --- | --- | --- | ---: |
| Four products | [dot4_pipe](dot4_pipe.json) | [dot4_wave](dot4_wave.json) | 281 |
| Left shifter | [sll_pipe](sll_pipe.json) | [sll_wave](sll_wave.json) | 151 |
| Parity | [parity_pipe](parity_pipe.json) | [parity_wave](parity_wave.json) | 63 |

From `wave-lab/`, run `python3 -B -m unittest discover -s scripts` to replay all twelve routed comparisons, including both endpoints of each interval and a 1 ps step beyond each bound. Use [the lab guide](../../README.md) to regenerate the physical builds. The full local reports live in `wave-physical/build/route/<top>/<corner>/`. The per-edge arrivals and margins are in `paths.tsv` and the two limiting register paths are in `critical.rpt`.

The flow used Yosys 0.59+110, OpenROAD v2.0-27801-ge06ca0f5f2 and OpenSTA 2.7.0. Each variant was mapped at TT, placed and routed with the same nominal 130 × 130 µm core inside a 150 × 150 µm die, then analyzed with propagated clocks. Each pair uses independent pin placement. Each top reuses one extracted SPEF for three cell corners. The 10 ns reference clock establishes the STA edge relationships. The period solver calculates the operating bounds.

All six layouts passed the router's connectivity, DRC and antenna checks. No corner reported a maximum slew or capacitance violation. OpenROAD skipped some via enclosure rules without a cut class. The SPEF coverage check accepts only unconnected dummy clock outputs as unannotated drivers. The [routing notes](../../../wave-physical/route/README.md) list the assumptions.

Treat this as a comparative experiment. The local platform has no hot corner in this set, and the screen omits interconnect variation, local variation, dynamic supply noise, external I/O timing and analog pulse rejection. The [open SKY130 PDK](https://skywater-pdk.readthedocs.io/en/main/) is experimental. These results cannot establish silicon yield.

## Functional and timed checks

The functional VCS regressions used `Y-2026.03_Full64` on CAE. The 2×2 tile passed 520 cycles. The five-stage RV32 subset passed 58 commits in 85 cycles, including three load stalls and ten redirects. Its separate shifter bench checked 64 launches. Both RTL benches expect the register-free region to take one cycle. Neither measures the physical latency of the CPU or the array.

The [routed parity bench](../../../wave-physical/gate/README.md) instead applies one word per period to a gate netlist. Each trial checks 10,000 consecutive words against the selected launch index. VCS reported zero SDF annotation errors and warnings for all three corner binaries. The [receiver pin checker](../../scripts/verify_trace.py) independently checked the recorded D value, transition times, launch IDs, sampling interval and final observation time. The [pin summary](pin_checks.json) records the counts and margins.

| Corner | Period | Expected launch on receiver edge n | Words matched | D transitions |
| --- | ---: | --- | ---: | ---: |
| TT | 900 ps | n − 2 | 10,000 | 6,433 |
| FF | 570 ps | n − 2 | 10,000 | 6,811 |
| SS | 3576 ps | n − 2 | 10,000 | 8,509 |
| TT | 2000 ps | n − 1 | 10,000 | 6,433 |

The TT control at 2000 ps exposes the wrong latency for a two-cycle wrapper. At every setting, the alternative one- or two-cycle prediction disagreed on 5035 of the 9998 overlapping comparisons. This distinguishes the launch sequences even though consecutive words often have the same parity.

The test uses propagation-only digital models, maximum SDF arc delays and a 50% duty cycle. The exporter keeps 332 cell arcs and 274 interconnect delays per corner, ending at capture Q. Static timing supplies the setup and hold requirements. The pin checker applies each transition's requirement plus uncertainty, clamping a negative combined margin to zero. It flags changes at the exact capture instant. There are no dynamic metastability or analog pulse checks. Neither the clock setting nor the tested stimulus set is universal.

On the existing GPURTL `tiny` fixture, the CPU and CUDA binaries produced identical aggregate switching traces for four streams of eight cycles. The capture diagnostic matched the eight expected reference samples and caught three changes across a cycle boundary in a separate pulse fixture. The measured parity stream came from VCS. GPURTL still needs a queue for events crossing a cycle before it can reproduce that stream.
