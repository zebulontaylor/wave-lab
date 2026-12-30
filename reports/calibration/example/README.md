# Calibrate four Hamming distances

The same two-tap sensor and controller that select the 2×2 tile clock
also selected clocks for [`small_hd_wave`](../../../../wave-array/rtl/small_hd.sv).
The block compares two 12-bit words, computes four three-bit Hamming
distances and returns eight output bits two rising edges after launch.

**Each layout needs its own timing table.** The unmodified block had
no usable preset. Its TT data window was 607–612 ps, while the clock
pins needed at least 673 ps and the directional pulse check needed
649 ps. FF and SS already failed on data timing. The
[rejected table](hd/table.json) has no entries. The
[balanced layout](../../arithmetic/README.md) adds 12 delay cells and
changes four XOR drivers. Its routed area rose from 956 to 1087 µm².
That saves 85 µm² against the registered version. A dedicated
[monitor and controller](../../../../wave-physical/sensor/README.md)
plus the 190 µm² free-running bridge would add 1479 µm², more than
the whole block, even before clock generation and inter-block wiring.

## Choose the clock

[Autotune](../../../../wave-eda/calibration/README.md) intersects the
two-cycle setup, hold and internal limits with both pulse checks. It
tests a 100 ps period grid with 5 ps jitter and 1000 ppm drift. The
[table](hd25cbm/table.json) uses the candidate with the most remaining
period margin. At TT both 800 and 900 ps fit. The latter leaves 61 ps
after guards. The test words check arithmetic independently of clock selection.

| Library | Balanced interval (ps) | Rising / falling taps | Code | Period (ps) | Margin (ps) |
| --- | ---: | --- | ---: | ---: | ---: |
| TT | 734–967 | 01 / 10 | 2 | 900 | 61 |
| FF | 462–587 | 11 / 00 | 1 | 500 | 32 |
| SS | 3259–3347 | 00 / 11 | 3 | 3300 | 32 |

At startup the [controller](../../../../wave-array/calibration/README.md)
probes the routed monitor on a 10 ns reference. The external source
model sees the requested code. Only SDF selection uses the library name.
For a new layout, include [`--launch-aware`](../../../../wave-eda/calibration/README.md#screen-the-launch-inputs)
if the source changes data half a period after output bit zero's clock.
That [independent selection](hd25cbm/launch.json) returned the same
three entries here. Over 24 inputs and both edge directions, the smallest
input setup and hold margins were 149.608 and 236.547 ps.

## Deliver and check the clock

Both [gated](hd25cbm/measured.json) and [free-running](hd25cbm/ungated.json)
CAE VCS runs passed 10,000 consecutive launches per library, three drain
cycles and four restart words. All eight receiver pins were checked.
Comparing against the one-cycle index produced 9840 mismatches in each
run. Both use the RTL controller, routed sensor and arithmetic SDFs,
and a modeled external source.

The gated bench samples a bridge output at the falling edge. The
[standalone bridge](../../../../wave-physical/clock/README.md) misses
that deadline at all three rates. At FF the guarded high phase is
244 ps and the output can take 461 ps even at nominal delays.

The [free-running bridge](../../../../wave-physical/clock/fast/README.md)
keeps the clock connected during warm-up and drain. It marks which
outputs count. Launch `n` reaches Q after capture edge `n+2`. A
consumer uses the local output-bit-zero clock at `n+3`. The bench
associates the raw-edge valid token with this local read. The separate
bridge and receiver timing study checks that phase relationship.
During restart the source waits two falling reference edges after unlock
before reloading word zero so the last raw pulse can clear the launch tree.
The [trace checks](hd25cbm/traffic.json) include 40 held-word reads
during handoff across the three corners. CPU and CUDA replays match
both [gated](../../../../wave-eda/replay/results/auto_hd25cbm.json) and
[free-running](../../../../wave-eda/replay/results/raw_hd25cbm_idle.json)
traces. This leaves inter-block routing, source implementation and
sensor-to-data tracking across local variation to verify.

## Try another design

The [gate exporter](../../../../wave-physical/gate/trial.py) has eight
built-in wave tops across parity, Hamming distance, dot products and
tiles. For a new two-bank block, supply a
[port manifest and 10,000 input/answer pairs](../../../../wave-physical/gate/custom/README.md).
The calibrated bench expects one rising-edge clock, no intermediate
registers, two-cycle capture and one launch per cycle. The free-running
example assumes the local read edge arrives within one raw period.
Check each candidate against its own source and consumer timing. Rebalance and
repeat the route if the solver returns no usable code.

## Reproduce

From `wave-lab`, verify the saved screens and both run summaries
without a simulator. Expect `hd` rejected and `hd25cbm` passing.

```sh
python3 -B reports/calibration/example/check_example.py
```

For a fresh run, follow the [route setup](../../../../wave-physical/route/README.md)
in `wave-physical`. Reuse the two existing routes or build
`small_hd_wave` with `--rtl ../wave-array/rtl/small_hd.sv --bits 24 8 0`.
The `hd` route has no edits. The `hd25cbm` route uses the
[bound repair plan](../../arithmetic/plans/hd25cbm.json). Use fresh
export names and a matching [sensor build](../../../../wave-physical/sensor/README.md).

```sh
sensor=build/sensor/monitor1
route=build/trials/hd25cbm/route/small_hd_wave
gate=build/gate/hd_demo
table=build/hd_demo.json
python3 -B gate/trial.py "$route" hd_demo --preflight
python3 -B ../wave-eda/calibration/autotune.py "$route" --gate "$gate" \
  --sensor "$sensor/results.json" > "$table"
python3 -B closedloop/prepare.py "$gate" "$sensor/gate" "$table" hd_gated
../wave-lab/scripts/cae.sh wave-closedloop hd_gated
python3 -B clock/fast/raw.py "$gate" "$sensor/gate" "$table" hd_raw_clock
../wave-lab/scripts/cae.sh wave-closedloop hd_raw_clock
```

Set `LOGS` to the second run directory printed by the launcher.
`python3 -B clock/fast/traffic.py "$LOGS"` checks the actual raw edges,
valid tokens, read times and Q values. For the rejection case repeat
only preflight and autotune on `hd` under fresh names. Autotune exits
with status 1 and writes the reasons in the JSON.
