# Three days to test wave pipelining

For the working examples, comparison reports and offline checks, see the
[workspace guide](WORKSPACE.md). This plan describes the original three-day experiment.

Aim for one useful block that accepts independent inputs on consecutive clocks, returns each result two cycles later, and beats its registered counterpart on a stated metric. Keep the 64-bit parity tree as a calibration case. Spend the optimization time on a four-product reduction. Keep the in-order CPU conventional until an execution unit earns a place in it.

The [routed control experiment](reports/sky130/README.md) determines the starting point. At zero capture phase, the parity tree has three separate period ranges. They have no intersection. The unbalanced dot product and left shifter fail in every corner individually. Even with an unrestricted common capture offset, neither arithmetic block can match its baseline's period at the typical corner. Start by changing path delays.

## Working agreement

A launch at edge `n` consumes one input, even when the previous input is still in flight. The candidate has an input register, combinational logic and an output register. The reference also has a midpoint register. Do not stop the receiver to handle a stall. Reserve space before launch, and invalidate killed results when they return. Register validity, tags, exceptions and accumulator feedback outside the region.

Use ordinary synthesizable SystemVerilog and a [port manifest](../wave-eda/frontend/README.md). Keep the physical capture index and phase in the experiment parameters. Zero-delay RTL represents the candidate's output after one cycle. Model two-cycle control using the registered reference or an explicit verification wrapper. Never add synthesizable delays to manufacture two-cycle behavior. If a language feature blocks elaboration, lower it to the existing Yosys interface first. Revisit syntax only after two real designs need the same unsupported scheduling or channel rule.

One agent owns each row below. Work from the five sibling checkouts. Agents can run their own fixtures immediately. Give each physical variant its own worktree or build directory. Only lane C reruns the shared `wave-physical/build` flow. Keep trial manifests, seeds, netlist hashes and tool versions with each comparison. Use one agreed baseline per design and do not replace failed runs with a different corner set.

## Parallel assignments

| Lane and write scope | First independent task | Deliverable and acceptance test |
| --- | --- | --- |
| A · Region selection · `wave-eda/frontend` | Use the three passing manifests and each registered counterpart as a rejection case. | Emit launch-to-endpoint bit mappings for the mapped netlist. Detect an inserted register, combinational bypass, enable, latch, loop and second clock. Require every nominated bit to be accounted for. |
| B · Timing and repair · `wave-eda/timing` and new `balance/` | Start from the [frozen routed inputs](reports/sky130/). Rank short branches using each pin's early deficit and remaining late slack at the baseline period. | Produce a proposed list of branch buffers or cell sizes with before/after slack by corner. Recheck shared fanout and internal outputs. Reject an edit if it hides a missing arc or fixes hold by breaking setup. C makes the physical edits. |
| C · Layout and extraction · `wave-physical/scripts` and `route/` | Reproduce the six reference routes. Add one deliberately delayed branch in a separate build to verify the path and units. | Map once per variant. Place, build clocks, route, extract and regenerate all corner JSONs after every accepted edit. Reject changed inputs, lost annotation, electrical violations or unexamined clock-pulse limits. Report cell area before fillers and the delay-cell count. |
| D · Continuous replay · `wave-eda/replay` | Keep the existing GPURTL checkout intact. Start with the pulse fixture, then a path whose event lands two periods after launch. | Implement a CPU event queue that keeps future events, pending inertial cancellations and prior values across boundaries. Compare pin transitions and capture IDs with E. Only then port to CUDA. Test overflow explicitly. Benchmark matching work, including packing and transfers separately. |
| E · Timed validation · `wave-physical/gate` | Use the routed parity control. Check the correct launch index at each destination clock edge. Cross-check a delayed event, a narrow pulse, and a known wrong index. | Save per-corner annotation coverage, stimulus seed, first bad launch and gate trace. Sweep the two sides of the legal interval, including a long period. A mismatch inside the interval stops promotion. Investigate simulator resolution, pulse filtering and missing arcs before trusting D. |
| F · Dataflow · `wave-array/rtl`, `tb/`, `formal/` | Keep the existing 2×2 streaming tile as the arithmetic reference. Try one carry-save reduction or split low/high result cones to reduce delay spread. | Preserve the full unsigned 10-bit sum. Prove transaction equivalence, then test consecutive products, carries, zeros and bubbles. Route one winning kernel before replicating. A nearest-neighbor array must align row and column tokens and preserve registered accumulator feedback. |
| G · Elastic control · `wave-array/elastic` | Exercise the existing reserved-slot boundary at both latencies. Add an integration bench with two launches followed by a long stall, reset and drain. | Prove no overflow, duplicate, loss or reordering within the stated bound. Measure storage, latency and readiness on full release. If clock domains change, characterize a bundled-data request and acknowledge path with real storage. |
| H · Processor · `wave-rv32` | Run the five-stage reference and preserve the commit trace. Use `sll_pipe` to model a two-cycle unit. Align destination, PC, valid and kill with every accepted operation. | Compare commits and memory transactions with the reference through RAW dependencies, wrong-path stores, redirects and stalls. Gate physical replacement on C and E. Measure cycles per program as well as clock period. |

