# Inspect RV32 issue and forwarding

From `wave-lab/`, run `make rv32-view rv32-view-check` and open
[the timeline](../../build/rv32.html). The HTML includes all eight
programs for the reference core and the four surfing latencies. The view
runs offline. `make refresh-views` and `make record-views` also rebuild it
from the saved CPU traces.

- [Newest writer](../../build/rv32.html#directed/3/3/8) shows two inputs
  taking x1 from the second instruction in MEM. The first instruction
  writes x1 on that edge, but its value is stale. Step back to edge 5 to
  see why the consumer waited for three cycles.
- [Two sources](../../build/rv32.html#directed/3/6/12) shows a SUB taking
  x1 from slot 1 and x2 from MEM. Click either producer to follow it.
- Compare the [dependency chain](../../build/rv32.html#dependency) with
  the [10,240 consecutive launches](../../build/rv32.html#independent).
  The chain stalls three times per dependency at latency 3. Independent
  instructions keep issuing.
- [Sum](../../build/rv32.html#sum) and [Sum × 4](../../build/rv32.html#sum4)
  compute the same checksum over 192 words. The second program gives the
  processor independent instructions while earlier loads return.

The timelines align retired instructions by sequence. VCS records execution,
operand masks, waits, arithmetic launches and returns in the surfing core.
It records writeback, memory and control events in both cores. Reference EX
is reconstructed as writeback minus two cycles. The blocked writer during
a stall follows the [tag ordering](../../../wave-rv32/surfing/README.md)
and the older instructions visible at that edge. Mask 08 on issue means
bit 3 of the one-hot source mask, selecting MEM at latency 3.

## Follow one DOT8 instruction

Open [DOT8](../../build/rv32.html#dot8) to inspect cycle 23 of
`dot_burst`. The [VCS log excerpt](../../../wave-rv32/surfing/dot8/witness.json)
shows 14 low-half gates at level 6 and 64 high-half products at
level 1 together, 2,811 ps after issue. The two reads of the same
output register return 136 and 411. The sum, 547, goes to x4.
Move the slider to see the [fitted pulse intervals](../../../wave-rv32/surfing/dot8/timing.json).
Only the gold outlines mark the logged overlap probe.

The cycle ratio compares [two C kernels](../../../wave-rv32/tb/rv32_surf_dot8.json)
on the same DOT8-enabled core. The packed version takes 1,167 cycles and
the scalar version takes 22,286. [Conventional parallel reductions](../../../wave-rv32/timing/dot8/README.md)
also fit this schedule. The two waves show how one DOT4 handles both halves.
The [routed DOT4 test](../../../wave-physical/surfing/root_drive/README.md)
covers the arithmetic block separately from the processor.

## Separate CPU timing from arithmetic timing

The [arithmetic panel](../../build/rv32.html#arithmetic) shows three levels
active at once. Only two complete input words precede the first result
pulse. On the 760 ps TT circuit, moving the input ramp from −152 ps to
−255 ps changes transmitter setup slack from −1.292 ps to +64.401 ps.
The corrected TT and 530 ps FF circuits pass four training words and
six operands from the CPU. These [ngspice trials](../../../wave-rv32/surfing/physical/README.md)
use estimated wires. At the corrected TT point, the registered result
settles 77.5 ps after the next input ramp begins. The
[coupled route](../../../wave-rv32/surfing/physical/measurements/extracted-tt-760-255-train/results.json)
fails with 11 wrong bits out of 128 at the same spacing and phase.

The [CPU comparison](../../build/rv32.html#controller) shows how retiming
operand reads shortens the longest TT path. At L3 it drops from 6,548 ps
to 5,823 ps, still well above 760 ps. The [matched L1 screen](../../../wave-rv32/timing/retimed/README.md)
also fits a conventional carry-select adder at 6,200 ps. The eight shared
programs retain the same issue and forwarding events at L1 and L3.

The [selected plan](../../../wave-physical/surfing/compile_io/evidence/increment/preflight.json)
uses 1,450 cells, about 21% less occupied area than the
[1,864-cell routed block](../../../wave-physical/surfing/compile_io/evidence/routes/rv32_exec.json).
Both include launch and capture storage. The smaller block matches the
[cycle traces](../../../wave-rv32/surfing/exec/selected.json). The pulse
timings come from the larger block. The [metal 2 repair](../../../wave-physical/surfing/assembly/README.md#rv32-execution-block-and-metal-2-hole-repair)
removes the KLayout hole marker. Magic still flags the filled layout.
The original route’s timing results apply only to that route.

## Rebuild the evidence

The renderer reads the [archived image and VCS traces](traces.tar.xz)
in memory and checks the events against the
[instruction model](../../../wave-rv32/tb/rv32_surf.py). No compiler or VCS
license is needed for this replay. The [corrected TT](calibrated.json),
[earlier TT](pulse.json) and [FF](ff.json)
witnesses record overlap lines, source hashes and matching trace hashes. The renderer
regenerates the fitted event RTL in memory and checks its digest.

Use these commands from `wave-lab/` to replace the evidence after rerunning
the [CAE regressions](../../../wave-rv32/surfing/README.md). Substitute the
retrieved directories for the cycle graph, nominal pulse model, corrected TT,
FF, retimed controller and earlier TT. Use the profiles from the archived
training runs. The retimed trace has an extra program named `shadow`.
The archive builder checks the common prefix through `sum4` byte for byte.

```sh
runs=../wave-rv32/build/vcs
python3 -B traceview/rv32/evidence.py "$runs/run.vHDbmXU9" "$runs/run.B2Y2z06a" \
    --calibrated "$runs/run.lo8L7sm8" --ff "$runs/run.6jyoSjfb" \
    --retimed "$runs/run.TeG94AX8" --pre760 "$runs/run.IYdYL2Sy"
make rv32-view rv32-view-check
```

For the original CAE checker, which also regenerates the instruction image
with Clang, extract the bundle into an empty directory.

```sh
work=$(mktemp -d)
tar -xJf traceview/rv32/traces.tar.xz -C "$work"
python3 -B ../wave-rv32/tb/rv32_surf.py --check "$work" --project wave-rv32-surf
```
