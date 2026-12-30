# WavePipe workspace

Use the five sibling repositories together to compare a wave-pipelined circuit
with a registered implementation. Start with the [binary dot product](examples/binary_dot/README.md)
for a small RTL example or the [tile comparison](reports/pareto/README.md)
for routed results. The [original plan](PLAN.md) describes the timing contract
and the first SKY130 experiments.

## Reproduce a checkpoint

From `wave-lab/`, export the committed experiments to a fresh temporary
directory. This works while other layouts are running in the main checkouts.
It requires Bash 4+, Git, tar and the four sibling commits in
[`checkpoint.txt`](checkpoint.txt).

```sh
snapshot=$(./scripts/export_checkpoint.sh) &&
    make -C "$snapshot/wave-lab" demo-check
```

The demo compares the saved CPU and CUDA traces with VCS. Look for 10,000
launches per setting. At typical delay the receiver captures launch `n − 2`
at 3,000 ps and `n − 1` at 9,000 ps. The [lab guide](README.md) lists the
tools for additional checks and fresh simulations.

The [exporter](scripts/export_checkpoint.sh) prints the directory containing
all five source trees. It uses the lab commit that last changed the manifest.
The export excludes Git metadata, uncommitted edits and local builds. If a
commit is missing, check the named sibling's history before rerunning.
To record a new combination, commit the sibling changes first, then update
their full commit IDs in the manifest with the corresponding lab changes.

## Find an experiment

Run these offline checks from `wave-lab/`. The general `make check` target
runs unit tests, region checks and bounded proofs. The focused targets below
also verify saved measurements, including known failures.

| Question | Evidence | Command |
| --- | --- | --- |
| Which repairs let consecutive words share a dot product? | [Routed arithmetic and timed captures](reports/arithmetic/README.md) | `make demo-check` |
| How do throughput, latency and area trade off? | [2×2 tile layouts](reports/pareto/README.md) | `make pareto-check` |
| Which clock settings survive changes in operating conditions? | [Sensor presets](reports/calibration/README.md), [extra corners](reports/calibration/pvt/README.md) and [variation](reports/variation/README.md) | `make calibrated-check pvt-check variation-check` |
| What does a traveling timing pulse cost? | [Burst tests and energy estimates](reports/surfing/README.md) | `make surfing-check` |
| What rate can two independent INT8 streams sustain? | [One and two lanes with 24-bit sums](reports/int8/fast24/README.md) | `make int8-check` |
| How much buffering does the error-correction link need? | [Banked and striped receivers](reports/fec/README.md) | `make fec-check` |
| What changes when the processor shares an arithmetic unit? | [RV32 programs](../wave-rv32/surfing/README.md) and [extracted adder failures](../wave-rv32/surfing/physical/README.md) | `make rv32-surf-check` |

When comparing results, check the launch interval, capture edge, corner and
stream length. A short transistor simulation covers the tested transitions.
A timing window at each corner can require a different clock at each one.

## Where changes belong

| Repository | Contents |
| --- | --- |
| [wave-array](../wave-array/README.md) | Arithmetic RTL, controllers, testbenches, proofs and [FEC logic](../wave-array/surfing/fec/README.md) |
| [wave-eda](../wave-eda/README.md) | Region selection, delay balancing, clock selection and continuous replay |
| [wave-physical](../wave-physical/README.md) | Mapping, routing, extraction, gate benches, power estimates and [pulse circuits](../wave-physical/surfing/README.md) |
| [wave-rv32](../wave-rv32/README.md) | Reference core, execution units, [dual issue](../wave-rv32/surfing/dual/README.md) and program traces |
| [wave-lab](README.md) | Commands, examples, cross-repository comparisons, viewers and the [CAE launcher](scripts/cae.sh) |

Keep the [frozen controls](reports/sky130/README.md) intact. Put fresh runs in
separate build directories and serialize shared physical jobs. Keep the inputs
and evidence consumed by offline checks beside the corresponding experiment.
Before removing a build directory, check for active jobs and linked worktrees
with `git worktree list` in each repository. A build can contain another
repository's checkout.
