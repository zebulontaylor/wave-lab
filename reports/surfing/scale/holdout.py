#!/usr/bin/env python3
"""Freeze the default routed policy, then try it once on each reserved region."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

if __package__:
    from .cases import freeze
    from .run import LAB, digest, load, measure, write
else:
    from cases import freeze
    from run import LAB, digest, load, measure, write

INPUTS = "b5be6a63c57c0bab4788ddad717916a8e4aa2ef9d2cde1ff8d3c95284a7999ec"
COMMAND = ["scripts/surf_block.py", "--auto", "--routed"]


def verify_inputs(cases):
    hashes = freeze(cases, vectors=False)
    commitment = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()
    if sha256(commitment).hexdigest() != INPUTS:
        raise ValueError("reserved RTL or manifests changed")
    return hashes


def check_words(case, rows):
    if len(rows) < 2 or any(case.expected(word) != y for word, y in rows):
        raise ValueError(f"{case.name} independent answer mismatch")


def result(case, trial, policy):
    run = load(trial / "run.json")
    if run["policy_sha256"] != policy or digest(trial / "policy.json") != policy:
        raise ValueError("policy changed between trials")
    result = dict(status=run["status"], design=run.get("design"), failed_stage=run.get("failed_stage"),
                  elapsed_s={name: rec["elapsed_s"] for name, rec in run["stages"].items()})
    graph = run["stages"].get("graph", {})
    if graph.get("status") == "pass":
        if (graph["manifest_sha256"] != digest(trial.parent / "region.json") or
                list(graph["rtl_sha256"].values()) != [digest(trial.parent / "region.sv")]):
            raise ValueError("workflow used different input files")
        result.update(selected=graph["selected"], proof=graph["proof"])
    vectors = {}
    for bank in ("training", "holdout"):
        path = trial / f"{bank}.hex"
        if path.exists():
            rows = [[int(x, 16) for x in line.split()] for line in path.read_text().splitlines()]
            check_words(case, rows)
            vectors[bank] = rows
    result["vectors"] = vectors
    if "holdout" in vectors and not set(x for x, _ in vectors["training"]).isdisjoint(
            x for x, _ in vectors["holdout"]):
        raise ValueError("a holdout input also appears in training")
    if (trial / "selection.json").is_file():
        search = load(trial / "selection.json")
        result["attempts"] = [{k: row[k] for k in ("period_ps", "high_ps", "offset_ps", "status")}
                              for row in search["attempts"]]
    route_stage = run["stages"].get("route", {})
    if route_stage.get("status") == "pass":
        layout = trial / "layout"
        route = load(layout / "audit.json")
        if (not route["routed"] or route["router_violations"] or not route["annotation"]["coupled"]
                or digest(layout / "routed.spef") != run["spef_sha256"]):
            raise ValueError("incomplete route or coupled extraction")
        nets = load(layout / "rc.json")
        result["route"] = dict(nets=route["routed_nets"], sinks=route["sink_pins"],
                               attempts=route_stage.get("attempts", 1),
                               violations=route["router_violations"],
                               peak_ff=max(r["cap_ff"] for r in nets.values()),
                               max_res_ohm=max(r["max_res_ohm"] for r in nets.values()))
    if run["status"] != "pass":
        error = run["stages"][run["failed_stage"]]["error"]
        result["error"] = error.replace(str(trial.parent), ".")
        return result
    if (run["completed"] != "holdout" or "route" not in result
            or any(s["status"] != "pass" for s in run["stages"].values())):
        raise ValueError("incomplete workflow")

    # Replay the electrical audit and frozen-code checks on the exact generated rows.
    sys.path.insert(0, str(LAB))
    from reports.surfing.training import predict

    summary = load(trial / "summary.json")
    plan = load(trial / "plan.json")
    audit = load(trial / "audit.json")
    for bank, evidence in (("training", plan["training"]), ("holdout", audit["challenge"])):
        if vectors[bank] != [list(pair) for pair in zip(evidence["words"], evidence["expected"], strict=True)]:
            raise ValueError(f"{bank} evidence differs from the independent reference")
    outcome = predict.audit(plan, audit["challenge"], audit["reports"])
    if (outcome != audit["outcome"] or outcome["release_code"] is None
            or summary["release_code"] != outcome["release_code"]
            or plan["prediction"]["delay_ps"] != summary["read_ps"]
            or run["spef_sha256"] != summary["spef_sha256"]
            or summary["policy_sha256"] != policy):
        raise ValueError("frozen read failed qualification")
    result["summary"] = summary
    result["sha256"] = {p: digest(trial / p) for p in ("plan.json", "selection.json", "audit.json")}
    return result


def run(out):
    out.mkdir(parents=True)
    policy_dir = out / "policy"
    frozen = measure(out / "policy.log", LAB, [*COMMAND, "--stop-after", "policy", "--out", policy_dir])
    if frozen["exit"]:
        raise ValueError(f"could not freeze the routed workflow, see {out/'policy.log'}")
    policy = digest(policy_dir / "policy.json")
    print(f"Frozen policy {policy}", flush=True)
    if __package__:
        from .challenge import unseen
    else:
        from challenge import unseen

    cases = list(unseen())
    report = dict(policy_sha256=policy, inputs=verify_inputs(cases), results={})
    write(out / "results.json", report)
    for case in cases:
        directory = out / case.name
        directory.mkdir()
        for source, body in case.files(vectors=False).items():
            (directory / source).write_text(body)
        trial = directory / "trial"
        print(f"Starting {trial}", flush=True)
        options = ["--expect-policy", policy, "--manifest", directory / "region.json",
                   "--rtl", directory / "region.sv", "--out", trial]
        row = dict(process=measure(directory / "workflow.log", LAB, [*COMMAND, *options]))
        try:
            row.update(result(case, trial, policy))
            if (not row["process"]["exit"]) != (row["status"] == "pass"):
                raise ValueError("workflow exit status disagrees with the recorded outcome")
        except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            row.update(status="error", error=str(exc))
        print(case.name, row["status"], row.get("error", ""), flush=True)
        report["results"][case.name] = row
        write(out / "results.json", report)
    return int(any(row["status"] != "pass" for row in report["results"].values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new build directory")
    args = parser.parse_args()
    sys.exit(run(args.out.absolute()))
