# Three alternatives to the registered M2 compressor

Two extra self-generated pulses let the 4×4 array launch every **1.50 ns at nominal TT**. The [registered 4×4](../fast4/README.md) retains a wider timing window and is the only layout here with a usable interval at every tested corner under ±5% on-chip variation (OCV). All three alternatives remove 276 compressor flip-flops, keep the 16 input and 16 weight flip-flops per dot, and use the same five-cycle shell and two alternating output slots. Each launch accounts for 16 unsigned nibble MACs.

## Extracted 4×4 timing

At TT, 1.80 V and 25 °C, the lower bound keeps the next wave from reaching a latch before it closes. The upper bound protects each slot from reuse before the shell reads it. An inverted pair leaves no operating interval. For a pass, both slots and the combined interval must retain the project's 15% guard band. Setup, hold, pulse width and write selection also have to pass. The area column sums placed functional cells and clock buffers across the four dots, generator and shell.

| Layout | TT lower (ns) | TT upper (ns) | TT verdict | ±5% OCV corners passing | Cell area (µm²) |
| --- | ---: | ---: | --- | ---: | ---: |
| [Registered reference](../fast4/tt.json) | 1.393 | 3.014 | Pass | [16/16](../fast4/ocv.json) | 37,726 |
| [Bypass both cuts](control/tt.json) | 2.319 | 1.413 | Empty interval | TT only, failed | 32,360 |
| [Path balancing](balanced/tt.json) | 1.960 | 1.395 | Empty interval | [0/16](balanced/ocv.json) | 36,599 |
| [Dadda tree](tree/tt.json) | 3.088 | 1.596 | Empty interval | TT only, failed | 32,580 |
| [Dadda tree with balancing](tree_balanced/tt.json) | 1.806 | 1.459 | Empty interval, E1 setup fails | [0/16](tree_balanced/ocv.json) | 38,737 |
| [Two more pulsed banks](pulse_default/tt.json) | 1.444 | 1.629 | Read hold fails, too little guard band | [0/16](pulse_default/ocv.json) | 39,194 |
| [Pulsed banks, earlier shell clock](pulse/tt.json) | 1.449 | 1.763 | Pass | [0/16](pulse/ocv.json) | 39,094 |

OpenSTA uses the routed hierarchical netlists, 1× extracted RC, a 100 ps clock transition and 20 ps uncertainty. The 16-corner sweep allows a separate launch interval at each corner. The nested `audit_at_1500_ps` checks register paths at a fixed interval. It excludes the latch checks in the slot reports.

### Why the output slots matter

The registered reference relaunches data at edge n+2 and reads it at n+5. Removing the two cuts means the wave has to travel from n to n+5. Launch n+2 targets the same slot as launch n. Its earliest write must therefore wait three periods from its launch until the read at n+5. The [timing checker](../../../../wave-physical/ws4_m2/sta_array.py) divides the available overwrite delay by three and the data setup requirement by five. The [register audit](../../../../wave-physical/ws4_m2/audit.py) applies the same schedule to the mux path. The reference divides the overwrite delay by one and the setup requirement by three.

### Path balancing

The [control](control/tt_slot0.json) uses the original compact graph with its 37 existing delays and no compressor registers. The [balanced route](balanced/tt_slot0.json) uses the same 18/12 replica and inserts [105 delays per dot](balanced/padding.json) on short branches. Across the four columns the E0 input range changes from 1.179–2.845 ns to 1.542–3.015 ns. Some late paths slow down too. Even if the closing edge moved earlier by all 257 ps of E0 setup slack with data arrivals fixed, the hold floor would still be 1.703 ns.

### Compressor restructuring

The [tree](../../../../wave-physical/ws4_m2/restructured.py) reduces 64 partial products in six Dadda layers. It resolves three low bits, latches 16 signals and computes the high bits in two-bit carry groups. The [first route](tree/tt_slot0.json) brings the last E0 input forward to 2.585 ns, but the first arrives at 0.795 ns. With [156 added delays per dot](tree_balanced/padding.json) and a shorter first replica, [E0 spans 1.500–2.774 ns](tree_balanced/tt_slot0.json). E1 misses setup by 190 ps. The [exhaustive checker](../../../../wave-physical/ws4_m2/prove_tree.py) compared both bypassed trees with the arithmetic reference over all 2³² input pairs. ABC proved the compact variants with storage bypassed. These checks cover combinational arithmetic only.

