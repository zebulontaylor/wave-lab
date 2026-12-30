#!/usr/bin/env python3
"""Render the clock calibration evidence as a self-contained HTML file."""

import argparse
import csv
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
sys.path.insert(0, str(LAB))
from reports.calibration.pvt import check_pvt as audit

PVT = audit.PVT
sys.path.insert(0, str(PVT))
from datapath.grid import error

BINARY = LAB / "examples/binary_dot/results/table.json"
MONITOR = PVT / "monitor/bounds.json"
# Prefer changing one independent variable, then compare a distant pair.
PAIRS = (
    ("Voltage only", "ff_n40C_1v56", "ff_n40C_1v65"),
    ("TT vs. SS", "tt_025C_1v80", "ss_n40C_1v60"),
    ("Temperature only", "ss_n40C_1v40", "ss_100C_1v40"),
)


def conflicts(rows):
    """Include only measured, resolved equal readings with disjoint legal grids."""
    choices = []
    for label, first, second in PAIRS:
        if first not in rows or second not in rows:
            continue
        a, b = rows[first], rows[second]
        if (a["clk_code"] and all(a[k] == b[k] for k in ("rise", "fall", "clk_code", "period_ps"))
                and a["grid_ps"] and b["grid_ps"] and set(a["grid_ps"]).isdisjoint(b["grid_ps"])):
            choices.append(dict(label=label, keys=[first, second]))
    return choices


def group(lib):
    if lib["anchor"]:
        return 0
    if not 1.40 <= lib["voltage_v"] <= 1.95:
        return 3
    if not -40 <= lib["temperature_c"] <= 25:
        return 2
    return 1


def classify(row):
    if row["status"] != "outside":
        return row["status"]
    grid = row["grid_ps"]
    if not grid:
        return "empty"
    if row["period_ps"] < grid[0]:
        return "short"
    if row["period_ps"] > grid[-1]:
        return "long"
    return "excluded"


def analog_points(path):
    result = {}
    if path.is_file():
        with path.open(newline="") as source:
            for row in csv.DictReader(source):
                point = row["process"].lower(), int(row["temp_c"]), int(row["mv"])
                if point in result:
                    raise ValueError(f"duplicate analog sample at {point}")
                result[point] = dict(rise=row["rise_first"], fall=row["fall_first"],
                                     code=int(row["clk_code"]), decision=row["decision"],
                                     guard=float(row["d_guard_ps"]))
    return result


def project(rows, libraries, taps, timing, analog):
    """Join by named library. Join independent device measurements by exact P, V and T."""
    points = {}
    for key, row in rows.items():
        lib, sense, data = libraries[key], taps["corners"][key], timing["corners"][key]
        grid = row["grid_ps"]
        best = data["period_ps"]
        if (grid != data["grid_ps"] or
                any(b - a != timing["step_ps"] for a, b in zip(grid, grid[1:]))):
            raise ValueError(f"{key}: inconsistent legal periods")
        margins = data["margins_fs"]
        if len(grid) != len(margins) or (grid and min(margins) < 0):
            raise ValueError(f"{key}: inconsistent period margins")
        if best != (grid[margins.index(max(margins))] if grid else None):
            raise ValueError(f"{key}: inconsistent best local setting")
        identity = lib["process"], lib["temperature_c"], round(lib["voltage_v"]*1000)
        request = row["period_ps"]
        if request is not None:
            delta = error(request)
            setup = 2 * (request - delta) - data["setup_ps"]
            hold = data["max_period_ps"] - request - delta
        else:
            setup = hold = None
        points[key] = dict(row, group=group(lib), process=lib["process"].upper(),
                           volts=lib["voltage_v"], temp=lib["temperature_c"], setup=setup, hold=hold,
                           result=classify(row), best=best, analog=analog.get(identity),
                           margins=margins, electrical=data["slew_or_cap_violations"],
                           controller=sense["integrated"]["0"]["controller"]["setup_ps"],
                           first=sense["first_margin_ps"], settled=sense["settled_margin_ps"],
                           reason=sense["reason"])
    return dict(rows=points, pairs=conflicts(points), step=timing["step_ps"])


