# Surfing arithmetic and the 2×2 tile

**The [routed TX2 tile](MEASUREMENTS.md#what-changes-on-routed-wires)
carried two complete words in flight.** On the original route, all
1,160 bits in **29 consecutive launches at 680 ps** matched at
1,950 ±20 ps. The revised route passed separate bursts of six,
nine and ten words at **660 ps**, equivalent to **1.52 billion
tiles/s** or **6.06 billion four-term dots/s** during the bursts.
Both used ideal clock and data sources and direct latch reads.

**The [fully registered 624 ps tile](MEASUREMENTS.md#routed-launch-and-capture)
failed a longer stress test.** Six initial launches returned all
240 bits on 40 output flops with 8.24 ps of hold margin. A nine-word
burst returned 360 correct bits but missed 18 driver resets. The six-word
trial still provides a [matched energy comparison](MEASUREMENTS.md#energy-on-the-same-six-inputs).
With startup and drain included, the surfing circuit drew **422.39 pJ**
per completed tile against **27.33 pJ** for `pipe2d`. Over three
fully occupied cycles the means were 282.32 and 23.95 pJ per cycle.

**[Weaker arithmetic cells](MEASUREMENTS.md#lower-bias-arithmetic-on-the-same-wires)
passed both the six-word test and the nine-word challenge at 1,095 ps.**
They averaged 216.09 pJ per occupied cycle, **9.02×** `pipe2d`.
The test reused the earlier route. Its estimated 48,396 µm² of cells
need new placement and wiring. An [independent placement](../../../wave-physical/pareto/stream/README.md)
uses 46,685 µm² and has no measured period.

**A separate compact tile captured all 240 bits at 480 ps spacing** with
[64 launch latches and 40 output flops](MEASUREMENTS.md#clocked-capture-at-480-ps).
One clock drove the input latches, four timing chains and the capture
network. Two complete words were in flight. The six-word TT burst
delivered **2.08 billion tiles/s** or **8.33 billion four-term dot
products/s** excluding fill and drain. This transistor simulation used
extracted arithmetic cells and estimated wires. The clock slew cleared
its limit by only 1.02 ps.

**The 440 and 460 ps `tail3` settings failed.** A [different sequence
of eight words](MEASUREMENTS.md#how-much-area-survives-the-read-guard)
left bit 18 wrong on the third word at 440 ps. At 460 ps a later
read recovered every output, but 17 relay pulses failed to reset.
Both settings had passed the original six-word burst.

**Three words overlapped** in the larger [TX4 circuit](MEASUREMENTS.md#faster-launches-and-later-reads).
At 400 ps it returned all results after four periods in two six-word
trials, equivalent to **2.50 billion tiles/s**. The fitted model flagged
recovery violations on the longer stream. At 460 ps the transistor
burst and 10,240-word model both passed with a 3½-period read.

## What the shorter period costs

Use the [interactive Pareto comparison](../pareto/README.md#compare-surfing)
to inspect the surfing and routed results at each corner.

At TT, 1.80 V and 25 °C, the routed controls passed 10,000 words in VCS.
The surfing cases below used short bursts in ngspice. Read times are
capture edges for the synchronous controls and scheduled output
observations for the surfing circuits below. The 104-flop row gives
the capture edge. Cell area excludes filler.
Rows with only output latches include 2,221 µm² for registers and a
clock tree absent from those simulations.

| Tile | Evidence | Period (ps) | Read (ps) | Million tiles/s | Cell area (µm²) | Billion tiles/s/mm² |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Registered cut](MEASUREMENTS.md#same-inputs-on-the-routed-tiles) | Routed | 3,000 | 6,000 | 333.33 | 10,453 | 31.89 |
| [Wave `tile_r3`](../calibration/robust/validation/README.md) | Routed, ±5% guard | 3,000 | 6,000 | 333.33 | 11,184 | 29.80 |
| [Pipeline `pipe2d`](MEASUREMENTS.md#routed-controls) | Routed | 2,385 | 4,770 | 419.29 | 10,981 | 38.18 |
| [Pipeline `pipe6`](MEASUREMENTS.md#routed-controls) | STA and VCS only, fails SPICE | 1,379 | 8,274 | 725.16 | 23,234 | 31.21 |
| [Pipeline `pipe8`](MEASUREMENTS.md#routed-controls) | Routed | 1,360 | 10,880 | 735.29 | 26,019 | 28.26 |
| [Registered weak cells](MEASUREMENTS.md#lower-bias-arithmetic-on-the-same-wires) | Earlier wire RC, projected area | 1,095 | 3,445 | 913.24 | 48,396 | 18.87 |
| [Surfing with 104 flops](MEASUREMENTS.md#capture-with-104-real-flops) | Schematic | 1,000 | 2,000 | 1,000.00 | 192,113 | 5.21 |
| [Surfing `cut2`](MEASUREMENTS.md#shared-four-pair-transmitters) | Routed RC, latches | 960 | 2,130 | 1,041.67 | 61,298 | 16.99 |
| [Surfing TX4, narrow buffers](MEASUREMENTS.md#shared-four-pair-transmitters) | Routed RC, latches | 700 | 2,000 | 1,428.57 | 61,298 | 23.31 |
| [Surfing TX2, 29 words](MEASUREMENTS.md#what-changes-on-routed-wires) | Coupled routed RC, latches | 680 | 1,950 | 1,470.59 | 55,052 | 26.71 |
| [Surfing TX2, revised guides](MEASUREMENTS.md#what-changes-on-routed-wires) | Coupled routed RC, latches | 660 | 1,940 | 1,515.15 | 55,052 | 27.52 |
| [Surfing `tail3`, clocked](MEASUREMENTS.md#clocked-capture-at-480-ps) | Extracted data cells, 40 flops | 480 | 2,120 | 2,083.33 | 54,891 | 37.95 |
| [Surfing TX4](MEASUREMENTS.md#faster-launches-and-later-reads) | Schematic, latches | 460 | 1,610 | 2,173.91 | 159,672 | 13.62 |
| [TX4 short burst](MEASUREMENTS.md#faster-launches-and-later-reads) | Schematic, latches | 400 | 1,600 | 2,500.00 | 159,672 | 15.66 |
| [Surfing `cut2`](MEASUREMENTS.md#how-much-area-survives-the-read-guard) | Extracted data cells, latches | 520 | 1,500 | 1,923.08 | 54,031 | 35.59 |
| [Surfing `tail3`, two bursts](MEASUREMENTS.md#how-much-area-survives-the-read-guard) | Extracted data cells, latches | 480 | 1,540 | 2,083.33 | 54,431 | 38.27 |

At 680 ps TX2 achieves **twice the burst rate of `pipe8` at 2.12× its cell
area** with the boundary allowance. Its rate per area is 30.0%
below `pipe2d`. The [1,379 ps `pipe6` transistor test](../../../wave-physical/surfing/matched_power/PIPE6.md)
failed internal setup and Q checks despite 240 correct output bits.
The mixed frontier excludes that setting. With clocked capture,
`tail3` has an estimated rate per area
**0.60% below** `pipe2d`. With the smaller boundary allowance on the
latch-only rows, the estimate is 0.24% above `pipe2d` at 480 ps.
Use **1,540 ps** for the 480 ps `tail3` read. A 1,500 ps read left
only 5 ps of setup in an [additional eight-word trial](../../../wave-eda/surfing/inset/tail480_witness.json).
Both bursts and the threshold-shift trial passed at 1,540 ps.

With the [same timing inverters across corners](../../../wave-physical/surfing/lean_pvt/README.md)
and separate read phases, `tail3` carried two words at 480 / 330 / 1,800 ps
at TT / FF / SS. The smaller `cut2` passed at 520 / 330 / 1,800 ps
but missed the ±20 ps read guard at TT 480 ps.

The 480 ps routed `cut2` test lost pulses. The peak `tail3` rates
remain unverified after routing.

## What the timing pulses correct

In the [TT tile load test](MEASUREMENTS.md#does-a-timing-perturbation-shrink-in-the-full-tile),
a 33 ps input skew shrank to **2.52–2.92 ps** on the paired output
paths. Grounding internal assist pins left 52.62–52.86 ps. The
[eight-stage adder with extracted wires](MEASUREMENTS.md#put-two-words-in-flight-after-extraction)
also carried two words at once and passed all 16 sums at each corner.

On the [routed TX2 tile](../../../wave-physical/surfing/routed_pvt/README.md)
at 680 ps, shifting the two arithmetic rows by +25 and −25 mV left
47.5 ps before and 52.5 ps after the latch read across six inputs.
This tests one spatial pattern. The timing chain kept its nominal
device thresholds.

A [row threshold split](MEASUREMENTS.md#chain-choice-and-matched-delay-shifts)
of ±25 mV passed on the 900 ps grouped tile and the registered cut.
In the [compact tiles](../../../wave-physical/surfing/lean_ocv/README.md),
the split passed on `cut2` at 520 ps and `tail3` at 480 ps.
Two 480 ps `cut2` variants lost data pulses.
The split test uses ideal inputs and does not cover the clocked boundary.
The [replica timing sensor](presets/README.md) also selected the
1.80 V `cut2` preset at 1.75 and 1.85 V. The read guard failed at
both voltages.

In [matched delay replays](MEASUREMENTS.md#compare-the-guarded-tile-clocks),
the guarded cut and `tile_r3` passed ten signed ±5% patterns per corner
over 10,000 inputs. The TX4 model with a ±20 ps read guard passed
7 / 9 / 6 at TT / FF / SS at 800 / 550 / 2,450 ps. The faster transistor
bursts have no equivalent variation bound.

## Reproduce the comparison

From `wave-lab`, run `make surfing-check` to audit the [saved evidence](comparison.json)
offline. The [measurement guide](MEASUREMENTS.md#reproduce-the-comparison)
covers the individual trace checks, fresh simulations and CAE runs.
Open the [pulse viewer](../../traceview/surfing/README.md) to inspect
timing and data together.
