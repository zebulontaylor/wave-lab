# SKY130 HD cell models

[`cells.stage(dest, corner="tt")`](cells.py) writes `models.spice`, `and.spice`
and `hd.spice` and returns the ordered SPICE pins for each short cell name.
It extends the [tile reference](../../../../wave-physical/surfing/reference/hd.py)
with the cells needed for the [routed dot product](wiring.md). Its 303
instances contain 3,605 transistors and one antenna diode. The latch and
two delay cells bring the inventory from 30 to 33 cell types. The reference
also supplies seven cells used in other experiments.

Use the [reference preamble](../../../../wave-physical/surfing/reference/check_cells.py)
for the selected process, supply and temperature. The MOS dimensions are in
micrometres, so the deck needs `.option scale=1u`. Connect `VGND` and `VNB`
to ground and `VPB` and `VPWR` to the supply. The `dlxtn_1` latch passes
data while `GATE_N` is low.

## Stage and check the models

From `wave-lab`, use Python 3.10+ with `wave-physical` beside it.
The first run copies available reference inputs and downloads missing
files into `build/dispersion-fork-cells/`. The [SHA-256 manifest](cell_model.sha256)
pins the cell files to the [HD revision](https://github.com/fossi-foundation/skywater-pdk-libs-sky130_fd_sc_hd/tree/9cb2d7cb8ed4619094263614039a61b6b2d22a88).
The reference helper verifies its own [primitive](../../../../wave-physical/surfing/models.sha256)
and [HVT](../../../../wave-physical/surfing/reference/models.sha256) inputs.

```sh
python3 -B reports/dispersion/fork_circuit/cells.py build/dispersion-fork-cells/tt tt
python3 -B -m unittest discover -s reports/dispersion/fork_circuit -p test_cells.py
```

The first command prints the pin lists. Substitute `ff` or `ss` for both
occurrences of `tt` to stage another corner. The offline tests check every
routed pin, including the three open clock-load outputs. With the models
cached they also check the generated subcircuits.

To repeat the layout measurements, use Python with `klayout.db` installed.
The command fetches missing GDS files and checks all 33 layouts.

```sh
python3 -B reports/dispersion/fork_circuit/cells.py --check-layout
```

[The geometry table](cell_geometry.json) records SPICE pin order and
`[width_nm, length_nm, count]` for each polarity. The layout check intersects
polysilicon with diffusion and uses the well boundary to distinguish PMOS
from NMOS. Staging compares every width and length pair for all 300 fingers.
The two delay cells include 250 nm and 500 nm channels.

## Device approximations

The [reference model](../../../../wave-physical/surfing/reference/README.md#model-the-cells-and-wires)
uses shared BSIM4 bins, high-threshold PMOS and 0.29 µm diffusion extensions
on each side of each gate. The primitive library lacks `special_nfet_01v8`.
The four pass devices in `dfxtp_1` and the two in `dlxtn_1` use the standard
360 nm by 150 nm NFET bin. This substitution can shift the storage timing.
The antenna diode contributes 0.68 fF to `VNB`. The schematic cells omit
internal wiring parasitics. The [routed network](wiring.md) supplies the
resistance and capacitance between cell pins.
