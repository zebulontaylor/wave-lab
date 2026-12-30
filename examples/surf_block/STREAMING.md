# Compile registered arithmetic and an FEC syndrome

Start in `wave-lab` with the [block driver prerequisites](README.md#start-with-a-placement)
and [`SKY130HD`](../../../wave-physical/route/README.md) set for the boundary
cells. The placement examples use Yosys and the local placement code.
They stop before routing and transistor simulation.

## Compare a dot product and a tile

Both examples use Weak arithmetic cells and clocked I/O. The
[dot product](../../../wave-array/rtl/dot4.sv) sums four products of
unsigned four-bit numbers. The [tile](../../../wave-array/rtl/tiled.sv)
shares its launch registers across four dot products. The first run
uses an independent set of arithmetic answers. The second generates
training words and limits placement to the highest ranked graph.

```sh
work=$(mktemp -d)
(cd ../wave-eda && python3 -B -m surfing.lower.examples --out "$work/answers")
python3 -B scripts/surf_block.py --explore --weak --registered --stop-after place \
  --top dot4_wave --rtl ../wave-array/rtl/dot4.sv \
  --train "$work/answers/dot4_wave.hex" --out "$work/dot"
python3 -B scripts/surf_block.py --explore --weak --registered --stop-after place \
  --budget 1 --top tiled_wave --rtl ../wave-array/rtl/dot4.sv ../wave-array/rtl/tiled.sv \
  --out "$work/tile"
```

Check `ranking.json` for the estimate and `run.json` for the chosen
graph's placed inventory. Both placements selected `energy_lead`, with
11 logic levels and receivers tapping up to two levels early. A dual
transmitter drives two rail pairs. The tile uses two transmitters per
logical input bit.

| Region | Input / output bits | Dual transmitters | Physical cells | Cell area including HD (µm²) | HD area (µm²) | Nominal core energy (pJ/launch) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `dot4_wave` | 32 / 10 | 32 | 513 | 12,550.79 | 2,068.23 | 44.38 |
| `tiled_wave` | 64 / 40 | 128 | 1,850 | 46,684.77 | 4,754.56 | 177.51 |

The [energy model](../../../wave-eda/surfing/energy/README.md#weak-arithmetic)
uses TT probes, a 720 ps period and nominal wire loads. It excludes
the clocked boundary. Placement alone gives no timing or throughput
verdict. To compare measured periods and energy, use `--routed` and
`--stop-after train` in a fresh run with [ngspice and OpenROAD](README.md#search-from-rtl).
Use the same wiring mode and exercise the same words across candidates.

## Read energy and timing together

The driver first applies `--max-energy-fj` to the nominal core estimate.
For a separate measured limit, set `--max-measured-pj` before training.
For example, a 60 pJ burst with six useful launches and three drain clocks
costs 10 pJ per useful launch and 6.67 pJ per clock. The measured limit
applies to the former. Check `choice.json` for the planned core cost,
selected period and measured training burst. The comparison uses measured
energy to break timing ties only when the simulation windows match.

On a routed run, the driver checks that the coupled SPEF still matches
the selected circuit. The [registered checks](../../../wave-physical/surfing/compile_io/README.md)
cover the clock, latch and capture margins, internal dual-rail pulses
and registered output samples. Use `--from-training RUN --out NEW` to
challenge the frozen winner. For the external dot-product answers,
also supply `--holdout "$work/answers/dot4_wave_holdout.hex"`. A failed
challenge ends the run. Only a passing search writes a top-level
`summary.json`.

## Prove a linear syndrome update

Compile the [partial syndrome maps](../../../wave-array/surfing/fec/syndrome/README.md)
for four or eight 10-bit symbols. The largest maps 80 input bits to
30 partial syndromes in parallel. The codeword accumulator and stream
control stay outside the region.

```sh
work=$(mktemp -d)
python3 -B ../wave-array/surfing/fec/syndrome/generate.py --out "$work/syndrome"
for name in fec4 fec8 fec8x30; do
  python3 -B scripts/surf_block.py --explore --registered --stop-after graph \
    --top "${name}_wave" --rtl "$work/syndrome/$name.sv" --out "$work/$name"
done
```

The driver recognizes these as XOR networks from their gates. It compares
the [linear and grouped mappers](../../../wave-eda/surfing/lower/LINEAR.md)
under cell-count and energy scoring. Each uses the relay scheduler and
can duplicate transmitted pairs. The proof checks every input coefficient
and constant bit against the original register cone, including rail swaps
and copied launches. SAT checks the primitive cells. The driver then
rechecks the final coefficients on every distinct graph before ranking.

| Top | Selected network | Data cells including relays | Levels | Cell area including HD (µm²) |
| --- | --- | ---: | ---: | ---: |
| `fec4_wave` | Shared | 80 | 4 | 8,191.61 |
| `fec8_wave` | Shared | 176 | 5 | 16,209.30 |
| `fec8x30_wave` | Groups of 10 | 5,708 | 8 | 212,613.91 |

In `run.json`, `stages.graph` counts attempts, distinct networks
before launch replication, distinct proved graphs and eligible trials.
For `fec8x30_wave`, four attempts screen three distinct networks and
produce two proved graphs. The [shared alternative](../../../wave-eda/surfing/lower/linear_stats.json)
has 7,031 data cells and nine levels. See `ranking.json` for both costs
and `graphs/linear_grouped/logic/fec8x30_wave.json` for the selected graph.
These are inventories before placement. They give no line-rate guarantee.

The same command accepts unrelated XOR maps. The [byte mixer](mix24.sv)
has three byte inputs, shared rotations and inverted outputs. It has
one top module, so no `--top` is needed.

```sh
python3 -B scripts/surf_block.py --explore --registered --stop-after place \
  --rtl examples/surf_block/mix24.sv
```

Expect 28 data cells in two levels. A registered copy still requires
[`--allow-bypass`](README.md#search-from-rtl). A constant output or a
launch bit that cancels from every output stops the affine search.
If the selected cone contains an AND, mux or another nonlinear gate,
the driver uses its general search instead.
