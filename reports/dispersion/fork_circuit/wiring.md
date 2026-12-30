# Routed wiring for the carry-save dot

[`wiring.circuit()`](wiring.py) returns the 303 cell instances, a map from
physical terminals to SPICE nodes, and the extracted resistor and capacitor
lines for all 332 signal nets. The [bench](bench.py) supplies the transistor
models, power connections, input waveforms and external loads.

Each instance maps to its short cell type and Verilog pin connections.
For example, `instances["_493_"][1]["Y"]` is `_181_`. Use
`names["_493_:Y"]` for the driver node, `names["_181_:8"]` for its first
wire junction and `names["sum[8]"]` for the external output terminal.
The map gives separate nodes to all 1,018 connected cell pins, 43 top-level
ports and 410 internal wire junctions. It also gives each unused clock-tree
output (`clkload0:X`, `clkload1:Y`, `clkload2:Y`) its own open node. Their
inputs and the clock antenna diode `ANTENNA_1:DIODE` remain connected.

| Element | Nonzero count | Sum of element values |
| --- | ---: | ---: |
| Wire resistor | 1,139 | 22,879.494714 Ω |
| Capacitor to ground | 1,287 | 723.20875125 fF |
| Capacitor between nets | 1,068 | 154.614486256 fF |

The SPEF uses ohms and pF with `PIN_CAP NONE`. The deck uses ohms and
farads. Each net's `*D_NET` total includes the full coupling to adjacent
nets. The converter checks both copies of each coupling record and emits
one capacitor between the two nodes. It skips 184 zero-valued ground
capacitors and 264 zero-valued coupling pairs. The transistor models
supply the cell pin loads.

On `_181_`, the 28.454 Ω trunk runs from `_493_:Y` to `_181_:8`.
Branches of 15.0271 Ω and 17.9655 Ω reach `_494_:A` and `_496_:B`,
respectively. This net has 1.571742 fF to ground and 0.3031342 fF of
coupling, including coupling to the driving gate's own A1 and A2 inputs.
When the bench inserts a cell, its output drives the original trunk.
The short link to the added input is a bench estimate. The insertion
doesn't change the extracted layout.

## Verify the archive

[`circuit_inputs.json.gz`](circuit_inputs.json.gz) contains the original
text of both files from `wave-physical/build/trials/csa1/route/dot4csa_wave/`.
Each call checks the decoded files against the `layouts.csa` SHA-256
values in the [arithmetic results](../../arithmetic/results.json).

| File | SHA-256 |
| --- | --- |
| `routed.v` | `7e1462db60be7a5c1dfb7c7aa98be575d0efa458d5cb19d364ac6d8e12fa33e8` |
| `routed.spef` | `76dbe62c07223675c9b94eeeb120439749b2789ac007397671d9b227c26c3b0e` |

Run the offline checks from `wave-lab` with Python 3.10 or later.

```sh
python3 -B -m unittest discover -s reports/dispersion/fork_circuit -p test_wiring.py
```

The tests trace each emitted resistor network back to the Verilog
terminals, compare the pin lists with the [cell interfaces](cell_geometry.json),
check the component totals and exercise the rejection of corrupted records.
