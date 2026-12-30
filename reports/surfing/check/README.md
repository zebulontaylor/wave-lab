# Check pulse histories offline

Run from `wave-lab` with Python 3.10+ and the sibling checkouts present.

```sh
python3 -B reports/surfing/check/verify.py
python3 -B -m unittest discover -s reports/surfing/check
```

The [verifier](verify.py) names every required trace. Each line reports the
launch count and peak number of waves in flight. A missing trace, an extra
edge or a wrong result stops the check. The [comparison](../README.md) also
records each trace's SHA-256 digest.

To preview a single physical case, give its path relative to
`wave-physical/surfing`. Repeat `--physical` to check several files.
The following command reports two waves in flight for 16 launches.

```sh
python3 -B reports/surfing/check/verify.py --physical macro/traces/eight_tt.json --json
```

The filename selects the experiment before the verifier reads the trace.
JSON output identifies each source by its workspace-relative `trace_path`.
To make a verified physical case mandatory, add the same path to
`PHYSICAL_CASES` in [verify.py](verify.py), then regenerate the
[comparison](../README.md). A preview leaves the comparison unchanged.

## Assign pulses to launches

The [decoder](decode.py) merges the two rail histories of each bit in time
order. Every launch needs one pulse per bit and a low interval before the
next pulse. Outputs at a single stage must also return to spacer together.
For sums stored at several stages, each bit uses its own measured timing
leaf. The checker requires both rails of that bit to reset before the next
pulse and all 40 stored bits to agree at one read. `min_pair_spacer_ps`
measures the shortest reset per bit. A negative `min_spacer_ps` means the
output bus had no common low interval between some adjacent words.
A rail qualifies for launch `i` only if it rises within half a period of
that launch's timing pulse. The first and last taps anchor the input and
output respectively. These checks use every recorded half-supply crossing,
including startup and drain. They run before the decoder compares the
packed words with independent unsigned arithmetic.

For a [shared transmitter](../../../../wave-physical/surfing/optimized/),
all four physical output pairs must agree with the same logical bit.
The tile's input spans include all 256 pairs. A missing, delayed or
incorrect copy can therefore affect the check even when the first pair
of each transmitter behaves correctly. The 450 and 460 ps trials and the
keeper-parity tiles include all 64 transmitter timing leaves. The verifier
follows each leaf to its spine tap and uses that leaf's measured edges
to assign launches to its four pairs. This separates distribution delay
from the delay through the transmitter.

The [guard checks](guards.py) compare each changing input ramp with the
preceding and following transmitter pulses at 10% and 50% of supply.
A correct stored word can still have a negative launch guard. The
[lean controls](lean.py) check failed resets and receiver reads separately.
Shifted reads must use the same transient and Q crossings as the original.

* **Peak in flight** counts a word from its last input rise up to its
  first output rise. It excludes time spent holding a completed result.
* **Latency** runs from the first input rise to the last output rise.
* **Aperture** is the earliest output fall minus the latest output rise.
  A negative value means there was no instant with all bits simultaneously
  active. A receiver with one latch per bit can retain those pulses and
  present a complete stored result at the specified read edge.
* **Spacer** is the time between the last output fall and the next word's
  first output rise.

## Evidence behind the timing pulses

For [schematic ngspice traces](spice.py), the checker regenerates the deck, checks
its digest and follows each timing input back to the shared clock.
For a clocked chain, it checks both paths into each pulse shaper. For
[GasP](../../../../wave-physical/surfing/gasp/), it follows every state
wire from the injector through the last stage to the drain.
It verifies the root and every spine tap. The dot product
and tile also require a gate pulse from the previous wave that spans the
next input's rising edges. The checker compares its rail, stage and width
with that launch and checks every Q transition against the stored word
at the designated read. The
[grouped tile control](../../../../wave-physical/surfing/tile/grouped/tile_data25_timing0_split_arith.json)
must match the deck with 8,480 arithmetic transistor thresholds shifted
by ±25 mV. The nominal deck has a different digest.

The usual read is two periods after the root edge. The 14-level
shared-transmitter tile at TT uses three periods at 520 ps and three periods
plus 120 ps at 480 ps. Both read 1,560 ps after launch. The checker requires the earlier
two-period control and all alternate reads on the same transient. It
recovers settled bits from Q crossings and checks the masks of wrong
and unsettled bits against the recorded voltage windows. Reconstructing
the 10–90% windows or internal analog waveforms requires the raw
ngspice samples.

The [directed 400 ps trial](../../../../wave-physical/surfing/optimized/stress.py)
uses native launches 0, 1 and 8400–8403. The checker rebuilds the 195 data
changes across the 64 input bits and requires all other deck lines
to match the original 400 ps circuit. The 800, 1200 and 1400 ps reads fail.
The 1600 ps read stores all 240 result bits. Check this separate sequence with

