# Compile a surfing block from registered RTL

Run the [block driver](../../scripts/surf_block.py) from `wave-lab` with
the five sibling checkouts. A single command can prove the logic, generate
known answers, place and route the circuit, select launch and read timing,
and test that choice on different input words. Each run prints a fresh
directory under `build/surf_block_*`. Use `--out NEW` to choose one.
For larger examples, [compare registered arithmetic or compile an FEC syndrome](STREAMING.md).

## Start with a placement

Use Python 3.10+, Yosys with ABC and a C++17 `g++`. This command stops
before OpenROAD or circuit simulation.

```sh
python3 -B scripts/surf_block.py --example --auto --stop-after place
```

The [example RTL](../../../wave-array/rtl/small_hd.sv) computes four
Hamming distances between corresponding three-bit groups of two operands.
The [manifest](../../../wave-eda/frontend/small_hd.json) selects
`small_hd_wave`. Its 24 input and eight output bits bound a combinational
region. Control and other state stay outside it.

Open `mapping.json` for the candidate costs, reasons for excluding a
candidate, selected mapping and proof method. `--auto` compares supported
[logic rewrites and relay schedules](../../../wave-eda/surfing/lower/),
then compares legal placements using an estimated wiring cost. The
[placement report](../../../wave-physical/surfing/compile_route/README.md)
in `layout/preflight.json` breaks the footprint down by logic, I/O and
timing cells. Read `layout/placement.tcl` for the actual poses.

