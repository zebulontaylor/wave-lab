# Train the routed tile's read phase with known answers

A startup controller can test an **end-to-end read** by launching known
matrix products and comparing each 40-bit answer at several delays.
The [selector](search.py) needs the launch period and sampled words.
It gets no corner label, wire delay, voltage or reset measurement.
The [separate qualification step](replay.py) can veto a setting.
At 640 ps on the original route, all 240 training bits match at the
chosen delay even though gate 574 fails to reset.

The [coupled tile](../../../../wave-physical/surfing/compact_rc/) has
asynchronous storage on its outputs. These results sample those outputs.
They exclude the clock tree, setup, hold and insertion delays of an
added sampling bank. The [registered dot](../../../../wave-physical/surfing/readout/REGISTERED.md)
is a different circuit. The [earlier replica](../presets/) used different
arithmetic wiring and cannot supply the periods used here.

For another arithmetic block, use the [automatic launch and read
search](AUTOMATIC.md). To choose only the read phase at a preset
launch period, use the [known-answer interface](BLOCKS.md). It
accepts a bus of any width.

## What the replay selects

At 680 ps on the original route, the six-word search picks a read
1,944.375 ps after launch. This leaves 9.875 ps beyond the 27 ps guard
on the hardest of four additional bursts. Raising the row 0 operand
NMOS thresholds by 25 mV and lowering row 1 by 25 mV moves the
selection one step later. A fixed 1,955 ps read also passes these
recorded cases. The tests demonstrate how to select or reject a phase,
without establishing a throughput gain over a qualified fixed read.

The [29-word directed run](../../../../wave-physical/surfing/compact_rc/evidence/tile680_directed.json)
uses a longer sequence that includes some earlier vectors. It leaves
19.875 ps beyond the guard at the same read. All three preselected
codes, 183 through 185, survive that run.

Each row starts with the same six inputs. The reserve is the shortest
distance to either end of the 10%/90% Q interval after subtracting the
guard. It includes the additional bursts for that row, where present.
Times are in ps. The last column applies the offline mask.

| Route and condition | Period | Proposed code | Delay | Least reserve | Decision |
| --- | ---: | ---: | ---: | ---: | --- |
| Original TT | 680 | 183 | 1,944.375 | +9.875 | Accept |
| Original TT with threshold split | 680 | 184 | 1,955 | +20.5 | Accept |
| Original TT | 650 | 190 | 1,929.688 | +5.188 | Inhibit |
| Original TT | 640 | 192 | 1,920 | +0.5 | Inhibit |
| Original SS | 2,160 | 182 | 6,142.5 | +6.859 | Inhibit |
| Original FF after power ramp | 450 | 177 | 1,244.531 | +22.031 | Inhibit |
| Original FF with solver warning | 450 | 177 | 1,244.531 | +22.031 | Inhibit |
| Guide repair TT | 640 | 192 | 1,920 | −19.5 | Inhibit |
| Guide repair TT with threshold split | 640 | 193 | 1,930 | +5.5 | Inhibit |
| Guide repair TT with reversed split | 640 | 192 | 1,920 | +10.5 | Inhibit |
| Guide repair TT with faster timing pulses | 640 | 191 | 1,910 | +10.5 | Inhibit |
| Guide repair TT | 660 | 187 | 1,928.438 | −11.0625 | Inhibit |
| Guide repair FF after power ramp | 430 | 184 | 1,236.25 | +16.25 | Inhibit |
| Guide repair SS | 2,160 | 181 | 6,108.75 | +25.215 | Inhibit |

The digital comparison alone accepts two unsafe rates on the original route.
At 640 ps, the [reset audit](../../../../wave-physical/surfing/compact_rc/evidence/tile640_coupled.json)
finds one driver and two input violations. Rail `n574` bottoms out at
221.77 mV against a 180 mV reset limit. At 650 ps, a
[new six-word context](../../../../wave-eda/surfing/transfer/routed/tile650_neighbor_observed.json)
passes all 240 bits with 20.8125 ps to spare at code 190. The same
rail reaches a minimum of 342.81 mV between pulses and two inputs
also fail reset. Changing the read delay cannot correct either failure.

At SS, each trace covers only 35 of 65 codes. FF and SS lack
disjoint holdouts. The [guide FF run](../../../../wave-physical/surfing/routed_pvt/guide_ff.json)
starts its audit at 1,500 ps, after power-up and before the first
launch at 1,700 ps.

The repaired route shows why the proposal and decision differ. The
[threshold split](../../../../wave-physical/surfing/routed_pvt/guide_split.json)
leaves 22.5 ps before the proposed nominal read at 1,920 ps. That
covers the 20 ps observation allowance but misses the extra 7 ps
read error budget by 4.5 ps. The [seven extra nominal words](../../../../wave-physical/surfing/compact_rc/evidence/guide640_complement.json)
produce the same miss.

A [nine-word stress burst](../../../../wave-eda/surfing/transfer/routed/guide640_extremes_observed.json)
leaves only 1,912.5–1,962.5 ps, narrower than the 54 ps needed for
both guards. Pair 331 also fails reset. The controller therefore
vetoes **every** 640 ps code on the guide repair, including the split's
1,930 ps proposal. See the [reset screen](RESET.md) for a way to choose
a few internal pairs to inspect in offline qualification.

