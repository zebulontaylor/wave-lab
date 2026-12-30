"""Stage only the routed two-tap sensor, clock control and external source bench."""

from hashlib import sha256
from pathlib import Path
import argparse
import json
import re
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
PHYSICAL = LAB.parent / "wave-physical"
CONTROL = LAB.parent / "wave-array/calibration/wave_clock.sv"
sys.path.insert(0, str(HERE.parent))
from clocking import screen

TAGS = ("tt", "ff", "ss")
SENSOR = PHYSICAL / "sensor/results.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def presets():
    gate = screen.read(screen.HERE / "gate.json")
    loaded = screen.read(screen.HERE / "flops.json")["ss_trim"]
    limits = screen.read(PHYSICAL / "surfing/sync/limits.json")
    return screen.candidates(gate, limits, loaded)


def bench(name, codes):
    if not re.fullmatch("[a-zA-Z0-9_][a-zA-Z0-9_.-]*", name):
        raise ValueError("use a new directory name under build/autoclock")
    # Reuse the closed-loop probe interface, reset and sensor pin monitors.
    source = (PHYSICAL / "closedloop/source.sv.in").read_text()
    control = source[:source.index("    // The external source")]
    monitors = source[source.index("    always @(posedge fault)"):source.index("    bit restarting;")]
    table = "\n".join(f"                2'd{code}: begin period_ps = {t}; high_ps = {h}; end"
                      for code, (t, h) in sorted(codes.items()))
    sdf = []
    for tag in TAGS:
        sdf.extend([f"`ifdef CORNER_{tag.upper()}",
                    f'        cal_log = $fopen("{tag}_clock.log", "w");',
                    f'        $sdf_annotate("../autoclock/{name}/{tag}.sdf", sensor, , , "MAXIMUM");',
                    "`endif"])
    return ((HERE / "source.sv.in").read_text()
            .replace("@CONTROLLER@", control.rstrip()).replace("@REFERENCE_PS@", "10000")
            .replace("@MONITORS@", monitors.rstrip()).replace("@ANNOTATION@", "\n".join(sdf))
            .replace("@PRESETS@", table))


def expected(name):
    codes = presets()
    sensor = screen.read(SENSOR)
    source = bench(name, codes)
    rtl = digest(CONTROL)
    if rtl != screen.read(PHYSICAL / "clock/results.json")["wave_clock_bridge"]["rtl_sha256"]:
        raise ValueError("controller differs from the characterized bridge")
    hashes = {f"{tag}.sdf": sensor["annotation"][tag]["sdf_sha256"] for tag in TAGS}
    hashes.update({"cells.v": sensor["sha256"]["cells.v"], "sensor.v": sensor["sha256"]["routed.v"],
                   "controller.sv": rtl, "autoclock_tb.sv": sha256(source.encode()).hexdigest()})
    return source, dict(name=name, sha256=hashes, reference_ps=sensor["reference_ps"],
                        hold_cycles=sensor["hold_cycles"], sensor_sha256=digest(SENSOR),
                        entries=[dict(lo=taps, hi=taps, clk_code=i, period_ps=codes[i][0], high_ps=codes[i][1])
                                 for i, taps in enumerate((3, 1, 0), 1)])


def stage(name, gate):
    source, manifest = expected(name)
    dest = LAB / "build/autoclock" / name
    files = {f"{tag}.sdf": gate / f"{tag}.sdf" for tag in TAGS}
    files.update({"cells.v": gate / "cells.v", "sensor.v": gate / "routed.v", "controller.sv": CONTROL})
    for filename, path in files.items():
        if digest(path) != manifest["sha256"][filename]:
            raise ValueError(f"stale calibration file {path}")
    dest.mkdir(parents=True)
    for filename, path in files.items():
        (dest / filename).write_bytes(path.read_bytes())
    (dest / "autoclock_tb.sv").write_text(source)
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("gate", type=Path, help="directory containing the sensor SDFs")
    args = parser.parse_args()
    stage(args.name, args.gate)
