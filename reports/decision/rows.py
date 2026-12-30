"""Read placed standard-cell rows from saved DEFs. Only a refresh needs a build."""

from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[2] / "wave-physical/build"
ROUTES = {
    "compact_cut15": "trials/compact_cut15/route/tiledcompact_pipe",
    "tile_r3": "trials/tile_r3/route/tiledcompact_wave",
    "tile_r3c": "trials/tile_r3c/route/tiledcompact_wave",
    "tap4b": "pvt/monitor/tap4b/route/pvt_sensor_wave",
    "tap4b_control": "pvt/control/tap4c/route/pvt_control_wave",
    "mixed4r": "pvt/monitor/mixed4r/route/pvt_sensor_wave",
    "mixed4r_control": "pvt/control/mixed4r/route/pvt_control_wave",
    "bridge": "clock/initial/route/wave_clock_bridge",
    "fifo": "boundary/k2/route/boundary_wave",
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def capture(folder):
    text = (folder / "routed.def").read_text()
    units, = re.findall(r"^UNITS DISTANCE MICRONS (\d+) ;$", text, re.M)
    rows = [s for s in text.splitlines() if s.startswith("ROW ")]
    words = [line.split() for line in rows]
    x, y = int(words[0][3]), int(words[0][4])
    height = int(words[1][4]) - y
    count, step = int(words[0][7]), int(words[0][11])
    for i, line in enumerate(rows):
        orient = "FS" if i % 2 else "N"
        expected = f"ROW ROW_{i} unithd {x} {y+i*height} {orient} DO {count} BY 1 STEP {step} 0 ;"
        if line != expected:
            raise ValueError(f"irregular sites in {folder}: {line}")
    return dict(units=int(units), origin=[x, y], rows=len(rows), columns=count,
                site=[step, height], sha256={f: digest(folder / f) for f in
                                          ("routed.def", "routed.v", "routed.spef")})


if __name__ == "__main__":
    print(json.dumps({key: capture(BUILD / f) for key, f in ROUTES.items()}, indent=2))
