# Launch spread in a 24-gate SKY130 chain

At TT, nine input phases span 160 ps. The grounded chain preserves this
spread. Driving FAST at every gate reduces it to less than 0.1 ps by the
last gate. Driving every other gate leaves about 2.3 ps. The reduction
depends on the timing schedule and the phases included in the sweep.

| TT run | FAST gates | Step (ps) | Spread at gate 8 (ps) | Spread at gate 24 (ps) | Zero-offset latency at gate 24 (ps) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `tt_ground` | 0 | — | 160.07 | 160.21 | 1738.34 |
| `tt_every` | 24 | 57 | 32.92 | 0.055 | 1371.09 |
| `tt_every2` | 12 | 66 | 79.26 | 2.27 | 1574.81 |
| `tt_every4` | 6 | 69 | 119.15 | 49.34 | 1645.54 |
| `tt_stale` | 24 | 54 | 50.29 | 18.31 | 1308.94 |

The `_1ps` runs halve the maximum timestep from 2 to 1 ps. The
largest change in endpoint spread is 0.24 ps. Reversing the order
of the nine trials for strides 1, 2 and 4 changes the final spreads
by at most 0.04 ps. The `_reverse` runs check both input history
and the numerical effect of different source breakpoints. The digits
in the table describe the simulation.

In `tt_wide`, the same 57 ps timing step faces offsets from −160 to
+160 ps. The output spread reaches 34.53 ps. The earliest launch
ends within 0.02 ps of the center, while the latest arrives 34.52 ps
after it.

## Move the circuit away from its tuned point

The FF and SS runs keep the TT launch schedule and change only the
process models. With FAST grounded, the final spread is 160.49 ps
at FF and 160.04 ps at SS. At 57 ps per gate, the zero-offset event
at FF advances from −27.5 ps to −111.45 ps relative to the timing
grid. The final spread is 73.77 ps. At SS the event falls behind
the grid by 705.40 ps and the spread grows to 263.72 ps.

**The SS run fails the reset check.** At gate 17, launch 5, the last
sample before FAST starts has `pre` at 1.486 V, below the 1.62 V
criterion. By gate 23 every trial fails the check. The event table
retains 48 failures across warmups, trials and drain. Counting only
the 0.9 V crossings would miss them.

## Compare the isolated and connected models

The three `tt_isolated` runs use the schedules from the
[sparse timing model](../sparse/). The period is 1292.126 ps and
the three offsets are 0 and ±26.919 ps. The pitch between active
FAST inputs comes from the isolated delay curve. The first FAST
time places the model's nominal input at the descending crossing
of the target delay. The connected circuit then propagates the
actual slew and width for 24 gates.

| Stride | Pitch between FAST inputs (ps) | Model spread at gate 24 (ps) | Connected spread at gate 24 (ps) |
| ---: | ---: | ---: | ---: |
| 1 | 53.839 | <0.001 | 0.114 |
| 2 | 119.100 | 0.021 | 21.931 |
| 4 | 248.839 | 1.338 | 39.583 |

The two models agree on strong contraction at stride one. At larger
strides the extra delay of grounded stages lets data fall behind the
isolated model's schedule. These runs use a smaller launch range and a
longer period than the main sweep.

## Circuit and pulse train

