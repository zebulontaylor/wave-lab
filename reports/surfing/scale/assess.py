#!/usr/bin/env python3
"""Compare manifest inference and two frozen policies through placement."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

if __package__:
    from . import rtl_cases, streams
    from .run import HERE, LAB, digest, load, measure, write
else:
    import rtl_cases
    import streams
    from run import HERE, LAB, digest, load, measure, write

MODES = {"auto": ["--auto"], "explore": ["--explore", "--budget", "2"]}
COMMITMENT = HERE / "rtl_cases.json"


def verify(compiler, expected):
    subprocess.run([sys.executable, "-B", LAB / "scripts/surf_snapshot.py", "check",
                    compiler, "--expect", expected], check=True)


def materialize(case, directory, *, held=False, suite=rtl_cases):
    directory.mkdir()
    for name, data in suite.inputs(case).items():
        if name != "holdout.hex" or held:
            (directory / name).write_text(data)


def compile_suite(compiler, out, suite=rtl_cases):
    source_hashes = Path(suite.__file__).with_suffix(".json")
    if suite.hashes() != load(source_hashes):
        raise ValueError("input commitment changed")
    snapshot = digest(compiler / "snapshot.json")
    verify(compiler, snapshot)
    out.mkdir(parents=True)
    driver = compiler / "wave-lab"
    flags = ["scripts/surf_block.py"]
    if suite is streams:
        flags.append("--allow-bypass")
    lock = dict(snapshot_sha256=snapshot, inputs_sha256=digest(source_hashes), policy_sha256={},
                common_flags=flags[1:])
    for mode, options in MODES.items():
        policy = out / f"policy_{mode}"
        result = measure(policy.with_suffix(".log"), driver,
                         [*flags, *options, "--stop-after", "policy", "--train", "external",
                          "--out", policy])
        if result["exit"]:
            raise RuntimeError(f"failed to lock {mode}, see {policy}.log")
        data = load(policy / "policy.json")
        if mode == "explore" and data["snapshot_sha256"] != snapshot:
            raise ValueError("exploration uses another snapshot")
        lock["versions"] = data["versions"]
        lock["policy_sha256"][mode] = digest(policy / "policy.json")
    write(out / "lock.json", lock)
    for case in suite.regions():
        source = out / case.name
        materialize(case, source, suite=suite)
        for mode, options in MODES.items():
            dest = source / mode
            process = measure(dest.with_suffix(".log"), driver,
                              [*flags, *options, "--expect-policy", lock["policy_sha256"][mode],
                               "--rtl", source / "region.sv", "--train", source / "train.hex",
                               "--stop-after", "place", "--out", dest])
            write(dest.with_suffix(".json"), process)
            print(case.name, mode, process, flush=True)
    verify(compiler, snapshot)


def check_trial(case, dest, trial, lock, frozen):
    run, chosen = load(dest / "run.json"), load(trial / "run.json")
    manifest = dict(top=case.top, clock="clk", launch=list(case.inputs), capture=list(case.outputs))
    graph = trial / "logic" / (case.top + ".json")
    key = sha256(json.dumps(load(graph), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    stage = chosen["stages"]["graph"]
    plan = load(trial / "layout/preflight.json")
    if not (run["completed"] == chosen["completed"] == "place"
            and run["status"] == chosen["status"] == "pass"
            and load(dest / "manifest.json") == load(trial / "manifest.json") == manifest
            and list(stage["rtl_sha256"].values()) == [frozen["region.sv"]]
            and digest(dest / "training.hex") == digest(trial / "training.hex") == frozen["train.hex"]
            and digest(dest / "policy.json") == run["policy_sha256"] == lock["policy_sha256"][dest.name]
            and key == run["graph_sha256"] == chosen["graph_sha256"]
            and digest(graph) == stage["file_sha256"]
            and digest(trial / "mapping.json") == stage["mapping_sha256"]
            and digest(trial / "layout/preflight.json") == chosen["stages"]["place"]["preflight_sha256"]
            and digest(trial / "layout/placement.tcl") == plan["sha256"]["placement.tcl"]
            and stage["proof"] and stage["proof"] != "failed"
            and plan["met2_edge_conflicts"] == 0
            and plan["cell_area_um2"] == run["design"]["cell_area_um2"]):
        raise ValueError(f"incorrect proof, manifest or placement in {dest}")
    return graph


def first_output_ps(graph, model):
    """Approximate the first output rise assuming simultaneous transmitter rises."""
    fan = Counter(i for node in graph["nodes"] for i in node["args"])
    arrivals = {i: 0. for i in graph["inputs"]}
    for node in graph["nodes"]:
        pin = node["id"]
        key = "rx" if pin in graph["outputs"] else str(fan[pin])
        typical = model[node["op"]]
        delay = typical.get(key, typical["all"])[0]
        arrivals[pin] = max(arrivals[i] for i in node["args"]) + delay
    return round(min(arrivals[i] for i in graph["outputs"]), 3)


def estimates(compiler, output, trial, graph, key):
    eda = compiler / "wave-eda"
    results = {}
    for name, flags in (("nominal", []), ("placed", ["--placed", trial / "layout"])):
        path = output / f"{name}.json"
        cost = measure(path, eda, ["-m", "surfing.energy", graph, *flags])
        if cost["exit"]:
            raise ValueError(f"energy model failed, see {path}")
        value = load(path)
        if value["graph_sha256"] != key:
            raise ValueError(f"wrong graph in {path}")
        results[f"{name}_fj"] = value["estimated_fj"]
    if "input_bits" in load(graph):
        return results, dict(prediction="unsupported TX2")
    path = output / "screen.json"
    process = measure(output / "screen.log", eda,
                      ["-m", "surfing.transfer.compiled", graph, trial / "training.hex",
                       "--route", trial / "layout", "--estimated", "--corner", "tt",
                       "--period", "720", "--out", path])
    if process["exit"]:
        return results, dict(prediction="failed to run",
                             error=(output / "screen.log").read_text().splitlines()[-1])
    forecast = load(path)
    return results, {k: forecast[k] for k in ("prediction", "warnings", "q_ps", "min_width_ps")}


def result(compiler, case, dest, lock, frozen):
    run = load(dest / "run.json")
    stages = run["stages"]
    row = dict(process=load(dest.with_suffix(".json")), status=run["status"])
    if dest.name == "explore":
        row["recipes"] = {
            v["label"]: {k: v[k] for k in ("status", "same_as", "stage", "reason") if k in v}
            for v in stages.get("graph", {}).get("candidates", [])
        }
        model = load(compiler / "wave-eda/surfing/transfer/compiled/fitted.json")["tt"]["typical"]
        row["trials"] = {}
        for entry in stages.get("place", {}).get("candidates", []):
            label = entry["label"]
            item = {k: entry[k] for k in ("status", "reason", "graph_sha256") if k in entry}
            if entry["status"] == "pass":
                placed = dest / "trials" / label
                g = load(placed / "logic" / (case.top + ".json"))
                cost = load(dest / "ranking.json")["candidates"][entry["graph_sha256"]]
                item.update(area_um2=entry["area_um2"], first_output_ps=first_output_ps(g, model),
                            active_capture_lead=cost["active_capture_lead"], depth=cost["depth"],
                            physical_cells=cost["physical_cells"], nominal_fj=cost["estimated_fj"],
                            placement_sha256=digest(placed / "layout/placement.tcl"))
            row["trials"][label] = item
    if run["status"] != "pass" or row["process"]["exit"]:
        phase = run["failed_stage"]
        trace = dest / f"{phase}.log"
        lines = trace.read_text(errors="replace").strip().splitlines() if trace.exists() else []
        error = lines[-1] if len(lines) > 1 else stages[phase]["error"]
        return dict(row, failed_stage=phase, error=error.replace(str(dest.parent), "."))
    trial = dest
    if dest.name == "explore":
        choice = load(dest / "choice.json")
        row["winner"] = choice["winner"]
        trial = dest / "trials" / choice["winner"]
        if (choice["snapshot_sha256"] != lock["snapshot_sha256"]
                or digest(trial / "run.json") != choice["run_sha256"]
                or choice["winner"] != stages["place"]["winner"]):
            raise ValueError(f"inconsistent winner in {dest}")
    graph = check_trial(case, dest, trial, lock, frozen)
    mapping = load(trial / "mapping.json")
    design = run["design"]
    row.update(graph_sha256=run["graph_sha256"], selected=mapping["selected"], proof=mapping["proof"])
    row.update({k: design[k] for k in ("depth", "physical_cells", "cell_area_um2",
                                      "relays", "dual_transmitters", "capture_lead")})
    costs, row["screen"] = estimates(compiler, dest, trial, graph, run["graph_sha256"])
    row.update(costs)
    if dest.name == "explore":
        ranked = load(dest / "ranking.json")["candidates"][run["graph_sha256"]]
        if ranked["estimated_fj"] != row["nominal_fj"] or ranked["area_um2"] != row["cell_area_um2"]:
            raise ValueError(f"inconsistent ranking in {dest}")
    return row


def summarize(compiler, out, suite=rtl_cases):
    lock = load(out / "lock.json")
    verify(compiler, lock["snapshot_sha256"])
    source_hashes = Path(suite.__file__).with_suffix(".json")
    if digest(source_hashes) != lock["inputs_sha256"]:
        raise ValueError("input commitment changed after placement")
    frozen = load(source_hashes)
    cases = {}
    for case in suite.regions():
        cases[case.name] = {}
        for mode in MODES:
            dest = out / case.name / mode
            row = result(compiler, case, dest, lock, frozen[case.name])
            cases[case.name][mode] = row
            print(case.name, mode, row["status"], row.get("cell_area_um2"), row.get("placed_fj"),
                  row.get("screen", {}).get("prediction"), flush=True)
    write(out / "results.json", dict(lock, cases=cases))
    return all(row["status"] == "pass" for case in cases.values() for row in case.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="directory made by surf_snapshot.py")
    parser.add_argument("out", type=Path, help="fresh experiment directory")
    parser.add_argument("--stream", action="store_true", help="run streaming kernels with --allow-bypass")
    args = parser.parse_args()
    compiler, out = args.compiler.resolve(), args.out.resolve()
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[name] = "1"
    suite = streams if args.stream else rtl_cases
    compile_suite(compiler, out, suite)
    return 0 if summarize(compiler, out, suite) else 1


if __name__ == "__main__":
    sys.exit(main())