Use `--score energy` with `--auto` to rank graphs by a
[supply energy estimate](../../../wave-eda/surfing/energy/).
The ranking uses nominal wire loads at TT, a 720 ps period, 360 ps high
time and a +70 ps data offset. By default it uses Folded measurements.
Add `--weak` to use [Weak arithmetic measurements](../../../wave-eda/surfing/energy/README.md#weak-arithmetic)
for both mapping and launch replication. Use the transient results to
compare actual bursts at the selected period and wiring.

## Search from RTL

To compare implementations of an eight-bit adder, start with a placement
preview. The second command runs the full search with clocked I/O and
extracted wires. It needs [OpenROAD and `SKY130HD`](../../../wave-physical/route/README.md),
`flock` and [ngspice with KLU](../../../wave-physical/surfing/README.md#reproduce-the-isolated-gate-and-six-stage-control).

```sh
python3 -B scripts/surf_block.py --explore --rtl ../wave-eda/surfing/lower/add8.sv --stop-after place
python3 -B scripts/surf_block.py --explore --registered --routed \
  --rtl ../wave-eda/surfing/lower/add8.sv
```

Supply all RTL sources after `--rtl`. The [front end](../../../wave-eda/frontend/README.md#infer-the-port-manifest)
infers one top module and all its data ports in declaration order. If
several modules could be the top, name one with `--top NAME`. Both
register banks need a single common rising-edge clock. Keep reset,
enable and intermediate state outside the combinational region. Each
input bit must reach an output. Check the inferred ports in `manifest.json`.

By default, each output bit needs a gate between the two banks. If some
bits are [registered copies](../../../wave-eda/surfing/lower/README.md#registered-copies),
such as the low bit of `x + (y << 1)`, add `--allow-bypass` to `--auto`
or `--explore`. The compiler identifies these bits, inserts pulse relays
and records each chain under `bypasses` in the candidate's `mapping.json`.

The driver copies the compiler into `compiler/` and freezes both search
plans in `policy.json`. The structural check in `preflight.json` inspects
the gates feeding the selected outputs. XOR, XNOR, inverter and buffer
networks use the [affine search](STREAMING.md#prove-a-linear-syndrome-update).
Other supported gates select the ordinary arithmetic search.

1. Prove the supported [graph choices](../../../wave-eda/surfing/lower/EXPLORATION.md)
   and remove duplicates. The choices vary the arithmetic, relay
   schedule, number of transmitters and where each receiver taps the
   graph. `ranking.json` lists area, depth and estimated TT core energy.
   Area includes the HD banks with `--registered`. Energy excludes them.
   Use `--max-area-um2`, `--max-depth` or `--max-energy-fj` to set limits.
2. Promote up to two graphs by default. Set `--budget N` for one to six.
   Two graphs differing only in an unused capture lead limit share a
   budget slot. Both keep their proof records and distinct hashes.
   Each selected graph gets an optimized placement with a congestion check,
   one routing attempt with `--routed` and the same training words.
   If any selected graph needs at least 1,000 physical cells, all trials
   also compare a placement grouped by shared operands. Use `--partition`
   to include this alternative on smaller designs.
   `--route-seconds` caps total OpenROAD solver time at 1,800 seconds by
   default. See `run.json` for rejections and `trials/` for each layout.
3. Train timing separately for each circuit. With `--registered` this
   includes a common input phase, launch period and capture latency.
   The [comparison](../../../wave-physical/surfing/compile_route/contenders.py)
   prioritizes the fastest passing period, then considers timing margins
   and physical costs. `comparison.json` records the measurements.
   A difference between candidates can reflect both circuit and clock changes.
4. Freeze `choice.json`, recheck the compiler, hardware and training
   evidence, then test that choice once on disjoint inputs. Read
   `qualification/` for details and `summary.json` for a passing result.
   A failed holdout ends the search.

Use `--weak` to run the same search with Weak arithmetic cells. The
ranker uses the matching widths and TT probes. `--max-energy-fj` limits
the projected core energy. Set `--max-measured-pj` for a separate
limit on the measured energy per useful launch in each burst.
It counts startup, clocked drain and any registered boundary cells.
Training over the limit removes a candidate. A holdout over the limit
rejects the frozen choice, even if the electrical tests in
`qualification/` passed. Check the top-level `run.json` for the verdict.

Stop after `graph`, `place` or `route` to inspect the highest ranked
surviving graph before timing tests. Use `--stop-after train` to reserve
the final test for [a later run](#interpret-the-result) with
`--from-training`. Omit `--routed` for estimated wiring.

## Use a new block

For a single implementation, use `--auto`. Supply a [region manifest](../../../wave-eda/frontend/README.md#define-the-region)
to set the port order explicitly or select a subset of the data paths.
This command generates training inputs and estimates the loaded pulses
with PyTorch on the CPU.

```sh
python3 -B scripts/surf_block.py --auto --stop-after screen \
  --manifest ../wave-eda/surfing/lower/add8.json \
  --rtl ../wave-eda/surfing/lower/add8.sv
```

For transistor simulation, install ngspice with KLU and `flock`. The
[first run](../../../wave-physical/surfing/README.md#reproduce-the-isolated-gate-and-six-stage-control)
fetches pinned SKY130 models. With the [OpenROAD environment](../../../wave-physical/route/README.md)
configured, run the complete flow including extracted wiring.

```sh
python3 -B scripts/surf_block.py --auto --routed \
  --manifest ../wave-eda/surfing/lower/add8.json \
  --rtl ../wave-eda/surfing/lower/add8.sv
```

Omit `--routed` to simulate the core with lumped wire loads. Placement
still runs and reports area. Use `--route DIR` with the original
`layout/` directory to reuse an audited route. The driver verifies the
graph, ports, cell assignments and extracted network before simulation.
You can supply different vectors on the same hardware. Changing the
selected graph or cell family requires a new route.

Use `--weak` to try weak-assist arithmetic cells with either I/O mode.
The driver ranks those graphs by cell count unless you select energy.
This command proves the graph and records `weak-energy` in `mapping.json`.

```sh
python3 -B scripts/surf_block.py --example --auto --weak --score energy --stop-after graph
```

The other graph scores, `--screen` and `--assembly` require
different cell models or layout views and cannot be combined with `--weak`.

To select timing inputs gate by gate, pass the proved graph under
`logic/` from `--stop-after graph` and your two bursts to the
[FAST search](../../../wave-physical/surfing/compile/README.md#select-which-gates-receive-fast).
The [four-product example](../../../wave-physical/surfing/compile_dot/fast/README.md)
compares the same launch rate with and without relay removal.

### Include clocked I/O

Add `--registered` to place SKY130 HD input latches, capture registers and
their clock buffers with the generated core. Set `SKY130HD` as in the
[OpenROAD setup](../../../wave-physical/route/README.md). Placement needs
the standard-cell LEF even when you stop before routing. For instance,
compile the RV32 add/subtract region with extra transmitters allowed for
high-fanout bits.

```sh
python3 -B scripts/surf_block.py --auto --registered --duplicate --stop-after place \
  --manifest ../wave-rv32/surfing/exec/operation.json \
  --rtl ../wave-rv32/surfing/exec/operation.sv
```

The `design` section in `run.json` distinguishes logical input bits,
launch rail pairs and placed transmitters. A dual transmitter drives two
pairs from one bit. The extra pairs leave the vector format unchanged.
With `--duplicate`, use `--capture-lead 1` or `--capture-lead 2` to let
the mapper remove up to that many final relay levels at some receivers.
The electrical check still requires a common read for all outputs.
Use `--routed` for a [mixed layout](../../../wave-physical/surfing/compile_io/ROUTING.md).
An existing core-only route lacks the registered boundary.

With `--registered --auto`, the driver uses measured transitions to choose
one capture latency and period in up to three training trials. Use
`--max-trials N` to change that limit. By default the first period comes
from the corner. For example, `--registered --auto --period 810` starts
at 810 ps. If that trial fails, the scheduler can propose another period
from the measured timing margins. The same hint works with registered
`--explore` and must be at least 240 ps. Without automatic selection,
`--period` specifies a single trial. The selected timing goes into
`registered/frozen.json` before the holdout. See `registered/schedule.json`
for both bursts and the trial history. The registered flow uses these
files in place of the asynchronous read plan and audit below. It counts
the energy of the extra drain clocks and divides by useful launches.

Add `--balance` to `--registered --auto` to let the
[capture selector](../../../wave-physical/surfing/compile_io/schedule.py)
adjust one external data phase for the entire bank. It estimates a
phase on a 5 ps grid from the measured launch margins and requires at
least two simulation steps of launch reserve on both bursts. Inspect
`launch_slack_ps` and `capture_margin_ps` in `summary.json`.
The clock checks include rise and fall times at drivers and sinks.
An incomplete pulse, low peak or missed reset inside the circuit can
reject an otherwise correct answer. Inspect `max_clock_slew_ps`,
`pulse_counts` and `measured_width_ps` for each accepted burst.
The source clock remains external. See the [powered clock test](../../../wave-physical/surfing/compile_io/POWERED.md)
to include its driver on a routed circuit.

### Supply independent answers

For custom RTL the [generator](../../../wave-eda/surfing/vectors/) builds
two disjoint bursts from the proved graph. Set `--seed N` to choose the
training seed. The holdout uses `N+1`. Use `--count N` to require exactly
that many launches per burst. The generator checks coverage and can reject
an infeasible request. Generated answers test the hardware against the graph.
Use `--train` and `--holdout` to check against a separate arithmetic model.

```sh
python3 -B scripts/surf_block.py \
  --manifest ../wave-eda/frontend/small_hd.json \
  --rtl ../wave-array/rtl/small_hd.sv \
  --train examples/surf_block/train.hex --holdout examples/surf_block/holdout.hex
```

This is equivalent to `python3 -B scripts/surf_block.py --example`.
Add `--auto-vectors` to `--example` to replace its supplied bursts with
generated ones. The [training](train.hex) and [holdout](holdout.hex)
files contain two unsigned hex words per line, packed input then expected
output. Pack ports in manifest order starting with the least significant
bit. For instance, `fff000 ff` sets `a` to zero and `b` to all ones.
All four distances equal three. Include at least two launches in each
burst. Toggle every output bit in training and reserve disjoint input
words for the holdout. Repeated inputs within a burst exercise reset.

## Interpret the result

The table lists the last completed work for each `--stop-after` value.

| Stop | Evidence in the run directory |
| --- | --- |
| `policy` | `policy.json` records resolved options, tool versions and source hashes. `run.json` gives its SHA-256. |
| `graph` | `manifest.json`, `logic/TOP.json`, the settled verification miter `logic/surf_miter.sv` and `mapping.json`. |
| `place` | `training.hex`, the connected circuit, placement and cell views in `layout/`. |
| `route` | OpenROAD routing and extraction under the shared lock, or verification of `--route DIR`. Check `audit.json` in the layout. |
| `screen` | A [pulse estimate](../../../wave-eda/surfing/transfer/compiled/) in `screen.json` using placement estimates or an extracted network. |
| `evaluate` | A training transient or the automatic search. Each simulation keeps its deck, log, raw trace and `results.json`. |
| `train` | The frozen delay and digital training sweep in `plan.json`. No holdout has run. |
| `holdout` | The default. `audit.json` tests the frozen read on both bursts. Only a successful qualification produces `summary.json`. |

A standalone `--stop-after screen` returns nonzero on a failed or
inconclusive estimate. `--screen` on a full run adds this diagnostic
before the transistor tests. The estimate alone cannot release a setting.
With a route, `--assembly` adds GDS and connectivity checks using
the [assembly tools](../../../wave-physical/surfing/assembly/README.md).
The registered layouts can fail the default Magic spacing check even
after passing the router. A failed assembly stops the run. Inspect
`assembly/block/block.json` for rule diagnostics when available.
Use the transient checker directly for clocked I/O. For duplicated
input pairs the screen approximates each TX2 output with a single
transmitter fit. Check `topology.launch_model` and the receiver levels
in `screen.json` before interpreting a prediction.

Without `--auto`, the driver uses the generic mapping, balanced schedule,
baseline placement and one trial period. Defaults are 720 ps at TT, 500 ps
at FF and 2,400 ps at SS. Choose a single period with `--period PS`.
Use `--corner tt`, `ff` or `ss` for a separate run at each corner.

With `--auto`, up to three placement attempts can address recognized
geometric failures. On a new route, `--stagnation N` ends an attempt
after N unchanged DRC marker sets. Choose N ≥ 3 to enable it.
Use `--drt-iterations N` to bound detailed routing to 1–64 iterations
or `--detour-limit-ff F` to reject unusually long global guides above
F femtofarads before detailed routing. These limits do not relax any
of the final route checks.
The [launch search](../../reports/surfing/training/AUTOMATIC.md)
declares its trial grid in `schedule.json` before simulating any words.
`selection.json` records the attempted settings, including rejected ones.
The driver freezes the selected period, high time, input phase and read
delay before opening or generating a holdout. A failed holdout ends that
run. The [replay checker](../../reports/surfing/training/audit/check_run.py)
can verify the automatic decision from the run directory.

```sh
python3 -B reports/surfing/training/audit/check_run.py RUN
```

To compare automatic core layouts before testing new words, finish
each candidate with `--stop-after train`. Select a candidate from its
training and physical evidence alone. For the supplied example, carry
one frozen choice into a fresh directory with the following commands.

```sh
python3 -B scripts/surf_block.py --example --auto --stop-after train --out build/trained
python3 -B scripts/surf_block.py --from-training build/trained \
  --holdout examples/surf_block/holdout.hex --out build/tested
```

Keep the original run, sources and tools available. The second command
checks the policy hash, repeats the proof, verifies placement or the
audited route, and remeasures the selected training trace. It links to
the original raw evidence. A changed input or report stops the check.
If training used generated vectors, omit `--holdout` to generate new
words after verification. A failed holdout ends the experiment.

### Compare branches using a frozen compiler

When development continues during a campaign, use the
[snapshot helper](../../scripts/surf_snapshot.py) to copy the compiler,
its model inputs and the public examples to a new directory. Run these
commands from `wave-lab`. Keep your own RTL and reserved answers outside
the copied packages.

```sh
snap=build/frozen
python3 -B scripts/surf_snapshot.py create "$snap"
python3 -B scripts/surf_snapshot.py check "$snap"
driver="$snap/wave-lab/scripts/surf_block.py"
python3 -B "$driver" --auto --stop-after policy --out "$snap/policy"
key=$(sha256sum "$snap/policy/policy.json" | cut -d' ' -f1)
python3 -B "$driver" --auto --expect-policy "$key" --stop-after place \
  --manifest "$snap/wave-eda/surfing/lower/add8.json" \
  --rtl "$snap/wave-eda/surfing/lower/add8.sv"
```

The snapshot hash covers the bytes of every copied file. For a reserved
test, record it before revealing the design and require it on
`python3 -B scripts/surf_snapshot.py check "$snap" --expect SHA256`.
The separate policy hash also identifies the selected flags and tool
versions. Keep these settings identical across test cases. Add
`--routed` to both driver invocations to freeze a routed policy, then
omit `--stop-after place` from the final invocation to run through the
holdout. You can run `--from-training` through the same copied driver.

The copy has private build directories. It reuses the physical job
locks, pinned model caches and installed layout tools and rules under
`wave-physical/build`. Keep those paths and the host tools available.
The verification command rejects
missing, added or altered source files and redirected locks.

### Check the supplied burst

For the supplied `--example` at TT without `--auto`, the [training
proposal](../../reports/surfing/training/predictions/small_hd_wave_tt.json)
is code 103. At 720 ps, the read is `103 × 720 / 64 = 1158.75 ps` after
each launch. The [audit](../../reports/surfing/training/predictions/small_hd_wave_tt_audit.json)
leaves 261.75 ps after subtracting the guard from the nearest sampled
10%/90% Q boundary. Each burst checks 48 stored bits.

The [electrical report](../../../wave-physical/surfing/compile/evidence/small_hd_wave_tt_holdout.json)
shows no complete word overlap in that test. In `summary.json`,
`full_overlap_pairs` counts handoffs where the last new input pulse
rises before the first previous result pulse. `partial_overlap_pairs`
counts the additional handoffs where it rises before the last previous
result pulse. Gate pulse widths and simultaneous reset margins describe
the measured transitions only. Energy per launch divides the integrated
VDD energy through startup, the burst and drain by the burst length.
The core uses asynchronous output storage and an ideal read observer.
A pass on short bursts gives no bound on other inputs, untested corners,
supply variation or sustained power.

## Reproduce or diagnose a run

Read `run.json` for each stage's status, command, log path and duration.
On failure, start with `failed_stage`. For layout failures also inspect
`layout/attempts.json` when present, `execution.json` and `openroad.log` in
the failed attempt. For a rejected burst, inspect `errors` and `first`
in its `results.json`. A missing pulse or incomplete reset can reject
a run even if the sampled answers match.

Run the `retry` command from the recorded `cwd` to create a new build.
To keep the same policy across blocks, use `--stop-after policy` with
the same flags and environment, then pass the recorded
`--expect-policy SHA256` on each run. A policy mismatch stops before
compilation. The RTL and manifest have separate hashes in the graph
stage. No earlier run directory is overwritten.
