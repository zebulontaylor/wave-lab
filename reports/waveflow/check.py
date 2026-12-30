"""Check or collect the routed benchmark, controller programs and CAE evidence."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
import waveflow as flow
from strobe.integrate.__main__ import select


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compact(row):
    keys = ("layout", "mode", "periods_ps", "codes", "phase_ps", "margin_fs",
            "area_um2", "delay_cells", "routed_sha256", "interface")
    result = {key: row[key] for key in keys if key in row}
    if row.get("reuse"):
        result["reuse"] = {k: v for k, v in row["reuse"].items() if k != "seed"}
    return result


def collect(out, dest):
    report = flow.read(out / "comparison.json")
    require(report["verified"] and report["objective"] == "throughput", "expected verified throughput run")
    name = out.name
    plan = dest / "plans" / f"{name}.json"
    plan.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(out / "selected/plan.json", plan)
    info = flow.read(out / "inputs.json")
    result = dict(top=info["top"], widths=info["widths"], core_um=info["core_um"],
                  tools=flow.read(out / "original/physical.json")["trial"]["tools"],
                  legacy_periods_ps=report["legacy_periods_ps"], plan_sha256=flow.digest(plan))
    ranking = ("layout", "mode", "periods_ps", "area_um2", "feasible", "margin_fs", "delay_cells")
    result["candidates"] = [{k: row[k] for k in ranking} for row in report["rows"]
                            if row["mode"] != "programmable" and row["layout"] != "baseline"]
    roles = dict(baseline=report["baseline"], selected=report["selected"])
    for row in report["rows"]:
        if row["layout"] == "baseline" and row["mode"] == "integrated" and row.get("vcs"):
            roles["clock_only"] = row
    for role, row in roles.items():
        result[role] = save_case(out, dest, name, role, row)
    return result


def save_case(out, dest, name, role, row):
    table = flow.settings_path(out / row["layout"], row.get("tuning", row["mode"]))
    evidence = out / row["vcs"]["result"]
    flow.check_result(out, row, evidence, table)
    gate = flow.read(evidence)
    summary = (Path(gate["logs"]) / "summary.log").read_text()
    gate["logs"] = Path(gate["logs"]).name
    payload = dict(settings=flow.read(table), gate=gate, summary=summary)
    if "width" in row:
        payload["width"] = flow.read(out / row["width"]["result"])
    folder = dest / "evidence"
    folder.mkdir(exist_ok=True)
    archive = folder / f"{name}_{role}.json.gz"
    archive.write_bytes(gzip.compress(json.dumps(payload).encode(), mtime=0))
    return dict(compact(row), evidence_sha256=flow.digest(archive), run=gate["logs"])


def check_case(folder, name, role, block):
    row = block[role]
    path = folder / "evidence" / f"{name}_{role}.json.gz"
    require(flow.digest(path) == row["evidence_sha256"], f"{name} {role}: changed evidence")
    payload = json.loads(gzip.decompress(path.read_bytes()))
    table, gate = payload["settings"], payload["gate"]
    joint = row["mode"] == "integrated"
    key = "integrated_sha256" if joint else "settings_sha256"
    packed = (json.dumps(table, indent=2) + "\n").encode()
    require(gate["settings"][key] == sha256(packed).hexdigest(), "wrong gate clock table")
    require(table["sample_at_edge"] and table["feasible"] and not table["errors"]
            and table["sha256"]["routed.v"] == row["routed_sha256"]
            and [table[k] for k in ("capture_cycles", "step_ps", "margin_ps",
                                    "jitter_ps", "drift_ppm", "ocv_ppm")] == [2, 100, 0, 5, 1000, 0],
            "unexpected clock assumptions")
    require(gate["passed"] and gate["exit_code"] == 0 and gate["logs"] == row["run"]
            and len(gate["cases"]) == 3 and "Regression exit code 0" in payload["summary"],
            "missing passing CAE run")
    entries = {e["tag"]: e for e in table["entries"]}
    vectors = set()
    for tag in flow.TAGS:
        scenario = table["scenarios"][tag]
        point = scenario["point"]
        period = row["periods_ps"][tag]
        code = row["codes"][tag]
        case = gate["cases"][f"{tag}_{period}"]
        require(all((p["period_ps"], p["code"], p["phase_ps"]) == (period, code, row["phase_ps"][tag])
                    for p in (point, case["setting"], entries[tag])), "different programmed clock")
        require(point["margin_fs"] == row["margin_fs"][tag] == min(point["margins_fs"].values())
                and point["margin_fs"] >= 0, "insufficient margin")
        if joint:
            measured = scenario["codes"][code]
            require(table["area_um2"] == row["area_um2"] and table["route"] == dict(routed=1, drc=0, antenna=0),
                    "bad joint route")
            require(select(scenario["corner"], scenario["codes"], table)["point"] == point,
                    "integrated selection differs from full grid")
            raw = measured["raw_sdf_sha256"]
        else:
            require(code is None and scenario["fixed"] == point, "expected zero phase")
            raw = table["sha256"][f"{tag}/raw.sdf"]
        require(case["annotation"]["raw_sdf_sha256"] == raw and case["min_pulse_slack_fs"] >= 0
                and case["clock_pins"] == sum(block["widths"]), "missing pin timing")
        require(case["top"] == block["top"] and case["passed"] and case["first_bad_launch"] is None
                and case["words"] == 10000 and case["other_epoch_mismatches"] > 0
                and case["expected_latency"] == 2 and len(case["pins"]) == block["widths"][1]
                and all(pin["captures"] == 10000 for pin in case["pins"].values()), "incomplete captures")
        if "width" in payload and tag in payload["width"]["corners"]:
            screen = payload["width"]
            data = screen["corners"][tag]
            search = data.get("search", data)
            expected_sdf = measured["sdf_sha256"] if joint else table["sha256"][f"{tag}.sdf"]
            require(screen["manifest_sha256"] == gate["settings"]["preflight_sha256"]
                    and data["sdf_sha256"] == expected_sdf and data["code"] == code
                    and data["continuous"]["period_fs"] == 1000 * period
                    and not data["continuous"]["sample_errors"]
                    and data["continuous"]["captures"] == 10000 * block["widths"][1],
                    "width simulation differs from gate inputs")
            require(0 <= data["observed_width_fs"] <= search["observed_width_fs"]
                    <= search["pooled_width_fs"] <= data["bound_width_fs"]
                    and search["latest"]["last_fs"] - search["earliest"]["first_fs"] == search["pooled_width_fs"]
                    and search["witnesses"][0]["width_fs"] == search["observed_width_fs"],
                    "inconsistent search extrema")
        vectors.add(case["sha256"]["vectors.hex"])
    return vectors


def check(folder):
    results = flow.read(folder / "results.json")
    require(set(results) == set(flow.EXAMPLES), "missing benchmark")
    for name, block in results.items():
        selected = block["selected"]
        winner = flow.best(block["candidates"], "throughput")
        require(winner and all(selected[k] == v for k, v in winner.items() if k != "feasible"),
                f"{name}: ranking disagrees with selected layout")
        path = folder / "plans" / f"{name}.json"
        plan = flow.read(path)
        require(flow.digest(path) == block["plan_sha256"] and plan["top"] == block["top"]
                and sum(edit["count"] for edit in plan["edits"]) == selected["delay_cells"], "wrong plan")
        vectors = set()
        for role in ("baseline", "selected", "clock_only", "fast", "compact"):
            if role in block:
                vectors.update(check_case(folder, name, role, block))
        require(len(vectors) == 1, f"{name}: different stimulus or expected results")
        if "fast" in block:
            path = folder / "plans" / f"{name}_fast.json"
            require(flow.digest(path) == block["fast"]["plan_sha256"], "wrong alternate plan")
            require(block["fast"]["routed_sha256"] == block["second_stream"]["routed_sha256"]
                    and block["fast"]["periods_ps"] == block["second_stream"]["periods_ps"]
                    and block["fast"]["codes"] == block["second_stream"]["codes"]
                    and vectors.isdisjoint(check_case(folder, name, "second_stream", block)),
                    "expected a second stream on the same alternate layout")
        base = block["baseline"]
        gain = base["periods_ps"]["tt"] / selected["periods_ps"]["tt"] - 1
        area = selected["area_um2"] / base["area_um2"] - 1
        print(f"{name}  TT throughput {gain:+.1%}  cell area {area:+.1%}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", type=Path, help="save a verified benchmark to a new folder")
    parser.add_argument("--folder", type=Path, default=HERE)
    args = parser.parse_args()
    if args.collect:
        args.folder.mkdir(parents=True, exist_ok=False)
        data = {name: collect(args.collect / name, args.folder) for name in flow.EXAMPLES}
        flow.dump(args.folder / "results.json", data)
    check(args.folder)
