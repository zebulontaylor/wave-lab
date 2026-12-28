# Where wave pipelining can pay off

Start with the four-lane unsigned dot product. When extending it to a systolic array, register the accumulator and the links between processing elements. Test the RV32 left shifter alongside it because some shift controls can reach the output through very few gates. Can either block accept independent operands every cycle and capture each result two cycles later with no register in between? If so, do the saved registers pay for balancing, capture timing and buffering?

## What previous designs demonstrated

| Evidence | Result | Design implication |
| --- | --- | --- |
| [Kra and Teman, ISCAS 2022](https://confcats-event-sessions.s3.amazonaws.com/iscas22/papers/2320.pdf), measured 65 nm CMOS | An eight-lane 8-bit dot-product accelerator ran at 1 GHz at 1.2 V, delivering 8 GMAC/s. Throughput was similar to the retimed reference. The authors report 28–50% less power across the tested switching activities. | They used custom capacitive loads and swept 128 capture-delay settings. Budget that circuitry before projecting savings. The two RISC-V cores on the chip were separate from the accelerator. |
| [Horel and Lauterbach, UltraSPARC-III](https://cseweb.ucsd.edu/classes/wi13/cse240a/pdf/03/UltraSparc_III.pdf#page=7), processor design | Instruction SRAM access spans two cycles without intermediate registers. Prediction and translation run in parallel, then a later stage decides whether to redirect fetch. | A processor can use waves inside a bounded block while keeping control decisions at its edges. |
| [Nowka and Flynn, ISCAS 1995](https://doi.org/10.1109/ISCAS.1995.523889), simulation | A 1 µm CMOS vector unit used waves in its registers, multiplier and adder. The paper reports simulation above 300 MHz while fabrication was underway. | This is a precedent for composing units. It gives no measured clock target for a scalar or out-of-order core. |
| [Kra, Noy and Teman, DATE 2021, figs. 6–7](https://past.date-conference.com/proceedings-archive/2021/pdf/1624.pdf#page=4), post-layout analysis | Their 65 nm fast corner had about half the slow corner's delay spread. At the slow corner, 1 GHz left little margin and 833 MHz allowed several capture settings. | Plot valid capture settings against period in each corner. A single best frequency hides the sensitivity to variation. |

## Test the capture window

For a launch at time zero, let `T` be the interval between launches and `C = kT + phase` the intended capture time after `k` cycles and a signed offset. Positive phase delays capture. Include launch clock-to-Q and the data path in the earliest and latest arrivals. Budget uncertainty `u` once per check and a minimum stable time `guard` at each internal node.

```text
late + setup + u <= C <= T + early - hold - u     at every capture D pin
late - early + guard + u <= T                     at every internal node
```

The upper limit comes from the **next** launch, just one period later. For fixed phase and `k > 1`, slowing down can break hold. [Gray, Liu and Cavin](https://doi.org/10.1109/43.298035) derive the separate operating regions. [Burleson et al., §II](https://www.cs.princeton.edu/courses/archive/fall01/cs597a/wave.pdf) explain why the internal stability requirement matters.

The synthetic fixtures in `wave-eda/timing/examples` illustrate the difference. All entries below are in ps with `k = 2`. Negative slack fails.

| Fixture | T | Phase | Setup slack | Hold slack | Internal slack |
| --- | ---: | ---: | ---: | ---: | ---: |
| `balanced.json` | 525 | 0 | 50 | 25 | 65 |
| `balanced.json` | 600 | 0 | 200 | −50 | 140 |
| `collision.json` | 525 | 0 | 50 | 25 | −35 |
| `collision.json` | 580 | −50 | 110 | 20 | 20 |

In `collision.json` at 525 ps, changing the capture edge cannot separate the waves at `merge/Y`. Increasing the spacing to 580 ps lets that node settle. Advancing capture by 50 ps then protects hold. Run this from `wave-eda/` to reproduce the last row and its 560–600 ps legal period range.

```sh
python3 timing/window.py timing/examples/collision.json --cycles 2 --period-ps 580 --phase-ps -50
```

For a fixed clock, require one implementable setting across all intended process, voltage and temperature corners. Include the actual clock path at each corner. For calibrated capture, require a reachable delay code in each operating condition, margin for drift between calibrations and a way to drain the block before changing codes. Neither approach fixes a negative internal margin at the chosen launch rate.

## Decide where to put a handshake

[Sutherland's micropipelines, figs. 17–19](https://arc.cecs.pdx.edu/wp-content/uploads/2023/04/Sutherland_Micropipelines_TuringAward_ACM_1989.pdf) use event-controlled storage and delay the request long enough for the associated data to arrive. [Hauck, Garg and Huss](https://cecs.uci.edu/~papers/compendium94-03/papers/1999/glsvlsi99/pdffiles/glsvlsi99_038.pdf) simulated a related design with multiple waves and a forward request but no acknowledgement inside the pipeline. That interior cannot absorb arbitrary stalls.

Use elastic buffers when a consumer can stall. Reserve a result slot for every accepted launch. Stop accepting when queued results plus outstanding reservations fill the buffer. Keep sampling on schedule through stalls. Test a stall immediately after consecutive launches and a flush before the first return. A per-operation handshake that waits for output capture before allowing the next launch eliminates overlap. If timing fails inside the logic, split it at a real storage boundary or rebalance the offending paths.

## Three-day decision

1. **Screen both blocks.** Compare `dot4_wave` and `sll_wave` with their registered counterparts. Record the limiting pins and slack at the same launch rate. If a short branch limits hold, pad only that branch and recheck every corner after routing. Adding delay after a shared merge can also slow the longest path.
2. **Try to break the routed candidate.** Use continuous gate simulation for consecutive launches. Add GPU replay after the engine preserves events across cycle boundaries. Alternate all-zero and maximum products, cross carry boundaries, and alternate shifts by 0 and 31. Check the expected result from launch `i` at capture `i + k` and inspect transitions around that edge. Confirm suspect traces with finer time resolution and annotated gate simulation. Clean sampled traces cover only those inputs and time bins.
3. **Scale only a passing block.** Measure completed results per second, area and energy per useful result at matched throughput, including control and buffering. In a systolic array, align operands at each neighbor. If feedback takes two cycles, interleave two independent accumulations or accept one update per chain every two cycles. For RV32, keep destination tags and validity aligned through stalls and redirects. Try out-of-order issue only if independent instructions can hide the latency and squashed results cannot write a reused destination.

Report normalized window width `(Tmax − Tmin) / T` and minimum slack divided by `T` when comparing technologies. Re-extract wires and clock paths, then vary local delays as well as global corners. [IBM measured local path variation in 14 nm FinFET silicon](https://research.ibm.com/publications/a-statistical-critical-path-monitor-in-14nm-cmos). A run with [ASU's predictive ASAP7 kit](https://asap.asu.edu/) can test sensitivity to a different library and wiring model. Foundry yield and actual power savings still require silicon measurements.
