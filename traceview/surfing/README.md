# Follow a timing pulse through arithmetic

From `wave-lab`, render the saved ngspice transients using Python 3.10+ with the sibling checkouts in place.

```sh
make surfing-view
python3 -B -m unittest discover -s traceview/surfing
```

Open `build/surfing.html` directly in a browser. The HTML contains its data and works offline.
For a 2×2 burst, select the estimated area link near the top to compare its
launch rate with one-cycle and registered tiles on the 1 ps clock grid.
The comparison links to the [full frontier](../../build/pareto.html#surfing).

Open [three waves](../../build/surfing.html#three) to inspect the 460 ps TT tile.
The input ramp centers 41 ps after the clock rise. At launch 2 the transmitter
finishes encoding all 256 pairs at 1,424.392 ps. Gate 1649 still carries launch
0 and gate 1153 carries launch 1. The first output of launch 0 rises 35.113 ps
later. Use **Show three waves** after moving the cursor.

Input 0’s high rail stays above half supply for 196.287 ps on launch 2,
then below half supply for 263.664 ps before launch 3 reuses it. This gap
includes time for the gate to reset. Expand **What happens in the gap?**
for a separate replay at the final buffer driving result bit 39.

The 3T + 230 ps read gets all 240 bits right. The +41 ps input setting leaves
106.621 ps of clearance at 10% supply. Select **Input center** and choose
−92 ps to see the [original setting](../../build/surfing.html#original).
Its next ramp starts 25.898 ps before the transmitter falls below 10% supply.

**How the fast pulse forms** follows the selected output by default. Choose
tap 0 to inspect the launch pulse or any later tap on that timing chain.
Each inverter pair delays the clock edge. An AND gate combines that local
clock with its delayed complement. The viewer reads the inverter counts
from the SPICE deck and the pulse width from the tap's half-supply crossings.
The saved tile bursts omit the individual gate's fast-pin crossings.

The [400 ps TX4 burst](../../build/surfing.html#fast) reads at 4T. Six
words passed, but a longer fitted replay flagged pulse recovery.
The [480 ps extended inset](../../build/surfing.html#tail3) reads at
3T + 100 ps. That read also passes the
[eight-word check](../../../wave-eda/surfing/inset/tail480_witness.json).
The earlier 1,500 ps read left just 5 ps before sampling in that check.

The [compact tile](../../build/surfing.html#compact) uses stronger gates,
480 ps spacing, a +70 ps input offset and a 3T + 20 ps read. It passes the
10% check. An older pulse can still be high after the first output appears.
Only two words at once are waiting for their first output. On launches 3
and 4 the output rails have no common high interval. Individual latches still
hold all 40 bits at the read.

Open [Routed TX2](../../build/surfing.html#routed) for the original 680 ps
circuit or [Guided TX2](../../build/surfing.html#guided) for the 640 ps
circuit after the routing repair. Both use extracted coupling between nets.
The highlighted tap drives **Fast** through the distribution tree.
**Driver** marks the selected gate output before the wire. **RX** shows
the signal at the receiver. The voltage plot uses the receiver rails, the
actual fast pin and the held Q bit. Change **Result bit** or select another
output cell to follow its local branch.

The guided 640 ps waveform shows six passing words. A
[nine-word test](../../../wave-eda/surfing/transfer/routed/guide640_extremes_observed.json)
lost bit 18 at 1,900 ps and missed reset at `n331`. Reading at 1,940 ±20 ps
recovers all the bits, but the reset failure excludes both read settings
from the [frontier](../../build/pareto.html#surfing).
The [660 ps retest](../../../wave-eda/surfing/transfer/routed/guide660_extremes_observed.json)
passes the same nine words at 1,940 ±20 ps.

The [wire paths](../../../wave-physical/surfing/compact_repairs/rails.svg)
compare the original and revised routing. The
[tile layout](../../../wave-physical/surfing/assembly/tile.svg) shows
the revised wires. The tile measurements exclude boundary registers.
The area estimate includes an allowance of 2,221 µm² for those registers
and their clock cells.
The separate [624 ps comparison](../../../wave-physical/surfing/readout/registered-tile.json)
includes 64 launch latches, 40 capture flops and routed clocks. It
captures on edge n + 3. The output read is 160 ps after edge n + 4.
The six words passed. The [nine-word challenge](../../../wave-physical/surfing/readout/registered-tile-stress.json)
missed reset at `n379` despite 360 correct bits. The registered 624 ps result stays off the frontier.
The plots still show the selected held-output circuit.

To select individual simulations, pass the [renderer](render.py) their crossing files. Failed runs use separate arguments because they cannot pass the arithmetic checks.

```sh
spice=../wave-physical/surfing
python3 -B traceview/surfing/render.py "$spice/tile/dot4.json" "$spice/tile/repair/dot4_ff.json" \
    "$spice/arithmetic/traces/tt_ports.json" \
    --failure "$spice/tile/dot4_ff.json" --witness "$spice/tile/witness/dot4_tt.json" \
    -o build/adder-and-dot.html
```

## Read the measurements

- Select a launch to highlight its clock edge, timing taps, input and output pulses. The teal bars span the measured half-supply crossings. Choose **Full run** to see the complete burst.
- Use **Show overlap** or move the time slider. A word counts as in flight once every input bit has arrived and before any output bit has arrived. Violet marks another word in flight. The numbers in parentheses are decoded arithmetic results.
- Each bit has two rails. A pulse on rail 0 means zero, a pulse on rail 1 means one and both rails go low between words. **Common high** starts at the last output rise and ends at the first output fall across all bits of one word. The TX + RX adder, dot product and v1b tile store the result in Q, checked two periods after the root clock rise.
- In the five-, eight- and ten-stage adders, compare **Stage 1 valid** with **All bits valid**. Their intersection measures how long all four stage 1 bits of a new word and all three result bits of the previous word have one rail high at the same time.
- Choose a result bit to compare its local timing pulse with the rail voltages. For the tile, select a result cell to change the row and column. The timing chain shown is the one driving that output. The voltage plot uses the local fast pin after distribution.

**Timing correction on 3 + 1** compares ideal input pulses in separate ten-stage adder runs. Switch **Prior inputs** to compare adjacent early and late launches with [two unshifted predecessors](../../../wave-physical/surfing/review/adder.py) before each. The reported spread uses the worst output bit after removing the scheduled launch spacing.

Select **2 × 2 tile · v1b** for the [connected TT circuit](../../../wave-physical/surfing/tile/v1b/tile.json). Launch 3 returns 504, 540, 552 and 468 in row order. Choose a cell to follow its chain, then a bit to inspect the two rails and Q. The [tile comparison](../../reports/surfing/README.md) uses the measured 1,000 ps spacing of this six-word burst. The renderer rechecks the routed controls and estimated footprint. A finite burst gives no static variation bound.

## Inspect missed pulses

**Bit 8 failures** opens a separate view of XOR 474 in the four-product sum. Select a launch to compare both active inputs with the local timing pulse, both output rails and Q. The shaded interval shows when both inputs are above half supply.

- **FF · four words** uses a 700 ps period. The original circuit stored 644 instead of 900 on launch 1 and 411 instead of 155 on launch 3. The [independent check](../../reports/surfing/audit.py) reads all ten Q bits from the archived edges. Switch **Timing chain** to **Repaired** to see the same four words after resizing the later inverters. All four results are correct. The older pulses overlap the next inputs only after all ten output bits have arrived, so the peak count stays at one.
- **TT · directed** uses two [four-word sequences](../../reports/surfing/check/witness.py) at 1,000 ps. Launches 2 and 6 correspond to replay launches 104 and 3552. In both misses, the timing pulse reaches 10% of supply before the input overlap ends, but neither output rail reaches half supply. Choose **Repaired** to see the same launches store 249 and 248 after resizing. The XOR inputs now overlap for 96.193 and 97.133 ps.

Select **FF repair** in the circuit list to compare the 700 and 600 ps schedules on the same resized circuit. At 600 ps the receiver still stores all four expected words. Each new input arrives in full 50.930–59.108 ps before the first preceding output bit, bringing the in-flight count to two.

## Inspect the extracted adder

Select **8-stage adder · RC**. Use **Play** to follow one launch from the clock edge to the Q read. **Jump to** centers the cursor on a timing pulse or the intersection of the two stage intervals. At TT and 915 ps per launch, **Two words in flight** shows the next input word arriving in full at least 23.959 ps before the first output bit of the preceding word. **Stage overlap** shows the seven active rails in the first and last arithmetic stages. They overlap for at least 162.9849 ps across the 15 adjacent launch pairs.

Select **5-stage adder · RC** for the shorter layout. At TT and 680 ps per launch, the seven rails overlap for at least 25.584 ps. The first result edge still precedes the next complete input word, so the in-flight count peaks at one.

The [layout generator](../../../wave-physical/surfing/macro/route.py) supplies mask rectangles and cell positions in nanometers. The renderer checks the Magic drawing hash and the extracted transient records for [five](../../../wave-physical/surfing/macro/results.json) and [eight](../../../wave-physical/surfing/macro/eight.json) stages. Select a cell to locate its output probe on metal 2. The gold outline marks the driving cell. The gold dot marks the named probe, which can sit at another cell on the same net. Probe times apply at that point along the distributed wire. Colored cells show pulse activity and launch numbers. The digit after the launch number identifies the active data rail.

Select `f3` and turn on **Trace net** to see the metal 2–4 route from the pulse shaper to four relay cells. Open **Extracted adder timing and energy** to compare the simulated launch rate, common Q window and VDD energy across corners. Each corner uses a separate clock period.

To view only the extracted layout, run this command from `wave-lab`. Add `--save-samples` to refresh the final-gate voltage samples from `../wave-physical/build/surfing/macro/long/tt.raw`. The eight-stage version uses `traces/eight_tt.json` and reads `../wave-physical/build/surfing/macro/eight/eight_tt.raw`.

```sh
python3 -B traceview/surfing/render.py --macro ../wave-physical/surfing/macro/traces/tt.json \
    -o build/surfing-macro.html
```

## Refresh the voltage samples

Use the same command with freshly generated trace JSON files. The renderer looks for `trace.raw` beside each connected dot product or tile result. For adders it looks for the named raw file alongside the `traces` directory or under the demo's `build/surfing/arithmetic` directory. It checks the [circuit and rail events](../../reports/surfing/check/spice.py) and compares the raw crossings with the JSON.

To update the compact [sample files](samples/), pass `--save-samples` with fresh traces. For `--failure` and `--witness`, use the run's `failure.json` beside `trace.raw`. Each gzip file holds all solver timesteps for the voltage plots, rounded to 1 µV and 10⁻⁶ ps. The filename uses the first 16 digits of the deck hash. The sample key includes the crossing record and the raw payload hash where available. If the raw and compact waveforms are both absent, passing runs show only the measured crossings. The failure panel requires voltage data. Mismatched samples stop the render.

The two TX2 views require their saved samples. To regenerate them from
local route files and raw traces, start in `wave-lab` and run

```sh
python3 -B traceview/surfing/render.py --save-samples \
  ../wave-physical/surfing/compact_rc/evidence/tile680_coupled.json \
  ../wave-physical/surfing/compact_rc/evidence/guide640_coupled.json \
  -o build/routed.html
```

[The exporter](routed.py) checks the deck, graph and binary payload
hashes, then compares all five overlaps with the saved receiver records.
The offline reader checks all 256 transmitter pairs, 40 receiver pairs
and the held bits at the selected read and 20 ps on either side.
