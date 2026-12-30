# Arrival windows on the four-wave tile

The [four-wave experiment](../../four_wave/README.md) compares two routed
tiles at TT with a 1,500 ps source period. Both capture launch `n` at
edge `n + 4`. The hybrid `fw4_mid21` registers 21 bits per dot at
`n + 2`. The retuned `fw4_direct` carries all four words through one
combinational network.

The hybrid's midpoint D transitions span **1,131.431–1,177.431 ps** in
both streams. The two limiting signals have the same uncut logic depth
of seven. The earliest is `c5[6]` in dot 11 and the latest is `s3[10]` in
dot 00. The gate bench records a minimum setup and hold slack at each
midpoint pin. The range reflects the missing transition polarities.

## Timing from the source edge

Times below are in ps from the source edge of launch `n`. The spread
uses the earliest and latest transitions across the entire observation
interval. They can belong to different words. The
[changed-bit spread](../../four_wave/README.md#gate-evidence-and-output-spread)
uses final transitions within each dot and word.

| Layout and stream | Boundary | Earliest (ps) | Latest (ps) | Spread (ps) |
| --- | --- | ---: | ---: | ---: |
| Hybrid, both | Launch Q, first four words | 1,156.532 | 1,361.479 | 204.947 |
| Hybrid, both | Midpoint D, bounded | 2,380.820–2,383.820 | 3,515.251–3,558.251 | 1,131.431–1,177.431 |
| Hybrid, standard | Receiver D | 5,375.685 | 6,562.186 | 1,186.501 |
| Hybrid, stress | Receiver D | 5,363.154 | 6,562.186 | 1,199.032 |
| Direct, both | Launch Q, first four words | 1,061.094 | 1,359.353 | 298.259 |
| Direct, standard | Receiver D | 5,218.008 | 6,583.343 | 1,365.335 |
| Direct, stress | Receiver D | 5,218.008 | 6,579.860 | 1,361.852 |

Across all 40 receiver pins, the hybrid narrows the spread by 178.834 ps
on standard traffic and 162.820 ps on stress. Dot 10 alone widens by
61.866 and 106.914 ps respectively. The [per-dot windows](summary.csv)
count each of the 32 shared launch signals once per consuming dot and
each of the 64 launch signals once for the tile.

The [pin table](pins.csv) gives the physical pin, its routed net and
the source net before added delay cells. The [compiler graph](../compiler/README.md)
supplies the signal and depth in the uncut compact dot. Depth counts
logic gates from the launch bank and excludes inserted delays and
registers. The script checks each midpoint driver against the
`pipe2d` assignment. The midpoint spans depths 3 through 8.

The CSVs use integer fs. In the pin table, `edge` is the register's
cycle offset from launch and `clock_fs` is the local insertion delay.
For D pins, `bit` is the index within a dot and `global_bit` is the
index across the four dots in row-major order. A launch Q has one
packed input index in both columns. Its `dot` field lists the two
consumers. The `events` count includes every transition in the
measured intervals.

The [midpoint Q table](relaunch.csv) gives the annotated clock-to-Q
delays and source-relative arrival times **if the bit switches** at
`n + 2`. The SDF spans 4,059.430–4,193.671 ps over both polarities.
The bench samples midpoint Q at 0.9 periods after its local edge and
checks it against the sampled D value. It records no Q transition times.

## Four words before the first capture

The [fill witness](witness.csv) lists absolute times in fs. Both streams
begin with alternating zeros and ones. The gate logs timestamp all 64 Q
transitions on each of the first four launches. All 1,024 timestamps
across the four runs agree with the local clock edge plus the annotated
clock-to-Q delay for the observed polarity.

On the hybrid, word 0 crosses the midpoint between 53,738.571 and
53,784.259 ps. Its first receiver D transition occurs at 55,411.383 ps.
The fourth word's last launch Q changes at 55,862.479 ps, while word 0
is still arriving. By then, the midpoint has sampled words 0 and 1.
Words 2 and 3 are in the first section. The first receiver clock samples
word 0 at 56,739.214 ps, **876.735 ps** after that last Q change.
The direct tile has 773.311 ps between the fourth launch's last Q
change and the first receiver clock.

## How the intervals are measured

The first source edge is 50,001,000 fs. For launch `n`, subtract
`50001000 + n × 1500000` fs from the event time. Each receiver D event
belongs to the interval between the preceding local edge and the checked
capture at `n + 4`. This includes startup word 0 and transient changes
on bits that settle back to the previous value. The interval identifies
the sampling epoch. It cannot identify the input that caused a pulse.
The pin table reports the word IDs of the extrema where timestamps exist.

For midpoint D, let `c` be the local clock insertion, `T` the period,
`H` the smallest hold slack and `S` the smallest setup slack. The
[midpoint monitor](../../../../wave-physical/pareto/gate/middle.sv.in)
subtracts a polarity-specific requirement from each measured separation.
Each requirement includes 20 ps of uncertainty and is clamped at zero.
With hold requirements `h` and setup requirements `s` for rise and fall,
the bounds in fs are

```text
earliest  [T + c + H + min(h),   T + c + H + max(h)]
latest    [2T + c − S − max(s), 2T + c − S − min(s)]
```

Hold measures from the preceding local edge at `n + 1`. The monitor
starts at the first checked midpoint capture and remains active through
0.9 periods after the last capture. Setup measures back from each
checked edge at `n + 2`, including the first. These observations
bound clock phase without recovering individual midpoint waveforms
or word IDs. For example, `m1_70/D` has 757.425 ps clock insertion,
119.395 ps minimum hold slack and 4 or 7 ps hold requirements. Its
earliest bound is 2,380.820–2,383.820 ps. For `m1_17/D`, the minimum
setup slack is 136.765 ps and the two setup requirements are 57 and
100 ps. Its 752.016 ps insertion gives the latest bound.

The `lo` and `hi` columns coincide for measured timestamps. Across a
group, take the minimum of each earliest column and the maximum of
each latest column. Subtract the upper earliest bound from the lower
latest bound for the minimum spread. Reverse the bound choices for
the maximum spread.

## Reproduce the tables

Run from `wave-lab` with Python 3.10+ and the sibling checkouts.
The tests use the saved tables. Full regeneration requires the four
local CAE run directories under `../wave-physical/build/vcs` listed
in [sources.json](sources.json). Each `receiver_sha256` list follows
packed output bit order 0 through 39.

```sh
python3 -B -m unittest discover -s reports/dispersion/four_flight
python3 -B reports/dispersion/four_flight/analyze.py --check
```

The script checks the [run identities](../../four_wave/data/simulation.json),
staged inputs, clock insertions, 10,000-word streams, receiver traces and
midpoint reports against the saved results. It compares input and answer
words across layouts while retaining each layout's own drive times.
Omit `--check` to regenerate the four CSVs and source hashes. Use
`--out build/four_flight` to write a separate copy.
