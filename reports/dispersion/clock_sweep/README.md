# Arrival spread as the clock period changes

At TT, increasing the period from 3250 to 4050 ps takes the 15-delay latch
layout's median word spread from 324 to 37 ps. Its 95th percentile drops from
808 to 48 ps. The clock now launches 20% fewer words per second, and only
38 ps remains before the upper limit in the [50% duty screen](../low_bits/digital.csv).
The low four bits always use rising-edge flops. On the upper six bits,
latches let ready data through at opening. Falling-edge flops wait another
half period. Their median spread grows from 1658 to 2058 ps.

[Cases](cases.csv) give the distribution across the same 9,719 words with
at least two changed bits in each 10,000-launch VCS run. The [pin table](bits.csv)
includes pulses and compares every TT transition against the
[3444 ps model](../latch_model/README.md). The [paired counts](pairs.csv)
separate launches with and without a change in each bank. For all 8,941
mixed-bank launches, both latch layouts have a smaller spread than falling
flops at every period tested at TT, FF and SS. This holds both for the last
arrivals of changed bits and for the first through last edges on any bit.

## Compare the gate traces

The [model](../latch_model/predict.py) moves the opening and closing edges,
reuses the relative latch inputs from the TT reference trace and cancels
short pulses using the maximum SDF delays. All 120 TT pin predictions across
four new periods and three layouts match their gate traces. The comparison
covers 1,199,880 intervals between captures after the initial word. FF and
SS use their own extracted delays. No TT forecast was applied to them.

[Receiver checks](../matched/README.md) cover all ten storage outputs and
the final two-cycle captures. The [storage checks](storage.py) verify each
clock edge, the data and margin at each sampling edge, and the exact delays
from control or transparent D through Q to the receiver. A latch can see
all changes while closed. At 4050 ps on the 97-delay layout, bit 4 has no
D-triggered Q transitions. At FF 2500 ps, bits 4–6 have none. The checker
records each path's count and requires a valid cause for every Q transition.

## Reproduce the sweep

From `wave-lab`, run the offline tests or regenerate the tables from the
[compressed traces](traces.json.gz) and [source hashes](sources.json).

```sh
python3 -B -m unittest discover -s reports/dispersion/clock_sweep
python3 -B reports/dispersion/clock_sweep/evaluate.py --out build/check-clock
```

For new traces, use the [lab setup](../../../README.md) and set `SKY130HD` to
the Liberty directory. The first command exports the routed benches once.
Set `sweep` to the directory it prints. The runner checks the launch margins
at every requested period and invokes `scripts/cae.sh wave-gate` for each layout.

```sh
python3 -B reports/dispersion/clock_sweep/run_sweep.py
sweep=build/dispersion-clock-ID
python3 -B reports/dispersion/clock_sweep/run_sweep.py --run "$sweep"
python3 -B reports/dispersion/clock_sweep/evaluate.py --runs "$sweep/cases.json" --out "$sweep/summary"
```
