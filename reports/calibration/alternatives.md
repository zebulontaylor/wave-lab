# Area and timing tradeoffs

The [clock comparison](README.md) uses a 100 ps period grid and independent
TT / FF / SS settings. These alternatives show why the smallest layout
does not always give a usable table. Areas exclude the calibration blocks.

## Area and launch timing

[Shared delay branches](plans/tile_area52.json) bring routed area within
8.0% of the matched cut. Its [fixed tests](tile_area52/fixed.json) include
an extra 1800 ps FF run. At SS 11,100 ps the [modeled symmetric
tolerance](../../../wave-eda/variation/results/tile_area52_bounds.json)
drops to ±0.1405%.

Delaying the launch bank by 11 clock stages in
[`tile_cskew1`](tile_cskew1/summary.json) reduces that gap to 2.1%, with
slower clocks than the matched cut. The bench drives inputs half a period
after the local clock at capture bit zero. [Input hold slack](tile_cskew1/launch.json)
falls to 24.417 ps at FF under the stated duration and uncertainty guards.

A 10,274 µm² [nine-stage variant](tile_cskew2/summary.json) passes
the internal window screen but fails [input hold](tile_cskew2/launch.json)
at its 3300 / 2100 / 12900 ps presets by 10.014 / 44.936 / 211.231 ps.
Even the last SS grid point in the window, 13,300 ps, misses by 11.231 ps.
The audit rejects this layout for automatic operation on that grid.
[Manual VCS tests](tile_cskew2/fixed.json) passed 3500 / 2220 /
13330 ps, leaving just 3.769 ps of SS input hold slack. This tile alone
saves 179 µm² over the matched cut, before any clock support cost.
[Delay planning](../../../wave-eda/balance/area.md) explains how to
rebuild both launch-clock experiments.

## Earlier comparisons

The waves use 104 flops. The original cut uses 192. The [earlier
arithmetic trials](../arithmetic/README.md) include a 14,295 µm² balanced
tile and a 15,868 µm² CSA tile. Both lacked an SS window. Four isolated
4,649 µm² CSA4 dots would total 18,596 µm², but that arithmetic omits the
shared inputs, loads and wiring of the tile. The [compact kernel](../../../wave-array/rtl/dot4compact.sv)
alternates polarity across columns and reuses the pair XOR in the carry.

For one dot, [compact_mix1](compact_mix1/table.json) uses 3,373 µm² and
passes preset VCS at 2700 / 1700 / 10400 ps. [mix4](mix4/table.json) uses
4,099 µm² and passes at 3400 / 2100 / 13100 ps. The [original registered
dot](../arithmetic/cut.json) uses 3,739 µm² and meets STA at 3500 / 2100 /
15800 ps on that grid. These are data paths alone. The archived
[compact](plans/compact_mix1.json) and [CSA](plans/mix4.json) plans
specify every edit.

Two smaller changes illustrate why the nominal interval alone can mislead.
At SS the 19,934 µm² [first repair](plans/tile_joint1.json) has a
17,244–17,254 ps interval with no grid point. The 14,600 µm²
[mixed repair](tile_mix2x2/table.json) has a 13,291–13,302 ps interval.
13,300 ps fits at nominal delay but misses the ±19 ps duration guard.
Its 14,192 ps directional pulse floor independently rules it out.

## Earlier closed-loop runs

The [first automatic run](tile_joint2/measured.json) recorded 1,347,305
D transitions. The [CPU and CUDA replay](../../../wave-eda/replay/results/auto_tile_joint2.json)
also matched 531,858 Q transitions. The [wider-margin
run](tile_clone_robust/measured.json) recorded 1,013,417 D transitions,
also [matched in replay](../../../wave-eda/replay/results/auto_tile_clone_robust.json).
At SS 17,300 ps the [bounded variation study](../../../wave-eda/variation/results/tile_clone_robust_bounds.json)
predicts 3.2953% symmetric data-delay tolerance with 20 ps additional
differential skew. Hold is the limit. This is a model bound at one setting.
See [variation and surfing](../variation/README.md) for perturbations that
a global probe cannot detect.
