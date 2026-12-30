# Rebuild a carry-save trial

The trial names in [routes.csv](routes.csv) correspond to separate build directories. Use the [lab environment](../../README.md) and [SKY130 tools](../../../wave-physical/route/README.md). The arithmetic plans bind to a mapped Verilog hash. Use the same synthesis inputs and tools to replay them.

## Check the arithmetic

From `wave-array`, run the seven proofs per design, then test the five new tops on CAE.

```sh
yosys -s formal/csa_explore/check.ys
../wave-lab/scripts/cae.sh wave-csa-explore
```

The SAT check covers four first-tier groups, two second-tier pairs and the merge, including result capture. The CAE bench compares all five to the unsigned dot product over 10,000 launches. RTL checks the arithmetic with one clock of latency. Use the annotated gates to check two-cycle operation.

## Route a variant

Run from `wave-physical` with a fresh trial name. Choose `group`, `sym`, `group_sym`, `mux` or `group_mux`. Omit `--plan` for an unpadded route. For `group_mux` the [multi-corner edit list](plans/group_mux_mix.json) is another option.

```sh
v=group_sym
name=csax_group_sym_retry
top=dot4csa_${v}_wave
plans=../wave-lab/reports/csa_explore/plans
flock /tmp/wavepipe-csa-explore.lock python3 -B scripts/trial.py \
  --name "$name" --top "$top" --bits 32 10 0 \
  --rtl ../wave-array/rtl/csa_explore/dot4csa_explore.sv \
  --plan "$plans/${v}_tt.json"
```

Read `build/trials/$name/route/$top/trial.json` before choosing gate periods. For the recorded grouped symmetric layout, use

```sh
flock /tmp/wavepipe-csa-explore.lock python3 -B gate/trial.py \
  "build/trials/$name/route/$top" "$name" tt:3000:2 ff:1902:2
../wave-lab/scripts/cae.sh wave-gate "$name"
```

To route the serial hierarchy control and the two fork plans from `wave-physical`, use

```sh
rtl=../wave-array/rtl
flock /tmp/wavepipe-csa-explore.lock python3 -B scripts/trial.py \
  --name csax_control_retry --top dot4csa_control_wave --bits 32 10 0 \
  --rtl "$rtl/csa_explore/dot4csa_control.sv" --extra-rtl "$rtl/csa_explore/dot4csa_explore.sv"
for v in fork1 fork2; do
  flock /tmp/wavepipe-csa-explore.lock python3 -B scripts/trial.py \
    --name "csax_${v}_retry" --top dot4csa_wave --bits 32 10 0 \
    --rtl "$rtl/dot4csa.sv" --plan "../wave-lab/reports/csa_explore/plans/$v.json"
done
```

## Check the repaired latch layout

From `wave-physical`, follow the [storage example](../../../wave-physical/csa_explore/storage/README.md) to create `csax_retry`. After checking the periods in its `digital.json`, run

```sh
name=csax_latchleanfix_retry
python3 -B csa_explore/gates/prepare.py latchleanfix "$name" --trial csax_retry \
  --tt 3400 --ff 2000 --ss 14700
../wave-lab/scripts/cae.sh wave-gate "$name"
```

Use the local run directory printed by the CAE launcher as the second argument to `midpoints.py`. To check the saved result from the comparison, run

```sh
python3 -B csa_explore/gates/midpoints.py build/gate/csax_latchleanfix build/vcs/run.73gDG1HK
```

## Reproduce the remaining comparisons

- The [storage runner](../../../wave-physical/csa_explore/storage/README.md) starts with the original `csa2` or `csa5` edit list. Use [the mixed-edge exporter](../../../wave-physical/csa_explore/gates/prepare.py) for the latches and falling-edge flops. Its trace checker uses [the midpoint probes](../../../wave-physical/csa_explore/gates/midpoints.py). The low-only designs use the ordinary gate exporter.
- The [cell sweep](../../../wave-physical/csa_explore/cell/README.md) measures individual cells. The [fork comparison](../../../wave-physical/csa_explore/fork/README.md) reuses the original wiring and the saved cell measurements.
- To rebuild the tables from the named layouts and retrieved gate logs, run `python3 -B reports/csa_explore/collect.py` from `wave-lab`. Run `python3 -B reports/csa_explore/plot.py` with Matplotlib and NumPy to regenerate the four figures. They also use the saved [matched gate runs](../dispersion/matched/README.md), [pin bounds](../dispersion/compressors/README.md), [fork sweep](../dispersion/saturation/README.md) and [storage traces](../dispersion/low_bits/README.md). Alternate names keep exploratory builds separate from the reported set.
