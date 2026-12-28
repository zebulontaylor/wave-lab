# WavePipe lab

Test whether a block can accept new inputs every clock while two inputs cross a register-free logic region. Compare it with the same function split by midpoint registers. Start with the [three-day plan](PLAN.md), [SKY130 results](reports/sky130/README.md) and [silicon precedents](research/feasibility.md).

## Workspace

Keep these five Git repositories together in the same parent directory. The scripts resolve sibling paths from their own location.

| Checkout | Responsibility | First file |
| --- | --- | --- |
| `wave-lab` | Run the comparisons and CAE tests | [Makefile](Makefile) |
| `wave-eda` | Check RTL boundaries, solve timing windows and inspect GPURTL traces | [Tool guide](../wave-eda/README.md) |
| `wave-physical` | Map, route, extract parasitics and export timing across corners | [SKY130 guide](../wave-physical/README.md) |
| `wave-array` | Four-product arithmetic, a 2×2 streaming tile, parity and ready/valid buffering | [Kernel guide](../wave-array/README.md) |
| `wave-rv32` | Five-stage in-order RV32I subset and separate left-shift experiment | [Processor guide](../wave-rv32/README.md) |

## Reproduce the checks

Run the following from `wave-lab` with Bash, Python 3.10+, Make and Yosys. The local checks cover structural rejection, delay arithmetic, waveform diagnostics and bounded RTL properties. The last command uses the [frozen timing input](reports/sky130/parity_wave.json) and deliberately exits 1 because no single zero-phase period works at all three corners.

```sh
make check
python3 ../wave-eda/timing/window.py reports/sky130/parity_wave.json --cycles 2
```

Use `make compare` to read all six existing routed builds, print the per-corner and common bounds and write `build/routed.json`. A correctly measured empty window is a valid result for the comparison. To require timing closure at a particular point, run the individual solver with `--period-ps` and check its exit code.

### Regenerate the physical experiment

These commands use the local OpenROAD source tree, its SKY130 test platform, a compatible yaml-cpp build and `sta` on the path. Substitute equivalent installations on another machine. The [routing guide](../wave-physical/route/README.md) describes the clock, floorplan and extraction model.

```sh
export OPENROAD_ROOT="$HOME/Desktop/AccumulatorEvaluation/OpenROAD"
export OPENROAD="$OPENROAD_ROOT/build/bin/openroad"
export SKY130HD="$OPENROAD_ROOT/test/sky130hd"
yaml_dir="$HOME/Desktop/SiliconBadgers-rtl-ppa/build/ppa/yaml-build"
LD_LIBRARY_PATH="$yaml_dir${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" make route
```

`make route` regenerates the mapped and routed comparisons. It replaces the generated designs in `../wave-physical/build/`. Run `make mapped` alone for a faster ideal-clock estimate. Keep source edits out of the build directories. A changed mapped netlist needs a fresh route.

### Run VCS on CAE

From `wave-lab`, run `make vcs` for the two functional testbenches. For individual regressions and the [propagation experiment](../wave-physical/gate/README.md), use

```sh
./scripts/cae.sh wave-array
./scripts/cae.sh wave-rv32
make gate
```

`make gate` requires `SKY130HD` and the routed parity build. It exports three SDF files locally and stages only the bench, cell models, gate netlist and delays. Look for four passing cases with the expected capture indices and a successful D-pin check for each trace. The [pin checker](scripts/verify_trace.py) writes `pin_checks.json` beside the logs.

The [CAE launcher](scripts/cae.sh) uses one SSH ControlMaster per invocation to reach `ztaylor6@best-linux.cae.wisc.edu`. It loads `synopsys/vcs-mx/2026.03`. The [VCS helper](scripts/vcs.py) checks `Y-2026.03_Full64` and runs the compiler and simulator through `synopsys-run`. Each design stores its summary and logs in `build/vcs/run.*/`. A missing pass marker, wrong compiler, failed test or failed log transfer returns a nonzero status. After an SSH timeout, check `connect.log` and retry the affected target.

### Compare the existing GPU replay engines

Run `make replay` with a CUDA GPU and the GPURTL binaries in `../../GPURTL/build`. Override the checkout with `make replay GPURTL=/path/to/GPURTL`. See [the replay guide](../wave-eda/replay/README.md) for the tiny fixture, expected diagnostic and limits on transitions across cycles.
