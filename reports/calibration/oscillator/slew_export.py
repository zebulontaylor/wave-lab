"""Regenerate this tile's SDFs with the longest measured rise and fall at its clock port."""

import argparse
from decimal import Decimal
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
PHYSICAL = HERE.parents[3] / "wave-physical"
sys.path.insert(0, str(PHYSICAL))
from pvt.replica.slew import Tile, sta
from variation.pvt.extract import extract


def export(dest):
    tile = Tile()
    dest.mkdir(parents=True)
    hashes = tile.info["source_sha256"].copy()
    result = dict(sha256=hashes, annotation={}, corners={})
    timing = dict(uncertainty_ps=sta.UNCERTAINTY, corners=[])
    shutil.copyfile(tile.route / "routed.v", dest / "routed.v")
    shutil.copyfile(PHYSICAL / "build/gate/tile_cm3100/cells.v", dest / "cells.v")
    for corner in sta.CORNERS:
        tag = corner[:2]
        lib = sta.routed.SKY130HD.resolve() / f"{sta.PREFIX}{corner}.lib"
        if sta.digest(lib) != hashes[lib.name]:
            raise ValueError(f"{lib} differs from the archived library")
        # Require a bit-identical 100 ps control before changing either transition.
        anchor = tile.measure(dest / "control" / corner, lib, 100, 100)
        sta.check_anchor("tile_cm3100", corner, anchor)
        source = PHYSICAL / "clock/oscillator" / f"{tag}.json"
        slews = sta.read(source)["max_20_80_slew_fs"]["gated"]
        work = dest / tag / corner
        row = tile.measure(work, lib, *(Decimal(t) / 1000 for t in slews))
        profile = extract(work, row, tile.info)
        # The PVT study drives relative to a receiver clock. Here data changes
        # at the root fall, and the pin checker tests the actual input aperture.
        for key in ("launch_setup", "launch_hold"):
            del profile["checks"][key], profile["rows"][key]
        result["corners"][tag] = dict(profile, source_sha256=sta.digest(source), slew_fs=slews)
        result["annotation"][tag] = sta.read(work / "annotation.json")
        timing["corners"].extend(sta.read(work / "timing.json")["corners"])
        shutil.copyfile(work / "gate.sdf", dest / f"{tag}.sdf")
        shutil.copyfile(work / "raw.sdf", dest / tag / "raw.sdf")
        hashes[f"{tag}.sdf"] = row["sdf_sha256"]
        print(f"{tag}: {slews} fs, {row['min_period_ps']}..{row['max_period_ps']} ps", flush=True)
    sta.dump(dest / "timing.json", timing)
    hashes["timing.json"] = sta.digest(dest / "timing.json")
    sta.dump(dest / "slew_bounds.json", result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export(args.output.resolve())
