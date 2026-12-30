# Delay from the last driver to the result register

On the hybrid tile, a rising edge on bit 8 takes **182.607 ps longer**
to reach D at dot `10` than at dot `11`, measured from each dot's
final XOR. A falling edge takes 176.095 ps longer. The two positions
use different delay chains. The explicit wire arcs account for 0.969 ps
of the rise difference and 0.952 ps of the fall difference. Loads also
affect the annotated cell delays.

| Hybrid bit 8 | Cells from driver to D | Rise (ps) | Fall (ps) |
| --- | --- | ---: | ---: |
| 00 | 2 × `clkdlybuf4s25_1`, `buf_1` | 581.870 | 572.755 |
| 01 | `clkdlybuf4s25_1`, 4 × `buf_1` | 571.303 | 560.426 |
| 10 | 3 × `clkdlybuf4s15_1`, `buf_1` | 698.509 | 674.464 |
| 11 | 2 × `clkdlybuf4s25_1` | 515.902 | 498.369 |

[Delays for all 120 branches](delays.csv) start at the last logic output
or register Q before padding. Follow the [routed netlist](../four_levels/README.md)
back from each D through `wp_delay_*` cells. The [TT models](sdf.json.gz)
implement each of these cells as `X = A`. Sum the maximum entry of every
SDF `INTERCONNECT` and `IOPATH A X` on that branch separately for rising
and falling edges, as selected by the VCS bench. `rise_fs` and `fall_fs`
include the wire contribution in the last two columns. In `pipe4` the
entire delay is wiring. `index` selects a bit of `sums`, with bits 0–9
for dot `00`, 10–19 for `01`, 20–29 for `10` and 30–39 for `11`.

## Compare with VCS

The [12 runs](sources.json) repeat each of four standard operand streams
on all four physical dots. The direct and hybrid tiles use 1,500 ps
between launches and `pipe4` uses 1,780 ps. All runs returned 10,000
correct 40-bit Q values. The [direct timing rejection](../four_positions/violations.csv)
on source `10`, launch 9304, remains in the data. At `d01_180_/D`, the
last rising edge arrived 41.231 ps before capture, 7.769 ps short of
the 49 ps guard.

For every D transition, subtract the delay for its polarity and require
a unique probe record at the resulting femtosecond with the same new
value. All 2,752,840 D events matched, including initialization.
Between consecutive local captures, a changed bit contributes only its
last D transition to the final arrival analysis. This gives 708,732
matched final transitions per layout. A pulse that returns D to its
previous value contributes activity but no final arrival.

| Layout | Driver events | D events | Unmatched driver events | Unchanged bit intervals with activity |
| --- | ---: | ---: | ---: | ---: |
| Direct | 1,414,602 | 1,102,112 | 312,490 | 185,685 |
| Hybrid | 1,156,116 | 887,338 | 268,778 | 82,799 |
| Four stages | 763,390 | 763,390 | 0 | 26,528 |

A swap of branch delays can estimate the timing of the same surviving
edges. Changing a chain can also filter or pass a short pulse, change
the driver load, or move an edge across a capture. A timestamp shift
alone cannot predict those effects.

## Reproduce the comparison

From `wave-lab` with Python 3.10+ and NumPy, run the offline checks.

```sh
python3 -B reports/dispersion/four_padding/analyze.py
python3 -B -m unittest discover -s reports/dispersion/four_padding
```

[Probe matches](matches.csv) group the checks by layout, source stream and
output index. `timing_pass` gives the verdict for the whole run.
`changed_probe_sha256` covers launches 1–9,999 as signed little-endian
64-bit words. Each entry is the absolute probe time in fs, positive for
a rise and negative for a fall, or zero for an unchanged bit. The offline
test reconstructs these entries from the [receiver traces](../four_positions/traces.npz)
and the SDF delays, then compares their hashes.

To repeat the probe lookup from the original CAE logs under
`../wave-physical/build/vcs`, run the extractor with the
[matched-input run ledger](../four_positions/repeat.py), then rerun
the offline commands.

```sh
python3 -B reports/dispersion/four_padding/extract.py build/dispersion-position-lp0joo2q/results.json
```
