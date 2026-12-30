# Compile five new regions without a manifest

Both policies inferred the ports, proved the arithmetic and placed **four of
five regions** with one command per region. Both rejected the weighted sum.
Across the four matched placements, exploration reduced cell area by
**8.5–15.5%** and estimated energy per launch by **9.5–21.1%**. CPU time
over all five cases grew from 24.3 to 86.9 seconds. These results cover
small feed-forward blocks with one launch and one capture bank.

The [input commitment](rtl_cases.json) covers the RTL and both bursts from
[the independent references](rtl_cases.py). The inputs were fixed before
compiling any of these cases. Neither compiler mode received a manifest,
top name or per-design settings. Each inferred header order was checked
against the input and output packing. Each run used the same six training
words for a given case. Six disjoint words per case stayed out of placement.
Both bursts exercise both values of every result bit.

## Placement comparison

Each pair shows `--auto` → `--explore --budget 2`. Area includes timing
cells, transmitters and receivers. Energy is the
[TT 720 ps estimate](../../../../wave-eda/surfing/energy/README.md)
with placed-wire capacitance in pJ per launch. It assumes every launch
succeeds and excludes external drivers and registered boundary cells.
The [results](manifest-free.json) also include nominal scores, rejection
reasons, hashes and single-core process measurements through placement.