```sh
python3 -B reports/surfing/check/verify.py --physical optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70_stress.json --json
```

The 480 ps compact tile uses a 1540 ps read for both the six-word burst and
the [eight-word trial](../../../../wave-eda/surfing/inset/tail480_witness.json).
The 1500 ps read leaves only 5 ps before the sample on the longer burst.
The [440 ps trial](../../../../wave-eda/surfing/inset/tail440_witness.json)
loses bit 18 on launch 2, even though the original six words passed.

The [FF repair](../../../../wave-physical/surfing/tile/repair/dot4_ff.json)
repeats the failed four-word sequence. The checker verifies that only
32 inverter widths changed and measures how long both inputs to XOR 474
were active together on each launch. The repair records **one wave in
flight**. Some old pulses remain high when the next input rises, but all
result bits have already risen. The checker verifies this ordering and
reports the corrected stored words separately from the overlap measurement.

At [600 ps](../../../../wave-physical/surfing/tile/repair/dot4_ff_period600.json),
the same circuit and operand sequence have **two waves in flight**.
Each new input completed 50.930–59.108 ps before the preceding result's
first rise and 76.204–89.889 ps before its last rise. The checker compares
both times and checks that only source timing and the transient stop time
changed between these runs.

The [0.95 µm taper](../../../../wave-physical/surfing/tile/tapered/dot4_ff.json)
uses six words, including a repeated final input. In four of the five
adjacent pairs the new input arrived between the first and last output
rises of its predecessor. The checker reports those partial results
separately. The peak count still measures time to the first output rise.

The [directed TT check](witness.py) reconstructs replay windows 102–105
and 3550–3553 and verifies the measured pulse sequence on every result bit.
On replay launches 104 and 3552 neither rail of XOR 474 reached half supply.
The checker requires the latch to retain its earlier value and verifies
the resulting wrong words. This negative control has a separate entry in
the comparison. The [paired repair](../../../../wave-physical/surfing/tile/witness/dot4_tt_repair.json)
uses the same eight input words. The checker compares the decks, then
reconstructs XOR input overlap, gate delay and pulse width on both affected
launches.

The [adder](../../../../wave-physical/surfing/arithmetic/) archives include
every internal rail. In the ten-stage circuit, all four first-stage pulses
from the next launch must overlap all three final sums from the current
launch. `min_stage_overlap_ps` gives the shortest such interval across
adjacent launches. The `ports` case adds static transmitters and receivers.
Its stored word must be stable for 20 ps on each side of the two-period
read. The verifier uses half-supply transitions for this check. The
transistor run separately measures the voltage swing.

For the [extracted adders](macro.py), the checker regenerates the
layout drawing, compares its hash and checks the recorded extraction and
deck identifiers against the [five-stage](../../../../wave-physical/surfing/macro/results.json)
or [eight-stage](../../../../wave-physical/surfing/macro/eight.json) run report.
It checks the launch schedule, inverter delays, rail pulses and stored
words at all 81 or 114 terminals. On five stages it verifies that all old
result bits have risen before the next complete input. On eight stages
the next input must complete before any old sum bit rises, with a previous
arithmetic pulse still high. Rebuilding the RC netlist requires the
physical toolchain.

Four five-stage controls repeat the same addition with opposite transmitter
threshold shifts and with assist enabled or grounded. The checker compares
each rail's rise across the two shifts, then subtracts the shift of its
local timing tap to isolate changes in phase.

For [registered circuits](boundary.py), the verifier checks both banks
using the local clock edges. Launch data must be stable across each
transmitter pulse. The result for launch `i` must reach the capture
register at edge `i+2` and appear on its output before the read. The last
two clocks repeat the final input so the pipeline can drain. They count
toward pulse checks and are excluded from the useful launch count.

The [native replay](../../../../wave-eda/surfing/native/) saves a separate
16-word burst starting at input 256. The checker regenerates those inputs,
matches the per-level timing pulses to the loaded chain measurements and
checks receiver width, gap, setup and hold. After the measured burst, replay
repeats the last measured timing row one period later for each new wave.
These short traces let the checker inspect individual pulses. They don't
reproduce the long replay or bound untested timing variation.

The one-cycle control deliberately reads the tile a cycle early. The first
sample is empty. Each later sample returns the preceding launch. The checker
reconstructs that shifted sequence for all 10,240 words and compares its
digest and number of differing bits with the saved run. Consecutive words
can produce identical sums, so a wrong launch index still counts as a
failure when every value matches.
