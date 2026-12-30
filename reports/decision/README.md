# Does removing the midpoint registers pay?

For a new two-stage tile, start with the faster [`pipe2d` baseline](../pareto/README.md).

This matched energy, stream and variation comparison covers the earlier
`compact_cut15` and `tile_r3` pair. With a
falling-edge source the wave tile delivers 5–9% more results per second,
but uses 7% more cell area and shows no energy saving at equal rates.
The registered cut also accepts a rising-edge source that breaks the wave
tile.

## Same logic, two-cycle capture

Both tiles take 64 bits per cycle and return four 10-bit dot products.
Removing 60 of the 164 flops in `compact_cut15` requires 208 delay cells
and three extra launch clock buffers in `tile_r3`. Routed cell area
before fillers rises from **10,453 to 11,184 µm²**. Both [snapped cores](rows.json)
occupy 564 sites × 95 rows, or 67,039 µm². Thus a speed gain translates
directly to a gain per allocated core, but can lose per unit cell area.

| SKY130 point | Cut / wave (ps) | Peak (Mtiles/s) | With stalls (Mtiles/s) | Rate gain | Gain per cell area |
| --- | ---: | ---: | ---: | ---: | ---: |
| TT 25 °C 1.80 V | 3200 / 3000 | 312.50 / 333.33 | 243.36 / 259.58 | 6.67% | −0.31% |
| FF −40 °C 1.95 V | 2000 / 1900 | 500.00 / 526.32 | 389.38 / 409.87 | 5.26% | −1.62% |
| SS −40 °C 1.40 V | 13500 / 12400 | 74.07 / 80.65 | 57.69 / 62.80 | 8.87% | +1.76% |

These [individual clocks](../calibration/robust/validation/README.md)
assume the operating point is known. Both use a 100 ps grid, ±5%
early/late data delay, 20 ps uncertainty, 20 ps extra skew and 5 ps +
1000 ppm clock error. Only SS leaves room for extra wave hardware
(196 µm²) before losing on throughput per area. The 11,059 µm²
`tile_r3c` has eight fewer delay cells and a different route. Its
smaller launch offset leaves **no guarded SS period**.

[Nominal SDF streams](../../../wave-physical/gate/elastic/README.md) with
an RTL FIFO delivered 20,591 tagged results over 26,441 cycles including
stalls and drains. First transfer was at edge n+4. Releasing the next
operands on output bit zero's rising clock gave +425 / −663 ps TT hold
slack. The wave tile mispaired all 20,591 transfers. Both passed with
falling-edge release, which needs 64 extra data registers unless native.
The [separately routed FIFO](../../../wave-physical/boundary/README.md)
leaves 51 ps worst loaded hold slack. Its 8712 µm² excludes 128 tag bits,
source registers and inter-block wiring.

[Estimated energy](../../../wave-physical/power/TILE.md) is 27.484 /
27.508 pJ per tile at TT 3200 ps and 31.827 / 31.851 at FF 2000 ps.
At TT the clock group saves 1 pJ, but delays cost 4.03 pJ against
3.29 pJ for the removed flops. SS has no common guarded rate. At the
listed rates the wave tile uses 5.90% more (16.023 vs 15.131 pJ).
These estimates exclude source, output loads, calibration and FIFO.

## How the sensor limits clock choice

The cut accepts 13,500 ps across 14 characterized points. The wave tile
has no common two-cycle period. Give both the same 11 `mixed4r` readings,
grouping indistinguishable points. [Static timing](../../../wave-eda/variation/pvt/README.md)
also shifts the launch bank by ±5% of its offset. The fastest grouped cut
uses 3300 / 2000 / 13500 ps at the three points above.

| Wave table vs fastest grouped cut | TT / FF / SS (ps) | Faster / tied / slower groups | Higher rate per cell area |
| --- | ---: | ---: | ---: |
| [Fastest](../../../wave-eda/calibration/pvt/mixed4r/tile_r3_fastest.json) | 3200 / 2000 / 12500 | 9 / 2 / 0 | 5 of 11 |
| [More margin](../../../wave-eda/calibration/pvt/mixed4r/tile_r3.json) | 3200 / 2000 / 12700 | 6 / 2 / 3 | 1 of 11 |

Counts weigh groups equally and exclude support. The nine-code `tap4b`
passed [14 nominal gate tests](../../../wave-physical/pvt/closedloop/README.md)
but covers only 12 under ±5% data variation. The eleven-code tables
cover 14 **given the intended readings**. The [monitors](../../../wave-physical/pvt/control/README.md)
tolerate ±0.2148% / ±0.6265% delay change respectively. At ±5% their
capture checks miss at 10 / 13 points. [Between samples](../calibration/pvt/README.md)
even a valid reading can request an unsafe period.

The monitor, controller and bridge cost 410 + 2185 + 164 = 2759 µm² for
`tap4b` or 703 + 2166 + 164 = 3033 µm² for `mixed4r`. Charging both
designs 3033 plus the same FIFO gives 22,198 / 22,929 µm² and raises
the two density win counts to 8 and 5 **if all periods hold**. These
sums exclude external clock generation, gating and distribution.

If the cut already has a suitable clock, charge the wave tile an extra
`164 + 2869/N` µm². Sharing assumes N lockstep tiles need the same code
and meet skew. With equal FIFOs, SS at 12,700 ps beats the cut on rate
per area only for **N ≥ 10** (−11.15% at one, −1.95% at four, +0.66%
at sixteen). TT and FF never break even. Without FIFOs even SS loses.
The test is `wave area × wave period < cut area × cut period`.

[Surfing](../surfing/README.md) demonstrated six correct schematic tile
launches at 1 ns. A 1.2 ns test with routed wire parasitics returned
0, 5 and 8 wrong bits. At an estimated 192,043 µm² the schematic tile
loses on throughput per area.

From `wave-lab`, run `make decision-check` to recompute the three limits
and verify [the comparison](comparison.json) against sibling archives.
`python3 -B reports/decision/check.py --json` prints all cases. Only
[refreshing row counts](rows.py) needs the original routed DEFs.