def four_taps(rows, design):
    """Bind each count vector to a table setting and, if saved, its gate run."""
    tile = design == "tile_cm3100"
    source = audit.SOLVER / ("table.json" if tile else "binary_dot.json")
    table = audit.read(source)
    datapath = PVT / "datapath" / f"{design}.json"
    if (table["design"] != design or not table["feasible"] or
            table["sha256"] != dict(datapath=audit.digest(datapath), taps=audit.digest(MONITOR))):
        raise ValueError(f"{design}: four-tap table belongs to another design or sensor")
    monitor = audit.read(MONITOR)["corners"]
    by_counts = {tuple(e["counts"]): e for e in table["entries"]}
    if len(by_counts) != len(table["entries"]) or table["corners"].keys() != rows.keys():
        raise ValueError(f"{design}: incomplete or ambiguous tap counts")
    runs = []
    timing = audit.read(datapath)["corners"]
    for file in ("results.json" if tile else "binary_dot.json", f"routed_{design}.json"):
        path = PVT / "closedloop" / file
        if not path.is_file():
            continue
        archive = audit.read(path)
        if archive["design"] != design or archive["sha256"]["table.json"] != audit.digest(source):
            raise ValueError(f"{design}: incompatible gate archive")
        hardware = archive["corners"]
        routed = "control.v" in archive["sha256"]
        # The routed-controller screen covers only the characterized supply range.
        subset = {k: row for k, row in rows.items() if not routed or row["in_range"]}
        audit.check_four_taps(subset, table, hardware)
        runs.append((routed, hardware))
    result = {}
    for key, row in rows.items():
        sensor = table["corners"][key]
        counts = sensor["counts"]
        entry = by_counts.get(tuple(counts))
        if (monitor[key]["capture_cycles"] != counts or bool(entry) != row["in_range"] or
                monitor[key]["guarded_margin_ps"] != sensor["guarded_margin_ps"] or
                (entry and (key not in entry["corners"] or entry["period_ps"] not in row["grid_ps"]))):
            raise ValueError(f"{key}: four-tap setting disagrees with sensor or timing")
        vcs = []
        for routed, hardware in runs:
            if key not in hardware:
                continue
            actual = hardware[key]
            if (actual["counts"] != counts or actual["sdf_sha256"] != timing[key]["sdf_sha256"]
                    or actual["sensor_sdf_sha256"] != monitor[key]["sdf_sha256"]
                    or routed != ("control_sdf_sha256" in actual)):
                raise ValueError(f"{key}: incompatible gate timing or tap observations")
            case = {k: actual[k] for k in ("outcome", "period_ps", "checked", "restart_words")}
            vcs.append(dict(case, routed=routed))
        result[key] = dict(counts=counts, guard=sensor["guarded_margin_ps"],
                           shift=sensor["mismatch_limit_ppm"],
                           clk_code=entry["clk_code"] if entry else None,
                           period_ps=entry["period_ps"] if entry else None,
                           result="inside" if entry else "stopped", vcs=vcs)
    return result


def collect():
    libraries = audit.read(PVT / "lib/manifest.json")["corners"]
    taps = audit.read(audit.TAPS)
    analog = analog_points(PVT / "analog/results.csv")
    timing = audit.read(PVT / "datapath/binary_dot.json")
    binary = audit.compare(libraries, timing, taps, audit.read(BINARY))
    designs = {
        "tile_cm3100": project(audit.verify(), libraries, taps, audit.read(audit.TILE), analog),
        "binary_dot": project(binary, libraries, taps, timing, analog),
    }
    for design, model in designs.items():
        model["four"] = four_taps(model["rows"], design)
    return designs


def render(designs, output):
    payload = json.dumps(designs, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    html = (HERE / "viewer.html").read_text().replace("/* CASES */", payload)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html)
    print(output, {design: len(data["rows"]) for design, data in designs.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, default=LAB / "build/pvt.html")
    args = parser.parse_args()
    try:
        render(collect(), args.output)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
