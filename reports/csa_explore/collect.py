"""Compare physical arrivals and clock windows on the routed CSA trials."""

import csv
from hashlib import sha256
import json
from math import ceil, floor
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PHYSICAL = HERE.parents[2] / "wave-physical"
sys.path.insert(0, str(PHYSICAL))
from gate.trial import inventory

TT = "tt_025C_1v80"
CORNERS = (TT, "ff_n40C_1v95", "ss_n40C_1v40")
CONTROLS = "csa1 csa2 csa5 compact1 compact_mix2 cut".split()
TRIALS = """control group sym group_sym mux group_mux fork1 fork2
group_tt sym_tt group_sym_tt mux_tt group_mux_tt group_mux_mix
low low3 latch fall latchpad fallpad latchlean latchleanpad latchleanfix""".split()


def spans(route, storage):
    """Keep both transition polarities. Count delay only up to first storage."""
    times = {}
    if storage:
        for line in (route / "storage" / TT / "arrivals.tsv").read_text().splitlines():
            pin, *values = line.split()
            if pin.endswith("/D"):
                times[pin] = [float(x) * 1000 for x in values]
    else:
        with (route / TT / "paths.tsv").open() as f:
            for row in csv.DictReader(f, delimiter="\t"):
                times.setdefault(row["pin"], []).append(float(row["arrival_ps"]))
    cells = inventory((route / "routed.v").read_text())
    outputs = {int(p["Q"][4:-1]): inst for inst, (_, p) in cells.items()
               if p.get("Q", "").startswith("sum[")}
    result = []
    for i in range(10):
        pin = f"store_{i}/D"
        values = times[pin if pin in times else outputs[i] + "/D"]
        result.append((floor(min(values)), ceil(max(values))))
    return result


def row(trial, gates):
    route, = (PHYSICAL / "build/trials" / trial).glob("route/*")
    storage = (route / "storage.json").exists()
    data = json.loads((route / ("storage.json" if storage else "trial.json")).read_text())
    digital = {}
    if storage:
        windows = {k: v["duty_50"] for k, v in data["corners"].items()}
        model = json.loads((route / "digital.json").read_text())
        assert sha256((route / "storage.json").read_bytes()).hexdigest() == model["storage_sha256"]
        digital = {k: v["duty_50"] for k, v in model["corners"].items()}
        limit = data["corners"][TT]["internal_floor_ps"]
    elif trial == "cut":
        limit = ""
        windows = data["windows"]
    else:
        timing = json.loads((route / "timing.json").read_text())
        tt, = [c for c in timing["corners"] if c["name"] == TT]
        limit = max(p["late_ps"] - p["early_ps"] + p["guard_ps"]
                    for p in tt["internal"]) + timing["uncertainty_ps"]
        windows = data["windows"]
        # The digital receiver samples at the edge even with negative Liberty hold.
        u = timing["uncertainty_ps"]
        for c in timing["corners"]:
            name = c["name"]
            setup = max(p["late_ps"] + max(0, p["setup_ps"]) + u for p in c["endpoints"])
            hold = min(p["early_ps"] - max(0, p["hold_ps"]) - u for p in c["endpoints"])
            low = max(windows[name]["min_period_ps"], ceil(setup / 2))
            digital[name] = dict(min_period_ps=low, max_period_ps=hold, feasible=low <= hold)
    result = dict(trial=trial, area_um2=round(data["area_um2"]), delays=data["delay_cells"],
                  clock_sinks=data["clock_sinks"], tt_internal_floor_ps=limit,
                  tt_bank_ps="", tt_widest_ps="", tt_bit8_ps="", tt_bit9_ps="")
    if trial != "cut":
        first = spans(route, storage)
        widths = [b - a for a, b in first]
        result.update(tt_widest_ps=max(widths), tt_bit8_ps=widths[8], tt_bit9_ps=widths[9])
        if not storage:
            result["tt_bank_ps"] = max(b for a, b in first) - min(a for a, b in first)
    for name in CORNERS:
        for side in ("min", "max"):
            result[f"{name[:2]}_{side}_ps"] = windows[name][side + "_period_ps"]
            result[f"{name[:2]}_digital_{side}_ps"] = digital.get(name, {}).get(side + "_period_ps")
    for name in CORNERS:
        result[name[:2] + "_gate_ps"] = ""
    if trial not in CONTROLS:
        for manifest in sorted((PHYSICAL / "build/vcs").glob("run.*/manifest.json"),
                               key=lambda p: p.stat().st_mtime):
            m = json.loads(manifest.read_text())
            logs = manifest.parent
            if m.get("route") != str(route.relative_to(PHYSICAL)):
                continue
            if any(m["source_sha256"][f] != data["sha256"][f] for f in
                   ("routed.v", "routed.spef", *(f"sky130_fd_sc_hd__{c}.lib" for c in CORNERS))):
                continue
            if not (logs / "pin_checks.json").exists():
                continue
            checks = json.loads((logs / "pin_checks.json").read_text())
            summary = (logs / "summary.log").read_text()
            assert "Log transfer exit code 0" in summary
            if all(check["passed"] for check in checks.values()):
                assert "Regression exit code 0" in summary and "validation exit code 0" in summary
            for case, check in checks.items():
                corner, period = case.split("_")
                assert check["words"] == 10000 and check["expected_latency"] == 2
                failure = check["first_bad_launch"]
                # Repeats of one case must agree before sharing a row.
                if (trial, case) in gates:
                    assert gates[trial, case]["passed"] == check["passed"]
                window, = [v for k, v in digital.items() if k.startswith(corner + "_")]
                inside = (window["feasible"] and window["min_period_ps"] <= int(period)
                          <= window["max_period_ps"])
                gates[trial, case] = dict(
                    trial=trial, corner=corner, period_ps=period, inside_digital_window=inside,
                    passed=check["passed"], first_bad_launch=failure["index"] if failure else "",
                    pin=failure["pin"] if failure else "", run=logs.name)
                if not check["passed"]:
                    assert failure is not None
                    continue
                banks = [check["pins"]]
                if m.get("storage"):
                    banks.append(json.loads((logs / "midpoints.json").read_text())[case])
                for pins in banks:
                    assert len(pins) == 10 and all(p["captures"] == 10000 for p in pins.values())
                assert result[corner + "_min_ps"] <= int(period) <= result[corner + "_max_ps"]
                if inside:
                    key = corner + "_gate_ps"
                    result[key] = min(result[key] or int(period), int(period))
    return result


def write_csv(name, rows):
    with (HERE / name).open("w") as f:
        out = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


if __name__ == "__main__":
    gates = {}
    rows = [row(name, gates) for name in CONTROLS + ["csax_" + t for t in TRIALS]]
    write_csv("routes.csv", rows)
    write_csv("gates.csv", list(gates.values()))
