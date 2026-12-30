"""Predict FF and SS timing steps from the grounded chain before pulsing FAST."""

import csv
from pathlib import Path
from statistics import median
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "chain"))
import chain


def calibrate():
    with (chain.HERE / "events.csv").open() as f:
        control = {(r["corner"], int(r["depth"])): float(r["latency_ps"])
                   for r in csv.DictReader(f) if r["run"].endswith("_ground")
                   and r["role"] == "trial" and float(r["offset_ps"]) == 0}
    # Use the interior links to avoid both the ideal input slew and terminal load.
    typical = {c: median(control[c, j]-control[c, j-1] for j in range(4, 24))
               for c in ("tt", "ff", "ss")}
    return {c: round(57 * delay / typical["tt"], 1) for c, delay in typical.items()}


def cases():
    for corner, pitch in calibrate().items():
        if corner == "tt":
            continue
        for suffix, delta, step in (("", 0, 2), ("_1ps", 0, 1),
                                    ("_early", -1, 2), ("_late", 1, 2)):
            yield chain.Case(corner + "_tracked" + suffix, 1, pitch+delta, corner, step)


if __name__ == "__main__":
    build_root = chain.LAB / "build"
    build_root.mkdir(exist_ok=True)
    build = Path(tempfile.mkdtemp(prefix="dispersion-tracking-", dir=build_root))
    print(build, calibrate(), flush=True)
    chain.stage(build)
    chain.sweep.BUILD = build
    chain.record(build, cases(), chain.simulate)