At 660 ps, the [same nine stress words](../../../../wave-eda/surfing/transfer/routed/guide660_extremes_observed.json)
pass internal pulse and reset checks. The frozen 1,928.4375 ps read
gets all 360 digital samples right but falls 11.0625 ps short of the
guard. Only code 189 at 1,949.0625 ps clears the guard on both bursts.
That code was identified from the holdout and cannot replace the
failed prediction in this trial.

## Startup sequence

1. Select an externally qualified period for this specific route. Keep
   downstream results invalid. Drive 30 ps input ramps centered 70 ps
   after the launch edge. The controller does not discover a safe period.
2. From a clean start, launch the six known words from [the training
   burst](samples/tile680_coupled.json) at consecutive edges. The last
   two words repeat to exercise reset. The expected sequence toggles
   all 40 result bits. Read all bits at the same delay after each launch.
3. Repeat with delays `k × T/64`, codes 160 through 224. The integer
   part selects the second or third return cycle. The low six bits
   select the phase within the cycle. Count a code only if every bit
   of every word matches. Require a single run of passes with observed
   failures on both sides. Any missing data inhibits operation. If a
   saved trace ends after the second boundary, the replay reports the
   candidate code for diagnosis.
4. Compute the midpoint rounded down. The revised policy picks **one
   phase step later**. Require passing tests on both sides extending
   at least `20 ps + 2e + T/64`, with `e = 5 ps + ceil(delay/1000)`
   for delay in ps. Compute e at the latest passing code to cover
   the whole run. Two e terms cover relative placement between
   training and use. The extra step reserves one unsampled interval.
5. Accept the proposed code only if it belongs to the mask for this
   route and period. Otherwise inhibit the source. A change of layout,
   load, clock contract or trial period requires new qualification.

A physical implementation could repeat the pattern once per code with
a programmable sampler and a checker outside the high-rate path. This
would require 390 launches plus resets, fill and drain at full resolution.
The experiment instead replays one deterministic transient per burst at
each requested time. It assumes a reproducible launch and an ideal
half-supply comparator. No sampler, controller or programmable phase
source was built. The error budget is an assumption. It shifts read
times without changing the simulated launch waveforms.

## Qualification and held-out tests

[The extractor](extract.py) checks the raw ngspice payload against the
simulation hash. It interpolates Q at the requested instants and records
only digital words for the search. It also supplies two separate sweeps
with every training sample early or late by e. They are sensitivity
tests. The `mixed` entries in [the replay](results.json) also consider
independent early, nominal and late choices for each launch at every
code. One strobe applies to all 40 bits of a word. The enumeration
uses the common complete prefix and collapses equivalent outcomes to
pass or fail at each code. It cannot bound intermediate sampling times.

At 680 ps the nominal hardware can propose codes 182, 183 or 184 with
those shifts. The mask blocks 182 because a nine-word burst misses
the guard by 0.75 ps. The split can only propose 183 or 184. With
32 phases the unshifted sweeps both choose 184. At 16 phases neither
has enough passing samples around the candidate.

The baseline policy uses the rounded-down midpoint. The one-step
adjustment was fitted after seeing the original six-word runs, the
initial six-word 680 ps holdout and the first six guide words. It
stayed fixed for the [nine-word stress case](../../../../wave-eda/surfing/transfer/routed/tile680_extremes_observed.json)
and the [six unseen guide words](../../../../wave-physical/surfing/compact_rc/evidence/guide640_heldout.json).
The midpoint misses their read guards by 0.75 and 9.5 ps respectively.
The later setting clears them by 9.875 and 0.5 ps.

The offline mask intersects phase codes over the
[recorded bursts](results.json) for one layout, startup and period,
including any [threshold split](../../../../wave-physical/surfing/routed_pvt/).
At least one burst at that rate must have inputs disjoint from the
training sequence. This does not imply independent coverage at every
threshold assignment. For instance, the disjoint 680 ps trials use
nominal thresholds. Each applicable burst must pass its internal
pulse, launch and solver checks. The proposed read must lie at least
`20 ps + e` inside the common 10%/90% Q interval and match the digital
answer. A failed historical fixed read is re-evaluated at the new delay.
A solver warning remains disqualifying.

The mask uses offline evidence. At startup it can reject a candidate
but cannot steer the search toward a different code. Held-out words
are evaluated at the code chosen using the original six words. They
contribute to the final mask, so its coverage is limited to these
bursts. A pass cannot establish a safe setting for unseen traffic or
intermediate process conditions.

## Replay

From `wave-lab`, run the selector and the negative tests.

```sh
python3 -B reports/surfing/training/replay.py
python3 -B reports/surfing/training/sentinel.py
python3 -B -m unittest discover -s reports/surfing/training
```

The first command compares the search, masks and failures with
[results.json](results.json). To verify a sweep against the raw
transient when the original build is present, run

```sh
python3 -B reports/surfing/training/extract.py ../wave-physical/build/surfing/compact_rc/tile680_coupled
```

Expect 65 complete phase trials. No simulator or raw file is needed
for the archived checks.