The integrator owns `wave-lab`, the run matrix and the CAE launcher. Lanes D and E agree on absolute times in fs, launch IDs, signal names, expected bits and unknown values. B and C share the [timing input contract](../wave-eda/timing/README.md) in integer ps. A, F and H agree on module ports before starting a new variant. Resolve interface changes in those files before another lane consumes them.

## Day 1 — establish the reference and locate the failure

1. Run `make check`, `make compare`, `make replay` and the CAE tests from `wave-lab`. The [lab guide](README.md) lists prerequisites. Use the frozen inputs if rerouting is in progress. Recheck one passing range and one rejected endpoint independently.
2. Have B and F inspect `dot4_wave` at 3963 ps, the typical-corner reference period. The short path to `sum[0]` needs 3376 ps more hold margin at zero phase. The longest path has 3178 ps setup slack. Padding every output equally cannot close that gap. Find where short and long paths diverge. H can work independently on retirement behavior.
3. Have C record every clock, cell and interconnect assumption. Have D and E agree on the first counterexample that spans a period boundary. Preserve the unmodified parity and arithmetic results as controls.

**Decision at the end of day 1.** If even the parity control fails at its predicted interior settings, prioritize annotation and capture alignment. If parity passes and arithmetic fails, spend the next day balancing the dot product. If only a slow-corner path lacks margin, examine that corner's transitions and load before changing the architecture.

## Day 2 — change the netlist and try to break it

1. Compare the original dot product with no more than two first-pass repairs, one logic change from F and one branch-specific change from B. Re-extract each. Rank by worst setup, next-wave hold and internal separation at matched throughput. Include a retimed or alternative-cut baseline if it wins.
2. Run D and E on the best surviving case. Start with alternating zero/full-scale, walking bits and opposing transitions at reconvergent inputs. Add at least 10,000 consecutive deterministic launches per selected operating point and record the first discrepancy. A passing vector set supplies evidence for those transitions only.
3. Test whether the **same** physical period and phase work in every corner. If the intersection is empty but individual windows exist, model a real clock divider, delay code or tracking strobe. Sweep discrete settings with jitter, quantization and drift. Drain before switching. Keep per-corner tuning in a separate result column until a controller can select it.

**Decision at the end of day 2.** If one corner has no internal separation at the target rate, a capture delay alone cannot repair it. Rebalance, increase spacing or retain a real register. If no change beats the baseline after including delay cells, preserve the counterexample and switch to a smaller balanced subregion. If the only issue is downstream stalling, use the reserved-slot boundary. A Sutherland micropipeline is an option at a storage boundary when local handshakes are valuable. It still needs a matched control delay and safe acknowledgement.

## Day 3 — demonstrate the strongest supported result

- **If the dot product passes**, replay the 2×2 tile with consecutive independent operands. Time the replicated layout again. Test stalls and reset using G. Report completed tile results per second and latency through the entire wrapper. Interleave independent accumulations if feedback takes more than one cycle.
- **If only parity passes per corner**, show the period sweep, the wrong capture at a slower clock and the cost of calibration. Package the smallest failing arithmetic branch as an EDA regression. Keep the registered arithmetic implementation.
- **If a CPU unit passes**, substitute it behind the tested two-cycle interface. Require identical program results and ordered retirement. Count stalls, flushes and wasted operations. Otherwise report the functional core and separate unit results. Do not call it a wave-pipelined CPU.
- **Only after in-order integration**, try one tagged fixed-latency function unit in an out-of-order harness. Reserve writeback bandwidth, carry a reorder-buffer index and generation, and drop stale completions after a flush. Keep rename, wakeup, selection, bypass, memory ordering and retirement registered. A full out-of-order core is outside this three-day target.

Compare **completed useful results per second**, wall-clock latency, sequential and combinational area, clock-tree load and energy per useful result. Use identical arithmetic, traffic and stalls. Include delay cells, tags, FIFO, capture clocks, retries and calibration. Estimate energy only with matched switching activity and a power model. Report the measured overheads even when they erase the gain.

## Moving beyond SKY130

The local screen varies three cell libraries with a single extracted RC network per layout. Add a hot corner, min/max interconnect, clock duty and skew variation, realistic loads and local variation before selecting an operating range. Check the worst reconvergent cones with transistor-level pulse tests if the model is available. Use [LibreLane's corner guide](https://github.com/librelane/librelane/blob/main/docs/source/usage/timing_corners.md) to keep process, voltage, temperature and interconnect scenarios distinct.

For a second technology, repeat the same arithmetic and constraints with new mapping, placement, clocks and extraction. Compare normalized timing span, launch interval relative to the best pipeline, hold repair area and energy at equal throughput. A predictive library such as [ASAP7](https://asap.asu.edu/) can test sensitivity. Its results do not establish manufacturability. See [the research memo](research/feasibility.md) for measured silicon and CPU precedents.
