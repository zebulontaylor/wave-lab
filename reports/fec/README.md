# RS(544,514) throughput and buffering for 800GBASE-R

The [striped receiver](../../../wave-array/surfing/fec/gearbox/fec_striped.sv)
returns the first corrected row **196 clocks** after the transmitter accepts
the first input row, versus **365 clocks** with the
[banked receiver](../../../wave-array/surfing/fec/gearbox/fec_link.sv).
Both links processed 544 consecutive 1,280-bit rows in CAE VCS. The test
includes 96 consecutive words at the 15-symbol correction limit.

**800 Gb/s is the target.** The tests establish the transactions and their
clock counts. At the required 664.0625 MHz, 196 clocks would be 295.15 ns.
The [mapped key solver](../../../wave-array/surfing/fec/key/README.md#tt-mapping-screen)
alone needs 3,149.838 ps at typical delay, more than twice the 1,505.882 ps
target. Neither complete link has routed timing or a measured power result.

Run `make fec-view` from `wave-lab` and open [the link inspector](../../build/fec.html).
Select **15 errors** to follow the last message symbols and the first parity
symbols of word 0A through the channel. Select **Rejected** for an error
the decoder cannot correct. Switch receivers to compare the same word.
**Key solver TT** projects latency at that component's setup bound.

## What crosses the interface

The [IEEE 802.3 publication page](https://ieee802.org/3/publication/index.html)
provides the [four Annex 172A codewords](https://ieee802.org/3/publication/df/Annex_172A_Table_172A-3_to_Table_172A-6.txt).
The [PCS diagram](https://www.ieee802.org/3/dj/public/24_07/kota_3dj_01a_2407.pdf#page=4)
shows two flows, encoding, distribution and 32 logical lanes. The
[IEEE P802.3df lane budget](https://www.ieee802.org/3/df/public/23_01/0130/ran_3df_03_230130.pdf#page=4)
uses 26.5625 Gb/s per PCS lane. The [RTL boundary](../../../wave-array/surfing/fec/README.md)
takes four already separated words, two per flow. The caller handles
transcoding, markers, scrambling, lane distribution, deskew and physical
signaling. These tests stop at the codeword boundary.

| Stream | Bits per four-word group | Nominal rate |
| --- | ---: | ---: |
| MAC bit budget before 256B/257B transcoding | 20,480 | 800 Gb/s |
| FEC message, 4 × 514 ten-bit symbols | 20,560 | 803.125 Gb/s |
| FEC parity, 4 × 30 ten-bit symbols | 1,200 | 46.875 Gb/s |
| Coded stream, 32 × 26.5625 Gb/s | 21,760 | 850 Gb/s |

Each group takes 25.6 ns at line rate, or 17 clocks of 1,280 bits. Rows
0–15 carry 32 message symbols per word. Row 16 carries two message
symbols and 30 parity symbols. No extra parity cycle is available.
The resulting demand is 39.0625 million groups or 156.25 million
codewords per second. Application payload also depends on Ethernet
framing, interpacket gaps and traffic.

## Service and latency

The two links use the same 16 transmitter engines. A bank of four starts
every 17 ticks. Each engine handles 68 eight-symbol chunks and gets the
next word on the following tick. Its coded capacity at the target clock
is 53.125 Gb/s. The 16 engines together occupy all 128 symbol slots per
tick once full.

The banked RX repeats this arrangement. Striped RX gives each of four
words four parallel eight-symbol chunks. That removes both receive
gearboxes. It keeps all 16 input syndrome maps, 16 verification maps,
16 eight-position Chien maps and 128 Forney lanes. The extra constant
multipliers advance each fold and locator by 32 symbols between rows.
The [map generator](../../../wave-array/surfing/fec/gearbox/striped.py)
also applies the four offsets needed to combine the folds.

| Work for the first group | Banked edges | Striped edges |
| --- | ---: | ---: |
| Accept 17 input rows | 0–16 | 0–16 |
| TX engines accept 68 chunks | 18–85 | 18–85 |
| TX engines present systematic data and parity | 19–86 | 19–86 |
| TX rows leave the gearbox | 72–88 | 72–88 |
| RX samples the channel | 73–89 | 73–89 |
| Start accumulation through complete input syndromes | 91–160 | 73–93 |
| Launch locator solver through key result | 161–221 | 94–154 |
| Launch Chien search and Forney evaluation | 222 | 155 |
| First through last correction mask | 240–307 | 173–189 |
| Launch mask verification through syndrome result | 241–310 | 174–194 |
| Decoder readout | 312–379 | 196–212 |
| Corrected rows leave the link | 365–381 | 196–212 |

An output listed at edge *n* becomes visible just after that edge. A
downstream register uses it at *n + 1*. Ranges include both endpoints.
The banked receiver takes 292 clocks from RX sample to RX output and
the striped receiver takes 123. The other 73 clocks are 72 for TX and
one for the handoff. On continuous input, after the last row enters, the
last row leaves 365 or 196 clocks later. There is no propagation or
serialization delay in the XOR channel.

The [key solver](../../../wave-array/surfing/fec/key/fec_key.sv) takes
60 clocks to finish and accepts a new request after 61. Four solvers
per word position rotate at a spacing of 17 clocks. Each solver sees a
request every 68 clocks, leaving seven clocks before reuse. Three copies
per position would be 10 clocks short. The search, verification and
output streams have no spare rows at line rate. Each checks the full
word even when its input syndromes are all zero. No clean word passes a
slower corrected word. The two top levels have no downstream stall input.

The [schedule](schedule.py) also projects a separate
[four-context solver](../../../wave-array/surfing/fec/key/interleaved/fec_key4.sv).
With a fixed 240-clock response and 68-clock initiation interval, it
uses the entire service budget. Keeping full words through verification
would take seven slots per banked engine or 19 per striped engine,
raising link latency to 545 or 376 clocks. These are scheduling estimates
for a substitution outside the tested links.

## Storage and logic

[The slot model](schedule.json) checks address reuse for 128 consecutive
groups and [the tests](test_schedule.py) deliberately remove a slot or
delay service past its deadline. Each RX slot reserves 5,440 bits for
the received word, 5,440 for its candidate corrections and 308 for
syndromes, degree and flags. A banked slot stays reserved for
`221 + 68 = 289` clocks, so an engine needs five slots. A striped slot
stays reserved for `123 + 17 = 140` clocks and needs nine slots per
word position. The banked design reserves some idle space because
different engines reach their peak at different times.

| Allocated storage, bits | Banked | Striped |
| --- | ---: | ---: |
| TX gearboxes, 87,040 ingress and 87,040 egress | 174,080 | 174,080 |
| RX gearboxes, same geometry | 174,080 | 0 |
| Received words and masks | 870,400 | 391,680 |
| RX slot status | 24,640 | 11,088 |
| Gearbox staging registers, 5,120 ingress and 1,280 egress per direction | 12,800 | 6,400 |
| RX readout registers | 2,560 | 2,560 |
| Total for these boundaries | 1,258,560 | 585,808 |

[Hierarchical Yosys counts](../../../wave-array/surfing/fec/rx/README.md#compare-storage-and-logic)
separate array bits, flops and generic logic. The inferred arrays include
8,960 TX history bits (16 arrays of four 140-bit entries, three used).
The staging and readout registers appear with other flops. This accounts
for the difference between the boundary budget and inferred memories.

| Complete RTL | Array bits | Flops | Generic logic cells |
| --- | ---: | ---: | ---: |
| [Banked, midpoint registers](../../../wave-array/surfing/fec/rx/resources/fec_link.json) | 1,252,160 | 211,996 | 772,489 |
| [Banked, one-edge maps](../../../wave-array/surfing/fec/rx/resources/fec_link.json) | 1,252,160 | 146,396 | 789,401 |
| [Striped, one-edge maps](../../../wave-array/surfing/fec/rx/resources/fec_link_striped.json) | 585,808 | 150,234 | 795,258 |

Striping saves 53.2% of the inferred array bits and costs 3,838 extra
flops and 5,857 extra logic cells relative to the banked one-edge link.
The counts do not include physical memory periphery, clock trees,
dual-rail transmitters, pulse distribution or routed wiring.

## What timing supports

These are separate SKY130 component screens. Mapped bounds exclude the
routed link. Replacing a map with a pulse circuit also changes the
required register alignment. [Single-engine pulse tests](../../../wave-array/surfing/fec/rx/README.md#check-the-receiver)
use digital events for selected kernels and ordinary RTL for other
paths. A shorter launch period in those tests cannot set the clock for
the rest of the system.

| Component | TT result | Consequence at 1,505.882 ps |
| --- | ---: | --- |
| [TX encoder](../../../wave-array/surfing/fec/encoder/timing.json), buffered one-edge maps | −1,281.323 ps setup slack | The transmitter misses setup. The separate four-beat pipelined map still misses by 266.697 ps. |
| [Two-way syndrome fold](../../../wave-physical/pareto/fec/combined.json), then [balanced](../../../wave-physical/pareto/fec/balanced.json) | 1,695 → 1,342 ps | The balanced alternative meets the mapped TT budget at 188,353 µm². It has a different pipeline from the link. |
| [Buffered key solver](../../../wave-array/surfing/fec/key/timing.json) | 3,149.838 ps | The enable path exceeds the budget. The data path alone needs 3,043.595 ps. |
| Mask verification, wide gearbox, storage ports and release control together | No integrated timing | A separate pass on each kernel cannot certify these paths. |

At the key solver's mapped bound, if **all other stages** met that
period, one 1,280-bit link would be limited to 406.37 Gb/s coded or
382.47 Gb/s MAC equivalent. The 196-clock striped latency would be
617.37 ns. This is an optimistic throughput ceiling for that clocking
choice. The 850 Gb/s target needs 2,677.36 bits per tick there, at
least 34 independent eight-symbol chunks and 31 ideally pooled
61-tick solvers. Complete four-word banks would round 34 chunks up
to 36. The current 16-key array alone represents 1.991 mm² of mapped
cells. A 31-key pool costs 3.858 mm² before dispatch or reordering.

Two complete copies would process 2,560 bits per tick at 332.03125 MHz.
To avoid losing the seventeenth row, send whole even groups to one copy
and whole odd groups to the other. A linear two-row bus sometimes
contains row 16 of one group and row 0 of the next. It needs a demultiplexer
and buffering to present synchronized groups. This clock still needs
3,011.765 ps, shorter than the key bound. Three complete copies would
require 3,840 parallel bits, 48 key solvers (5.974 mm² of key cells)
and 1,757,424 inferred array bits for striped links. They could target
221.354 MHz for the same aggregate demand, subject to timing, repacking
and ordered output. The replication arithmetic omits these interface
costs. No wider link was routed or simulated.

### Cost of one partial syndrome

The [routed four-symbol midpoint control](../../../wave-physical/pareto/fec/fec4d2.json)
evaluates only root 17. VCS checked 10,000 launches per corner at
1,130 ps TT, 728 ps FF and 4,846 ps SS. At TT, the 2,793 µm² circuit
accepts 35.40 Gb/s of input bits. The SPEF and Liberty estimate gives
8.190 pJ per partial. The [pulse experiment](../../../wave-physical/surfing/fec/summary.json)
uses a different electrical model. In the estimated-wire training trial
at 720 ps, a 5 ps transient step gave 32.040 pJ per occupied clock over
five common intervals and 39.799 pJ per useful result including burst
overhead. Its cell area is 8,146.6 µm². These numbers describe one
partial on short activity samples.

At 128 symbols per tick, computing that one root in four-symbol pieces
would take 32 such circuits per pass. Linear cell-area scaling gives
0.0894 mm² for the registered control or 0.2607 mm² for the pulse trial.
At 21.25 billion partials/s, retaining each respective occupied energy
would imply 0.174 W or 0.681 W for that single root. Neither figure
includes folding, other roots or the rest of FEC. Distinct roots have
different XOR supports and can share logic, so multiplying either value
by 30 would not estimate a complete decoder.

## Replay or replace the evidence

From `wave-lab` with Python 3.10+ and the sibling checkouts, run

```sh
python3 -B reports/fec/schedule.py --check
python3 -B reports/fec/schedule.py --period-ps 3149.838
python3 -B -m unittest discover -s reports/fec
make fec-view
```

[The two archived digests](landmarks.json) bind the reconstructed trace
bytes to the returned CAE logs. After the last reset the trace contains
38 groups, including 32 consecutive groups and six with 24 deliberate
input gaps. Both receivers returned 14 clean words, 132 repaired words
(114 with exactly 15 changes) and six forced failures. The test injected
1,908 symbol changes, including 769 in parity. For each forced failure
the first 15 syndromes vanish and the next is nonzero. This excludes
every error of weight at most 15 because the first weight-many equations
form an invertible Vandermonde matrix. Other patterns beyond 15 errors
can miscorrect. The [independent decoder](../../../wave-array/surfing/fec/decoder/README.md)
checks all 152 returned words.

Use [the CAE launcher](../../README.md#run-vcs-on-cae) for fresh VCS
runs. Run `make wave-fec-link`, then `make wave-fec-striped`. Both must
report `frames=38` and successful validation. To replace the digests,
pass the returned run directories in that order.

```sh
python3 -B reports/fec/evidence.py --capture \
  ../wave-array/build/vcs/run.BANKED ../wave-array/build/vcs/run.STRIPED
```

Run `make fec-check` for the wider regression with Yosys, or `make fec-annex`
to check the published example words. The [signal contract](../../../wave-array/surfing/fec/README.md)
describes packing and reset behavior.
