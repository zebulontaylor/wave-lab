"""Audit the saved SKY130 arithmetic screens or collect a fresh comparison."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from shlex import join
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from compare import BUILD, DEPENDENCIES, WORKSPACE, compare, load_top, read, validate

CORNERS = ("tt_025C_1v80", "ff_n40C_1v95", "ss_n40C_1v40")
# A trial can change the physical implementation without changing the RTL top.
LAYOUTS = {
    "pipe": ("control", "dot4_pipe"),
    "cut": ("cut", "dot4cut_pipe"),
    "original": ("control", "dot4_wave"),
    "b1": ("b1", "dot4_wave"),
    "b2": ("b2", "dot4_wave"),
    "csa": ("csa1", "dot4csa_wave"),
    "csa2": ("csa2", "dot4csa_wave"),
    "csa3": ("csa3", "dot4csa_wave"),
    "csa4": ("csa4", "dot4csa_wave"),
    "csa5": ("csa5", "dot4csa_wave"),
    "hd_pipe": ("hd", "small_hd_pipe"),
    "hd": ("hd", "small_hd_wave"),
    "hd25": ("hd25", "small_hd_wave"),
    "hdall50": ("hdall50", "small_hd_wave"),
    "hd25cbm": ("hd25cbm", "small_hd_wave"),
    "tiled_pipe": ("tiled", "tiled_pipe"),
    "tiled": ("tiled", "tiled_wave"),
    "tiled2": ("tiled2", "tiled_wave"),
    "tiledcsa": ("tiledcsa", "tiledcsa_wave"),
    "tiledcsa4": ("tiledcsa4", "tiledcsa_wave"),
    "parity_pipe": ("control", "parity_pipe"),
    "parity_wave": ("control", "parity_wave"),
}
BASES = {
    "b1": "original", "b2": "original", "csa2": "csa", "csa3": "csa", "csa4": "csa", "csa5": "csa",
    "hd25": "hd", "hdall50": "hd", "hd25cbm": "hd",
    "tiled2": "tiled", "tiledcsa4": "tiledcsa",
}
REFERENCES = {
    "dot4_wave": ("pipe", "cut"),
    "dot4csa_wave": ("pipe", "cut"),
    "small_hd_wave": ("hd_pipe",),
    "tiled_wave": ("tiled_pipe",),
    "tiledcsa_wave": ("tiled_pipe",),
    "parity_wave": ("parity_pipe",),
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def timing_path(directory, name):
    trial, top = LAYOUTS[name]
    if trial == "control":
        return HERE.parent / "sky130" / (top + ".json")
    return directory / (name + ".json")


def inputs(directory, layouts):
    check(layouts.keys() == LAYOUTS.keys(), "incomplete trial matrix")
    data = {}
    for name, (trial, top) in LAYOUTS.items():
        meta = layouts[name]
        check(meta["top"] == top and meta["trial"] == trial and meta["routed"], f"{name}: wrong route")
        check(meta["flops"] == meta["clock_sinks"] == sum(meta["bits"])
              and meta["endpoints"] == sum(meta["bits"][1:]), f"{name}: wrong register count")
        path = timing_path(directory, name)
        hashes = meta["sha256"]
        design = top.rsplit("_", 1)[0]
        for filename in (design + ".sv", *DEPENDENCIES.get(design, ())):
            rtl = WORKSPACE / "wave-array/rtl" / filename
            check(digest(rtl) == hashes[rtl.name], f"{name}: changed RTL {rtl.name}")
        check(digest(path) == hashes["timing.json"], f"{name}: changed timing")
        if name in BASES:
            base = layouts[BASES[name]]
            plan_path = directory / "plans" / (name + ".json")
            check(digest(plan_path) == hashes["plan.json"], f"{name}: changed plan")
            plan = read(plan_path)
            check(plan["top"] == top and plan["mapped_sha256"] == hashes["base.v"] == base["sha256"]["mapped.v"],
                  f"{name}: wrong base netlist")
            check(sum(e.get("count", 0) for e in plan["edits"]) == meta["delay_cells"]
                  == meta["internal_pins"] - base["internal_pins"], f"{name}: wrong delay count")
        else:
            check(meta["delay_cells"] == 0 and "plan.json" not in hashes, f"{name}: unexpected edits")
        steps = [False, True] if name in BASES else [True]
        check([proof["routed"] for proof in meta["equivalence"]] == steps, f"{name}: missing proof")
        routed_proof = (json.dumps(meta["equivalence"][-1], indent=2) + "\n").encode()
        check(sha256(routed_proof).hexdigest() == hashes["equivalence.json"], f"{name}: changed proof")
        for proof in meta["equivalence"]:
            before, after = ("mapped.v", "routed.v") if proof["routed"] else ("base.v", "mapped.v")
            check(proof["equivalent"] and proof["top"] == top
                  and proof["registers"] == meta["flops"] and proof["output_bits"] == meta["bits"][1]
                  and proof["base_sha256"] == hashes[before] and proof["edited_sha256"] == hashes[after]
                  and proof["cells_sha256"] == hashes["sky130_fd_sc_hd__" + CORNERS[0] + ".lib"]
                  and proof.get("plan_sha256") == (None if proof["routed"] else hashes["plan.json"]),
                  f"{name}: wrong equivalence inputs")
        timing = read(path)
        data[name] = timing
        validate(timing)
        check(timing["uncertainty_ps"] == 20, f"{name}: changed uncertainty")
        check({c["name"] for c in timing["corners"]} == set(meta["corners"]) == set(CORNERS),
              f"{name}: wrong corners")
        for corner in timing["corners"]:
            key = corner["name"]
            lib = "sky130_fd_sc_hd__" + key + ".lib"
            check(hashes[lib] == layouts["pipe"]["sha256"][lib], f"{name}: changed {lib}")
            c = meta["corners"][key]
            check(not c["slew_or_cap_violations"] and c["pulse"]["checks"] == 2 * meta["flops"],
                  f"{name}: electrical or clock coverage failure")
            edges = {p["name"] for p in corner["endpoints"]}
            pins = {edge.split(":")[0] for edge in edges}
            check(len(pins) == meta["endpoints"] and len(edges) == meta["endpoint_rows"] and
                  edges == {p + suffix for p in pins for suffix in (":rise", ":fall")},
                  f"{name}: incomplete endpoint timing")
            nodes = corner.get("internal", [])
            check(len(nodes) == meta["internal_pins"] and bool(nodes) == top.endswith("_wave")
                  and all(p["guard_ps"] == 20 for p in nodes), f"{name}: invalid internals")
    return data


def scenarios(layouts, data):
    for wave, (_, top) in LAYOUTS.items():
        if top.endswith("_pipe"):
            continue
        for pipe in REFERENCES[top]:
            for corner in (*CORNERS, "all"):
                row = compare(data[pipe], data[wave], corner, layouts[pipe], layouts[wave])
                pulse = row["pulse"]
                result = pulse.get("wave_at_baseline", row["wave_at_baseline"])
                yield dict(wave=wave, pipe=pipe, corner=corner,
                           baseline_ps=pulse["baseline_ps"],
                           data_min_ps=result["min_period_ps"],
                           lower_ps=pulse["lower_ps"], upper_ps=pulse["upper_ps"],
                           any_phase_floor_ps=max(pulse["wave_min_ps"], result["min_period_any_phase_ps"]),
                           pipe_checks=row["baseline"]["checks"], wave_checks=result["checks"])


def capture(directory):
    directory.mkdir(parents=True, exist_ok=True)
    layouts = {}
    for name, (trial, top) in LAYOUTS.items():
        build = BUILD / "trials" / trial
        design, variant = top.rsplit("_", 1)
        _, meta = load_top(design, variant, True, build)
        folder = build / "route" / top
        record = read(folder / "trial.json")
        hashes = record["sha256"]
        check(meta["sha256"].items() <= hashes.items() and record["top"] == top and
              record["area_um2"] == meta["routed_area_um2"], f"{name}: stale trial")
        check(("plan.json" in hashes) == (name in BASES), f"{name}: unexpected edit history")
        mapped = build / top
        files = ["mapped.json", "stats.json"]
        if name in BASES:
            files += ["plan.json", "base.json", "base.v"]
        for filename in files:
            check(digest(mapped / filename) == hashes[filename], f"{name}: stale {filename}")
        for filename in ("openroad.log", "equivalence.json"):
            check(digest(folder / filename) == hashes[filename], f"{name}: stale {filename}")
        for key in ("tools", "bits", "or_seed", "threads", "core_um", "die_um", "clock_sinks",
                    "clock_buffers", "clock_dummy_loads", "mapped_sequential_um2", "delay_cells", "sha256"):
            meta[key] = record[key]
        meta["trial"] = trial
        meta["equivalence"] = [read(folder / "equivalence.json")]
        if name in BASES:
            meta["equivalence"].insert(0, read(build / top / "equivalence.json"))
            plan = build / top / "plan.json"
            plans = directory / "plans"
            plans.mkdir(exist_ok=True)
            (plans / (name + ".json")).write_bytes(plan.read_bytes())
        layouts[name] = meta
        if trial != "control":
            timing_path(directory, name).write_bytes((folder / "timing.json").read_bytes())
    data = inputs(directory, layouts)
    results = dict(layouts=layouts, scenarios=list(scenarios(layouts, data)))
    (directory / "results.json").write_text(json.dumps(results, allow_nan=False, indent=2) + "\n")


def audit(directory):
    results = read(directory / "results.json")
    layouts = results["layouts"]
    data = inputs(directory, layouts)
    check(list(scenarios(layouts, data)) == results["scenarios"], "changed bounds or slacks")
    return results, data


def route_commands(layouts):
    """Print commands for an unused set of trial directories in wave-physical."""
    for name, (trial, top) in LAYOUTS.items():
        design = top.rsplit("_", 1)[0]
        rtl = "../wave-array/rtl/"
        meta = layouts[name]
        argv = ["python3", "-B", "scripts/trial.py", "--name", trial, "--top", top,
                "--rtl", rtl + design + ".sv", "--bits", *map(str, meta["bits"]),
                "--core-um", str(meta["core_um"])]
        if design in DEPENDENCIES:
            argv.extend(["--extra-rtl", *(rtl + f for f in DEPENDENCIES[design])])
        if name in BASES:
            argv.extend(["--plan", f"../wave-lab/reports/arithmetic/plans/{name}.json"])
        yield join(argv)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--routes", action="store_true", help="print sequential route commands")
    options.add_argument("--capture", type=Path, help="collect routed builds into this directory")
    args = parser.parse_args()
    try:
        if args.capture:
            capture(args.capture)
        results, _ = audit(args.capture or HERE)
    except (KeyError, ValueError, OSError) as exc:
        parser.error(str(exc))
    if args.routes:
        print(*route_commands(results["layouts"]), sep="\n")
        return
    print("Zero phase, one launch per clock. Bounds include high/low pulse checks. Times in ps.")
    print("Wave         Pipe       Corner   Pipe T    Lower    Upper   Any-phase   Setup    Hold   Internal")
    for r in results["scenarios"]:
        checks = r["wave_checks"]
        print(f"{r['wave']:<12} {r['pipe']:<10} {r['corner'].split('_')[0]:6} "
              f"{r['baseline_ps']:>8} {r['lower_ps']:>8} {r['upper_ps']:>8} "
              f"{r['any_phase_floor_ps']:>11} {checks['setup']['slack_ps']:>7} "
              f"{checks['hold']['slack_ps']:>7} {checks['internal']['slack_ps']:>10}")


if __name__ == "__main__":
    main()
