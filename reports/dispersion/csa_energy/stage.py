"""Prepare one power bench per operating point and run them through CAE."""

import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "matched"), str(HERE.parents[3] / "wave-physical")]
from run import LAB, MIXED, PERIOD, PHYSICAL, PLAIN, validate
from analyze import require
from gate import check, launch, trial
from power.activity import instrument
from screen import digest, dump

POINTS = [(trial, PERIOD) for trial in PLAIN + MIXED] + [(trial, 4050) for trial in MIXED]


def references():
    """Use the exact gate exports with previously checked TT output traces."""
    refs = {}
    for study, period in (("matched", PERIOD), ("clock_sweep", 4050)):
        source = check.read(HERE.parent / study / "sources.json")
        for row in source["cases"]:
            key = row["design"], row["period_ps"]
            if row["corner"] == "tt" and key in POINTS and key[1] == period:
                require(key not in refs and row["status"] == 0 and row["report"]["passed"],
                        f"{key}: expected a unique passing reference")
                refs[key] = row
    require(set(refs) == set(POINTS), "incomplete matched or clock sweep records")
    return refs


def export(root, ref):
    design, period = ref["design"], ref["period_ps"]
    original = PHYSICAL / "build/gate" / ref["gate"]
    info = check.read(original / "manifest.json")
    require(info["source_sha256"] == ref["source_sha256"] and info["sha256"] == ref["gate_sha256"]
            and info["annotation"]["tt"] == ref["report"]["annotation"]
            and info["check_launch_clocks"] and info["words"] == 10000
            and info["seed"] == "0xd1b54a32d192ed03", f"{design}: unexpected gate export")
    route = PHYSICAL / info["route"]
    for name in ("routed.v", "routed.spef"):
        require(digest(route / name) == info["source_sha256"][name], f"{route / name} changed")
    hashes = dict(info["sha256"])
    hashes.update({"tt.sdf": info["annotation"]["tt"]["sdf_sha256"],
                   "tt/raw.sdf": info["annotation"]["tt"]["raw_sdf_sha256"]})
    for name, expected in hashes.items():
        require(digest(original / name) == expected, f"{original / name} changed")
    cells = trial.inventory((original / "routed.v").read_text())
    source = trial.bench(original.name, info)
    if info.get("probes"):
        source = trial.probe(source, cells, info["probes"])
    require(source == (original / "gate_tb.sv").read_text(), f"{design}: bench template changed")

    clocks = check.clock_insertions((original / "tt.sdf").read_text(),
                                    info["launches"] + info["captures"])
    checks = launch.requirements((original / "tt/raw.sdf").read_text(), info["launches"])
    margins = launch.margins(checks, clocks, info["captures"][0], period, 20, 0, 0)
    require(margins["passed"], f"{design}: launch margins failed")
    if info.get("storage"):
        info["annotation"]["tt"]["launch"] = margins
    info["annotation"] = {"tt": info["annotation"]["tt"]}

    gate = PHYSICAL / "build/gate" / f"{design}_energy_{period}_{root.name.rsplit('-', 1)[1]}"
    (gate / "tt").mkdir(parents=True)
    for name in hashes.keys() - {"gate_tb.sv"}:
        shutil.copyfile(original / name, gate / name)
    source = trial.bench(gate.name, info)
    if info["middles"]:
        info["probes"] = [f"{inst}/{pin}" for inst in info["middles"] for pin in cells[inst][1]]
        source = trial.probe(source, cells, info["probes"])
    (gate / "gate_tb.sv").write_text(instrument(source, cells, info))
    info["sha256"]["gate_tb.sv"] = digest(gate / "gate_tb.sv")
    dump(gate / "manifest.json", info)
    dump(gate / "cases.json", [["tt", period, 2]])
    return str(gate)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, help="run the prepared gates in this directory on CAE")
    args = parser.parse_args()
    if args.run is None:
        (LAB / "build").mkdir(exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="csa-energy-", dir=LAB / "build"))
        print(root, flush=True)
        refs = references()
        gates = {f"{design}_{period}": export(root, refs[design, period]) for design, period in POINTS}
        dump(root / "gates.json", gates)
        return 0
    root = args.run.resolve()
    gates = check.read(root / "gates.json")
    results = {}
    for name, gate in gates.items():
        results[name] = validate(root, Path(gate))
        dump(root / "cases.tmp", results)
        (root / "cases.tmp").replace(root / "cases.json")
    return next((row["status"] for row in results.values() if row["status"]), 0)


if __name__ == "__main__":
    sys.exit(main())