| Case | Bits in/out | Levels | Relays | Cell area (µm²) | Energy (pJ) | Wall time (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| interlock | 25/3 | 12 → 11 | 82 → 60 | 5,841 → 5,315 | 38.94 → 34.51 | 10.2 → 34.0 |
| gain | 12/8 | 9 → 8 | 59 → 30 | 4,404 → 3,724 | 27.98 → 22.07 | 7.2 → 25.1 |
| distance | 10/6 | 12 → 11 | 110 → 93 | 5,435 → 4,975 | 38.59 → 34.93 | 6.8 → 24.0 |
| rotate | 11/8 | 9 → 7 | 72 → 46 | 5,448 → 4,755 | 37.51 → 31.54 | 7.3 → 24.3 |
| blend | 15/8 | rejected | — | — | — | 0.6 → 1.2 |

* `interlock` isolates the [RV32 decode hazards](../../../../wave-rv32/rtl/rv32_core.sv#L146-L156).
  Two source tags, two destination tags and five decoded flags drive
  `stall` and the EX and MEM read hits. Load and shift launch conditions
  enter as flags. This tests one decision in isolation, excluding feedback
  and the processor's cycle timing.
* `gain` multiplies unsigned 4- and 3-bit words and adds a 5-bit bias.
  `distance` returns the magnitude and sign of a 5-bit subtraction.
  `rotate` rotates an 8-bit word right by zero through seven positions.
* `blend` computes `x + 2*y + 4*z` on unsigned 6-, 5- and 4-bit inputs.
  The [frontend](../../../../wave-eda/frontend/README.md) rejected
  `out[0]: direct register bypass from x[0]` before trying a mapper.
  The low bit has no combinational gate.

`--auto` ranked by cell area, depth and data cell count. The
[exploration policy](../../../../wave-eda/surfing/lower/EXPLORATION.md)
tried six configurations and ranked successful graph hashes by area ×
nominal energy × (depth + 1). It promoted at most two distinct hashes to
placement, with the congestion spreading option enabled. The first legal
placement wins at this stopping point. The comparison measures both
policies as shipped, including their different placement settings.

The underlying selected mapper and scheduler stayed the same in each
pair. `gain` used a weighted arithmetic certificate and cell SAT. The
other three used RTL SAT. All four explored selections also proved the
launch rewrite. They used two-output transmitters (TX2) to reduce relay
count. The first three used receiver taps up to two levels early.
For `rotate`, the second graph differed only in its unused capture lead
limit. Both attempts produced byte-identical `placement.tcl` files,
consuming two budget slots for the same hardware.

The placement check also evaluated every training answer against the
mapped physical pairs. At TT 720 ps, the fitted
[pulse model](../../../../wave-eda/surfing/transfer/compiled/) predicted
a pass on all four ordinary transmitter placements. It lacks a TX2
launch model, so none of the exploration placements got a pulse verdict.
Proof and placement alone leave electrical timing and routing open.

## Reproduce the comparison

Start in `wave-lab` with the [block driver prerequisites](../../../examples/surf_block/README.md)
and CPU PyTorch. Use a fresh directory outside the compiler packages.

```sh
root=$(mktemp -d)
python3 -B scripts/surf_snapshot.py create "$root/compiler"
python3 -B reports/surfing/scale/assess.py "$root/compiler" "$root/placed"
```

[The runner](assess.py) checks the compiler snapshot before and after
placement. It records both policy hashes before the first trial and
requires them on every invocation. The saved run returned exit code 1
because of `blend`. Read `$root/placed/results.json` and each case's
`auto.log` and `explore.log` for diagnostics. A new source tree gives
a new snapshot hash. Compare the hashes and tool versions before
attributing changes to an algorithm.

## Test the RV32 interlock on routed wires

**The [coupled interlock](evidence/interlock/interlock.json) carried
two complete words in flight at 640 ps.** The 226-cell placement winner
failed extraction because OpenRCX skipped part of a wire loop. The
230-cell alternative passed with [416 routed nets](evidence/interlock/route.json),
624 sinks and zero router violations. Its receivers all take level 11.
The trial used ideal external sources and a common latch read. It tests
the decode function outside the processor's dependency loop.

Both six-word bursts passed at TT with 320 ps high time, a +70 ps data
offset and a read at 1,830 ps. The [frozen read](evidence/interlock/audit.json)
retained 235.5 ps reserve in training and 205.5 ps on unseen words.
Every new input bank finished rising before the first old output rose.
The minimum lead across five handoffs was 147.661 ps in
[training](evidence/interlock/training.json) and 172.822 ps on the
[held-out burst](evidence/interlock/holdout.json). Energy including
startup and drain was 34.72 and 34.62 pJ per launch respectively.
The smallest training reset margin was 6.56 mV.

The interlock was chosen before routing. The two promoted graphs have
226 and 230 cells at depth 11. Assuming all transmitters rise together,
summing the typical gate delays along the latest input of each gate
gives first output rises at 733 and 888 ps. That suggests room for the
next word to launch at 640 ps. The estimate omits clock skew and routed
loads. The physical test counts two complete words only if all the next
input pulses rise before the first old output pulse.

With the [routing environment](../../../../wave-physical/route/README.md)
and ngspice configured, use the same snapshot and placement directory.

```sh
python3 -B reports/surfing/scale/interlock.py "$root/compiler" "$root/placed" "$root/coupled"
python3 -B reports/surfing/scale/report_interlock.py "$root/coupled" "$root/evidence"
```

[This run](interlock.py) freezes a separate routed policy and uses the
same two-graph budget. Each promoted graph gets one route attempt.
The [training selector](../../../../wave-physical/surfing/compile_route/contenders.py)
compares passing candidates before testing the winner once on the six
new words. Only a successful electrical audit and frozen read produce
`$root/coupled/trial/summary.json`. On failure, inspect
`$root/coupled/trial/run.json` and its per-candidate logs.
The [report tool](report_interlock.py) checks the original snapshot,
graph identities, reference answers and coupled SPEF before exporting
the overlap measurements and electrical records. Run the [scale tests](test_assess.py)
with `python3 -B -m unittest discover -s reports/surfing/scale`.

## Allow copied bits in a separate registered test

The later [bypass option](../../../../wave-eda/surfing/lower/README.md#registered-copies)
compiled the original `blend` RTL. It inserted
[four pulse relays](evidence/blend/mapping.json) between `x[0]` and
`out[0]`. This follow-up used a different compiler snapshot, HD boundary
cells, estimated wires and generated words. The original comparison
remains four of five.

The [two-candidate comparison](evidence/blend/comparison.json) chose
`energy_lead` over the baseline. Its [first trial](evidence/blend/trial-0.json)
missed capture hold by 23.798 ps at 720 ps. The [training schedule](evidence/blend/schedule.json)
then selected 685 ps and a −215 ps input phase. The
[registered circuit](evidence/blend/summary.json) captured after two
cycles, with 11.221 ps hold margin in [training](evidence/blend/trial-1.json)
and 11.227 ps on [six new words](evidence/blend/holdout.json).
Each burst delivered 48 useful bits with no full word overlap.
The 187 cells occupied 3,925 µm². The new burst drew 25.51 pJ per
useful launch including three drain clocks. Its clock slew cleared the
limit by only 0.218 ps.

To exercise the follow-up from `wave-lab`, use a snapshot that supports
`--allow-bypass`, the `blend/region.sv` generated above and the
[registered setup](../../../examples/surf_block/README.md#include-clocked-io).

```sh
driver="$root/compiler/wave-lab/scripts/surf_block.py"
python3 -B "$driver" --explore --registered --budget 2 --allow-bypass \
  --rtl "$root/placed/blend/region.sv" --seed 674231 --stop-after train --out "$root/planned"
python3 -B "$driver" --from-training "$root/planned" --out "$root/qualified"
```

The second command rechecks the selected training run before generating
the new inputs. The [saved choice](evidence/blend/choice.json) records
the original policy, graph and compiler hashes for this follow-up.

## Streaming arithmetic

A [separate frozen comparison](stream-results.json) tested three
[unsigned reductions](streams.py) on complete input windows. Each
launch provides every sample and coefficient. Window storage and
feedback are outside the kernel. The same snapshot and `--allow-bypass`
applied to every case under both policies. The [committed inputs](streams.json)
include two disjoint six-word bursts per kernel. Each burst toggles
every input and output bit. Only the training words entered placement.

| Kernel | Bits in/out | Levels | Relays | Physical cells | Cell area (µm²) | Estimated pJ/launch |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| fir3 | 18/8 | 7 → 7 | 52 → 41 | 161 → 149 | 3,831 → 3,571 | 22.72 → 20.54 |
| weighted4 | 32/9 | 11 → 10 | 121 → 51 | 408 → 324 | 10,625 → 9,079 | 69.82 → 55.97 |
| sad4 | 40/7 | rejected | — | — | — | — |

* `fir3` computes `left + 2*center + right` on six-bit samples. The
  inputs cross 127 → 128. Exploration reduced area by 6.8% and
  estimated energy by 9.6%.
* `weighted4` sums four 4×3-bit products and a four-bit bias. The
  inputs cross 255 → 256. Exploration used 28 dual transmitters,
  reducing area by 14.6% and estimated energy by 19.8%.
* `sad4` sums four absolute differences of five-bit pairs. It clips to
  six bits and reports overflow separately. Inputs include equal pairs,
  an exact total of 63 and a clipped 64. Yosys inferred a synchronous
  set register (`$_SDFF_PN1_`) for the saturation mux. Both modes
  rejected it during inference despite the RTL having no reset port.

Pairs show `--auto` → `--explore --budget 2` using the TT 720 ps
placement model above. The two accepted kernels passed weighted arithmetic
and cell SAT checks. Exploration also proved launch equivalence. The
pulse estimate passed for both `fir3` placements and ordinary `weighted4`.
The explored `weighted4` uses TX2, outside this pulse model. These
results stop before routing and electrical qualification.

From `wave-lab`, use the compiler snapshot created above and run

```sh
python3 -B reports/surfing/scale/assess.py --stream "$root/compiler" "$root/streams"
```

The recorded batch returned exit code 1 for `sad4` after writing all
three outcomes to `$root/streams/results.json`.
