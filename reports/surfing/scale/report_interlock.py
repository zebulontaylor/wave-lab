#!/usr/bin/env python3
"""Check a routed interlock trial and export its small electrical reports."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys

if __package__:
    from .assess import COMMITMENT, rtl_cases, verify
    from .interlock import fixture
    from .run import digest, load, write
else:
    from assess import COMMITMENT, rtl_cases, verify
    from interlock import fixture
    from run import digest, load, write


def check_burst(case, path, vectors, spef):
    """Bind coverage and every measured word to the committed reference."""
    result = load(path)
    words = result["source"]["words"]
    rows = list(zip(words, result["expected"], strict=True))
    if (rows != [tuple(int(x, 16) for x in line.split()) for line in vectors.splitlines()]
            or any(case.expected(w) != y for w, y in rows)
            or result["coverage"]["launches"] != len(words)
            or not result["annotation"]["coupled"]
            or result["annotation"]["spef_sha256"] != spef):
        raise ValueError(f"wrong stimulus, coverage or extracted network in {path}")
    leads = [r["before_first_old_output_ps"] for r in result["overlap"]]
    if len(leads) != len(words)-1:
        raise ValueError("incomplete overlap measurements")
    return leads


def report(root, out):
    trial = root / "trial"
    lock, run = load(root / "lock.json"), load(trial / "run.json")
    case = fixture()
    files = rtl_cases.inputs(case)
    frozen = load(COMMITMENT)[case.name]
    process = load(root / "process.json")
    if (digest(COMMITMENT) != lock["inputs_sha256"] or rtl_cases.hashes()[case.name] != frozen
            or any(digest(root / "source" / name) != key for name, key in frozen.items())
            or (process["exit"] == 0) != (run["status"] == "pass")
            or lock["policy_sha256"] != run["policy_sha256"]
            or lock["policy_sha256"] != digest(trial / "policy.json")):
        raise ValueError("inconsistent inputs, policy or exit status")
    verify(trial / "compiler", lock["snapshot_sha256"])
    result = dict(lock, status=run["status"], process=process, training={})
    for entry in run["stages"].get("train", {}).get("candidates", []):
        label = entry["label"]
        row = {k: entry[k] for k in ("status", "stage", "reason", "solver_seconds") if k in entry}
        result["training"][label] = row
        if entry["status"] == "excluded":
            continue
        dest = trial / "trials" / label
        record = load(dest / "run.json")
        if (entry["graph_sha256"] != lock["candidates"][label]
                or digest(dest / "run.json") != entry["run_sha256"]
                or digest(dest / "training.hex") != frozen["train.hex"]
                or (dest / "holdout.hex").exists()):
            raise ValueError(f"candidate changed or saw holdout during training in {dest}")
        if record["stages"].get("route", {}).get("status") == "pass":
            audit = load(dest / "layout/audit.json")
            network = digest(dest / "layout/routed.spef")
            if (not audit["routed"] or audit["router_violations"] or not audit["annotation"]["coupled"]
                    or network != record["spef_sha256"] or network != audit["annotation"]["spef_sha256"]):
                raise ValueError(f"incomplete route in {dest}")
            row.update(spef_sha256=network, violations=audit["router_violations"],
                       nets=audit["routed_nets"], sinks=audit["sink_pins"])
        if (dest / "selection.json").exists():
            ledger = load(dest / "selection.json")
            row["attempts"] = [{k: x[k] for k in ("period_ps", "high_ps", "offset_ps", "status")}
                               for x in ledger["attempts"]]
    if run["status"] != "pass":
        stage = run["failed_stage"]
        result.update(failed_stage=stage, error=run["stages"][stage]["error"].replace(str(root), "."))
        write(out / "interlock.json", result)
        return 1

    winner = load(trial / "choice.json")["winner"]
    qualified = trial / "qualification"
    lab = trial / "compiler/wave-lab"
    subprocess.run([sys.executable, "-B", "reports/surfing/training/audit/check_run.py", qualified],
                   cwd=lab, check=True)
    finalists = run["stages"]["train"]["compared"]
    comparison = load(trial / "comparison.json")
    summary = load(trial / "summary.json")
    if (run["completed"] != "holdout" or winner != finalists[comparison["winner"]]
            or summary["winner"] != winner or summary["exploration_policy_sha256"] != lock["policy_sha256"]
            or summary["graph_sha256"] != lock["candidates"][winner]
            or summary["spef_sha256"] != result["training"][winner]["spef_sha256"]
            or digest(qualified / "holdout.hex") != frozen["holdout.hex"]):
        raise ValueError("inconsistent winner or held-out inputs")
    result.update(summary=summary, first_output_lead_ps={})
    sources = {f: qualified / f for f in ("selection.json", "plan.json", "audit.json")}
    sources["route.json"] = trial / "trials" / winner / "layout/audit.json"
    for bank, words in (("training", files["train.hex"]), ("holdout", files["holdout.hex"])):
        metrics = summary[bank]
        evidence = qualified / metrics["folder"] / "results.json"
        leads = check_burst(case, evidence, words, summary["spef_sha256"])
        if digest(evidence) != metrics["results_sha256"] or sum(x > 0 for x in leads) != metrics["full_overlap_pairs"]:
            raise ValueError(f"inconsistent {bank} summary")
        result["first_output_lead_ps"][bank] = leads
        sources[f"{bank}.json"] = evidence
    result["sha256"] = {name: digest(path) for name, path in sources.items()}
    for name, path in sources.items():
        shutil.copyfile(path, out / name)
    write(out / "interlock.json", result)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="interlock.py run directory")
    parser.add_argument("out", type=Path, help="fresh folder for compact evidence")
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    return report(args.root.resolve(), args.out.resolve())


if __name__ == "__main__":
    sys.exit(main())