The [self-resetting AND](../../../../wave-physical/surfing/and.spice) follows
the topology in [Winters and Greenstreet, Figure 8](https://www.cs.ubc.ca/~mrg/mypapers/micro03.pdf#page=8)
with the project's device sizes. Each output drives both data pins of
the next gate and an extra 1 fF. The last output drives 6 fF.
The [original six-gate control](../../../../wave-physical/surfing/README.md#connect-six-stages)
uses the same connections. This experiment extends the chain and
measures each stage at more launch phases.

At 1.8 V and 25 °C, the input and FAST sources have 30 ps linear
edges. Input pulses last 150 ps at half supply. FAST pulses last
250 ps. Grounded gates retain their assist and keeper transistors.
Each active FAST input has its own ideal source. A stride of four
pulses gates 4, 8, 12, 16, 20 and 24.

The nominal input rises at 272.5 ps and repeats every 960 ps. Two
zero-offset warmups precede the nine trials, which use offsets
0, −80, +80, −60, +60, −40, +40, −20 and +20 ps. A final zero-offset
pulse checks the return to nominal timing. Each offset stays attached
to one launch ID across the chain. A later wave enters before the
previous wave has reached the final gate.

The grounded pilot settled near 72.8 ps per gate after the first few
stages. The isolated gate had measured 64.8 ps. To pick a schedule,
we tried early and late launches in the connected circuit. At stride
one, increasing the step from 54 to 57 ps reduced residual lateness
at the last gate. At stride two, the corresponding change was from
60 to 66 ps. For stride four we used 69 ps, close to the average
of three unassisted and one assisted delay. These settings use the
pilot's two endpoint offsets. The intermediate phases test the
resulting schedules.

## Read the measurements

The [event table](events.csv) has one row per launch and depth,
including the input at depth 0. All times are in ps. `launch` starts at
zero, and only rows with `role=trial` contribute to the reported spread.
For launch index \(i\), depth \(j\), period \(P\) and per-gate step
\(h\), define \(R_{i,j}=300+iP+jh\). The nominal input time is
\(L_i=R_{i,0}+c\), with \(c=-27.5\) ps for the main sweep.
An enabled gate gets a FAST rise at \(R_{i,j-1}\).

| Column | Meaning |
| --- | --- |
| `reference_ps` | Grid time \(R_{i,j}\). The grounded run uses the dense grid for comparison. |
| `fast_ps` | Prescribed FAST rise at this gate's input. Blank at grounded gates and depth 0. |
| `rise_ps`, `fall_ps` | Absolute times of the 0.9 V crossings, interpolated between adjacent samples. |
| `phase_ps` | Output rise minus the grid time at depth \(j\). |
| `latency_ps` | Rise minus nominal input time \(L_i\). Includes the launch offset. |
| `propagation_ps` | Rise minus the actual input rise of the same launch. |
| `residual_ps` | Latency minus the zero-offset trial latency at the same depth and in the same run. |
| `width_ps` | Fall minus rise. |
| `peak_v`, `low_v` | Maximum sampled voltage during the pulse and minimum since the preceding fall. |
| `reset_margin_ps` | Sampled quiet interval before the earlier of the incoming data and FAST half-supply rises, with a 15 ps allowance for the source edge. Zero flags a failed reset. |

At each depth, subtract the smallest trial latency from the largest.
The same span results from the residuals. Propagation time answers a
different question. An early input can take longer to propagate than a
late input, bringing their output times closer together.

The detector counts every crossing from initialization through drain.
Each stage must produce one complete pulse for each input pulse, with
its rise within 150 ps of the corresponding predecessor rise. A valid
pulse reaches at least 90% of supply and returns below 10%. Before
the next event, the output must be at or below 10% and both the
dynamic node `g` and reset input `pre` at or above 90%. The check
uses samples, so the interval resolution depends on the timestep.
All 21 runs produced the expected pulses. The measured widths span
93.02–222.11 ps. All runs except `ss_every` passed the reset check.

## Reproduce

From `wave-lab`, use Python 3.10+ and ngspice with KLU. The saved
sweep used ngspice 45.2. The [driver](chain.py) verifies the cached
SKY130 files under `../wave-physical/build/surfing/models/` against
the project's [model hashes](../../../../wave-physical/surfing/models.sha256)
and copies the inputs into a fresh build. See the
[model setup](../../../../wave-physical/surfing/README.md#reproduce-the-isolated-gate-and-six-stage-control)
if the cache is missing.

```sh
python3 -B reports/dispersion/chain/test_chain.py
python3 -B reports/dispersion/chain/chain.py
```

The first command works offline with the sibling checkout. It checks
source hashes, event IDs, timing arithmetic and timestep sensitivity.
The second runs the matrix sequentially and prints its build directory.
Pass case names as positional arguments to repeat a subset.
The build contains the generated decks, logs, voltage samples, event
table and [manifest](manifest.json). The manifest records the model
revision, settings and file hashes. Compare the new `events.csv` with
the saved file when using the same simulator build.

The sweep tests one chain at fixed nominal supply and temperature.
Ideal FAST sources exclude distribution delay, skew and energy.
Tied inputs eliminate independent fan-in arrivals. A narrow spread
here says little about a routed arithmetic circuit's capture window
or sensitivity to local mismatch.