### Two additional self-generated pulses

The [local replica](../../../../wave-physical/ws4_m2/pulse_front.py) takes the dot clock through six stages and then ten more. Local pulse generators drive 47 and 22 latches. The two existing banks still use the shared replica, now with 24/12 stages. The layout adds [17 branch delays](pulse_default/padding.json) per column. The clock-tree abstract excludes the intentional local pulse delay so the shell balances against the input registers. Extracted timing includes every replica stage.

The [first shell](pulse_default/tt.json) has −215 ps of read-selector hold slack from `g_0/u_rt/Q` to `u463/D`. Its 1.444–1.629 ns interval also lacks the 15% guard band. The second shell removes four of the seven delay buffers from the register clock branch. Both shells use the same routed generator, dot and separate transistor fixture.

With three delay buffers, the [register audit](pulse/tt.json) reports +217 ps hold and +269 ps setup at 1.50 ns. E0 hold sets the 1.449 ns floor, giving 51 ps of headroom at 1.50 ns. The second new bank has [43 ps of setup margin](pulse/tt_slot0.json). The lower limit implies 11.04 GMAC/s peak. Only 1.50 ns was exercised in the transistor fixture.

With ±5% OCV at TT, register hold stays positive at 94 ps. The second new bank [misses setup by 229 ps](pulse/ocv_slot0.json). The [slot 1 E1 hold requirement](pulse/ocv_slot1.json) rises to 1.893 ns, above the [1.648 ns overwrite limit](pulse/ocv.json). The pulses track the replica delays, but local variation can still separate data and pulse arrivals. There is no valid launch interval in any of the 16 derated cases.

### Transistor check at 1.50 ns

The [extracted fixture](ng1500.json) passed all eight words at 100 ps before and 80 ps after edge n+5. The smallest settling margin before the early sample was 86.9 ps. All 15 local compressor pulse drivers reached at least 1.81 V. The minimum widths at the four successive banks were 295.9, 299.8, 301.1 and 264.8 ps. The two slots alternated across 12 writes.

On the same TT vectors the fixture used 4.929 pJ/MAC compared with [3.619 pJ/MAC](../fast4/ng1500.json) for the registered reference, a 36% increase. This estimate includes one outer dot plus a quarter of generator and cluster clock energy. The other three dots contribute receiver loads. It excludes the shell and accumulator. The transient covers TT at nominal RC without mismatch. Full-array timing comes from STA.

## Reproduce the checks

From the workspace root, run `python3 -B wave-lab/reports/ws4_m2/three/check.py` to verify the saved routing hashes, storage counts, arithmetic verdicts and timing intersections. Each layout directory contains a `routed.tar.xz` archive with its netlists, extracted parasitics and configuration. To repeat STA, extract one archive into an empty directory and run `python3 -B -m ws4_m2.check_fast <directory>` from `wave-physical`. Use `--tt` for the control and profile layouts. A failed timing check exits with status 1 and retains the reports.

To rebuild, use the same [lab environment](../../../README.md) and frozen compact input as [Fast M2](../fast4/README.md). Run each physical job separately in `wave-physical` with an unused output root. The first compact route supplies pin arrivals for delay selection. The 18/12 control isolates the effect of padding.

```sh
out=build/ws4_m2/three_repeat
python3 -B -m ws4_m2.explore "$out/profile" compact --s0 26 --s1 12
python3 -B -m ws4_m2.profile "$out/profile"
python3 -B -m ws4_m2.explore "$out/control" compact --s0 18 --s1 12
python3 -B -m ws4_m2.explore "$out/balanced" balanced --s0 18 --s1 12 \
    --profile "$out/profile/pins.json"
python3 -B -m ws4_m2.explore "$out/tree" tree --s0 20 --s1 14
python3 -B -m ws4_m2.profile "$out/tree"
python3 -B -m ws4_m2.explore "$out/tree_balanced" tree --s0 16 --s1 14 \
    --profile "$out/tree/pins.json" --early 1750 --late 2700
python3 -B -m ws4_m2.explore "$out/pulse_default" pulse --s0 24 --s1 12 --cluster
python3 -B -m ws4_m2.explore "$out/pulse" pulse --s0 24 --s1 12 --cluster --trim-shell
python3 -B -m ws4_m2.check_fast "$out/pulse"
python3 -B -m ws4_m2.spice_cluster "$out/pulse" "$out/pulse/ng1500" --period-ps 1500
```
