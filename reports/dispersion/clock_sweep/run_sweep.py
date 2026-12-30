"""Export each mixed-edge layout once and check the launch margins at every period."""

import argparse
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "matched"))
from run import LAB, MIXED, PHYSICAL, validate

PERIODS = {"tt": (3250, 3600, 3800, 4050),
           "ff": (2020, 2100, 2300, 2500),
           "ss": (14200, 14350, 14500, 14700)}


def predictions():
    return {name: sha256((HERE.parent / "latch_model" / name).read_bytes()).hexdigest()
            for name in ("cases.csv", "bits.csv", "controls.csv")}


def periods(trial, settings=PERIODS):
    with (HERE.parent / "low_bits/digital.csv").open() as f:
        screen = {r["corner"]: r for r in csv.DictReader(f)
                  if r["variant"] == trial and r["duty_pct"] == "50"}
    cases = []
    for tag, values in settings.items():
        entry = screen[tag]
        for value in values:
            if not (entry["feasible"] == "True" and
                    int(entry["min_period_ps"]) <= value <= int(entry["max_period_ps"])):
                raise ValueError((trial, tag, value))
            cases.append([tag, value, 2])
    return cases


def expand(gate, trial, settings=PERIODS):
    """Reuse identical max-delay annotations for the whole clock sweep."""
    sys.path.insert(0, str(PHYSICAL / "csa_explore/gates"))
    from prepare import check, check_screen, digest, launch

    info = check.read(gate / "manifest.json")
    matrix = periods(trial, settings)
    check_screen(info, matrix)
    if any(digest(gate / f) != h for f, h in info["sha256"].items()):
        raise ValueError(f"{trial} bench changed")
    margins = {}
    for tag, values in settings.items():
        raw, sdf = gate / tag / "raw.sdf", gate / f"{tag}.sdf"
        coverage = info["annotation"][tag]
        if (digest(sdf) != coverage["sdf_sha256"] or
                digest(raw) != coverage["raw_sdf_sha256"]):
            raise ValueError(f"{trial} {tag} SDF changed")
        clocks = check.clock_insertions(sdf.read_text(), info["launches"] + info["captures"])
        checks = launch.requirements(raw.read_text(), info["launches"])
        for period in values:
            status = launch.margins(checks, clocks, info["captures"][0], period, 20, 0, 0)
            if not status["passed"] or (period == PERIODS[tag][0] and status != coverage["launch"]):
                raise ValueError(f"{trial} {tag} at {period} ps failed launch checks")
            margins[f"{tag}_{period}"] = status
    return matrix, margins


def prepare(root, trial):
    name = trial + "_sweep_" + root.name.rsplit("-", 1)[1]
    gate = PHYSICAL / "build/gate" / name
    args = [sys.executable, "-B", "csa_explore/gates/prepare.py",
            trial.removeprefix("csax_"), name, "--trial", trial]
    for tag, values in PERIODS.items():
        args.extend(("--" + tag, str(values[0])))
    print("Exporting", name, flush=True)
    with (root / (name + ".export.log")).open("x") as log:
        subprocess.run(args, cwd=PHYSICAL, stdout=log, stderr=subprocess.STDOUT, check=True)
    cases, margins = expand(gate, trial)
    (gate / "cases.json").write_text(json.dumps(cases, indent=2) + "\n")
    (root / (name + ".launch.json")).write_text(json.dumps(margins, indent=2) + "\n")
    return str(gate)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, help="run all three prepared benches on CAE")
    args = parser.parse_args()
    if not args.run:
        if not os.environ.get("SKY130HD"):
            parser.error("set SKY130HD to the SKY130 HD Liberty directory")
        (LAB / "build").mkdir(exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="dispersion-clock-", dir=LAB/"build"))
        print(root, flush=True)
        benches = {k: prepare(root, k) for k in MIXED}
        (root / "gates.json").write_text(json.dumps(benches, indent=2) + "\n")
        return 0
    root = args.run.resolve()
    benches = json.loads((root / "gates.json").read_text())
    with (root / "predictions.json").open("x") as f:
        f.write(json.dumps(predictions(), indent=2) + "\n")
    results = {}
    for trial in MIXED:
        gate = Path(benches[trial])
        cases, margins = expand(gate, trial)
        if (json.loads((gate / "cases.json").read_text()) != cases or
                json.loads((root / (gate.name + ".launch.json")).read_text()) != margins):
            raise ValueError(f"{trial} export changed")
        results[trial] = validate(root, gate)
        tmp = root / "cases.tmp"
        tmp.write_text(json.dumps(results, indent=2) + "\n")
        tmp.replace(root / "cases.json")
    return next((v["status"] for v in results.values() if v["status"]), 0)


if __name__ == "__main__":
    sys.exit(main())
