"""Collect existing route reports and CAE logs without running EDA tools."""
import argparse
from collections import Counter
import csv
import gzip
import json
from math import ceil, floor
from pathlib import Path
import re
import sys

from compare_bits import ARITHMETIC, FIX, HERE, MAIN, MARGIN, MIXED, WITNESS, gate_run, require

PHYSICAL = HERE.parents[3] / "wave-physical"
sys.path.insert(0, str(HERE.parent / "tree_sta"))
from extract import inventory, screen
from screen import digest


def topology(netlist, mapped, count):
    """Remove only the new registers and named delay cells to compare routes."""
    pins = inventory(netlist, mapped)
    graph = {}
    stores = {f"store_{i}/Q": f"_{502+i}_/D" for i in range(count)}
    require({p for p, v in pins.items() if v[0] == "cut_Q"} == stores.keys(), "unexpected store")
    require({v[1] for v in pins.values() if v[0] == "launch_Q"} ==
            {f"{port}[{i}]" for port in "ab" for i in range(16)}, "launch bank")
    for bit in range(10):
        output = f"_{502+bit}_"
        require(pins[f"{output}/Q"][1] == f"sum[{bit}]", output)
        if bit < count:
            require(pins[f"{output}/D"][3] == [(f"{output}/D", f"store_{bit}/Q")], output)
    for pin, (role, label, cell, wires) in pins.items():
        if role == "padding" or role.startswith("cut"):
            continue
        graph[pin] = [label, cell]
        for load, driver in wires:
            if driver in stores:
                require(load == stores[driver], "mixed word ages")
                driver = pins[driver[:-1] + "D"][3][0][1]
            while pins[driver][0] == "padding":
                driver = pins[driver][3][0][1]
            require(pins[driver][0] in {"launch_Q", "logic"}, driver)
            graph[pin].append((load, driver))
    return graph


def collect(trials, variant):
    route, = (trials / variant / "route").glob("*")
    top = route.name
    folder = route.parents[1] / top
    layout = json.loads((route / "summary.json").read_text())
    timing = json.loads((route / "timing.json").read_text())
    count = MAIN[variant]
    pins, logic, clocks = screen.inventory(folder, top, (32, 10, count))
    hashes = layout["sha256"]
    for p in (route / "routed.v", route / "routed.spef", route / "timing.json", folder / "mapped.v"):
        require(digest(p) == hashes[p.name], str(p))
    for p in (folder / "mapped.json", folder / "base.v", route / "openroad.log", route / "route.tcl"):
        hashes[p.name] = digest(p)
    cells = json.loads((folder / "mapped.json").read_text())["modules"][top]["cells"]
    graph = topology((route / "routed.v").read_text(), cells, count)
    area, = re.findall(r"^Design area (\d+) um", (route / "openroad.log").read_text(), re.M)
    layout = dict(top=top, flops=len(clocks), area_um2=int(area), sha256=hashes,
                  delay_cells=sum(i.startswith("wp_delay_") for i in cells))
    record = dict(timing=timing)
    for corner in timing["corners"]:
        name = corner["name"]
        paths = route / name / "paths.tsv"
        hashes[name + "/paths.tsv"] = digest(paths)
        require(screen.endpoints(paths, pins) == corner["endpoints"], str(paths))
        ranges = {pin: [] for pin in sorted(pins)}
        for row in csv.DictReader(paths.read_text().splitlines(), delimiter="\t"):
            pin = row["pin"]
            store = next((i for i in range(count) if pin == f"_{502+i}_/D"), None)
            require(row["launch"] == f"store_{store}/Q" if store is not None else
                    bool(re.fullmatch(r"_(51[2-9]|5[23]\d|54[0-3])_/Q", row["launch"])), pin)
            ranges[pin].append(float(row["arrival_ps"]))
        work = route / "storage" / name if count else route / name
        screen.check_annotation(work / "parasitics.rpt")
        require(not (work / "limits.rpt").read_text().strip(), "electrical violations")
        report = work / ("arrivals.tsv" if count else "internal.tsv")
        hashes[name + "/" + report.name] = digest(report)
        nodes = screen.internals(report, logic, MARGIN)
        if not count:
            require(nodes == corner["internal"], "reference internal coverage")
        pulse = screen.check_pulses(work / "pulse.rpt", clocks, MARGIN)
        hashes[name + "/pulse.rpt"] = digest(work / "pulse.rpt")
        record[name[:2]] = dict(ranges={p: [floor(min(v)), ceil(max(v))] for p, v in ranges.items()},
                                internal={p["name"]: [p["early_ps"], p["late_ps"]] for p in nodes},
                                pulse_floor_ps=pulse["min_period_ps"])
    return layout, record, graph


def mixed(trials, variant):
    route = trials / variant / "route/dot4csa_wave"
    report = route / "storage.json"
    info = json.loads(report.read_text())
    hashes = info["sha256"]
    for name in ("routed.v", "routed.spef", "openroad.log"):
        require(digest(route / name) == hashes[name], name)
    require("csax_" + info["mode"] == variant and info["guard_ps"] == info["uncertainty_ps"] == MARGIN,
            "storage screen mismatch")
    layout = dict(top=info["top"], area_um2=int(info["area_um2"]), delay_cells=info["delay_cells"],
                  flops=info["clock_sinks"], sha256={**hashes, "storage.json": digest(report)})
    corners = {}
    for name, corner in info["corners"].items():
        checks = route / "storage" / name / "checks.json"
        require(digest(checks) == corner["sha256"]["checks.json"], name)
        corners[name[:2]] = dict(**corner, checks=json.loads(checks.read_text()))
    return layout, dict(corners=corners)


def events(logs, run):
    """Bin final D transitions on changed bits and count transitions per capture interval."""
    def trace(filename):
        path = logs / filename
        require(digest(path) == run["evidence"][filename], filename)
        return path.read_text().splitlines()

    key, = [k for k in run["cases"] if k.startswith("tt_")]
    period = int(key.split("_")[1])
    vectors = []
    for line in trace(f"{key}_stimulus.log"):
        kind, _, word, operand, result = line.split()
        require(kind == "W" and int(word) == len(vectors), line)
        packed = int(operand, 16)
        total = sum(((packed >> k) & 15) * ((packed >> (k + 16)) & 15) for k in range(0, 16, 4))
        require(int(result, 16) == total, line)
        vectors.append((packed, total))
    require(len(vectors) == 10000, "stimulus length")
    pins = run["cases"][key]["pins"]
    histograms = []
    step = period * 1000
    for bit in range(10):
        pin = pins[f"_{502+bit}_/D"]
        histogram = Counter()
        index = changes = 0
        last = -1
        value = None
        for line in trace(f"{key}_bit{bit}_events.log"):
            kind, time, *fields = line.split()
            time = int(time)
            require(time > last, "unordered events")
            if kind == "D":
                require(fields[0] in ("0", "1") and fields[0] != value, line)
                value = fields[0]
                changes += 1
            elif kind == "C":
                expected = str((vectors[index][1] >> bit) & 1)
                require(fields == [str(index), expected] and value == expected, line)
                require(time == pin["first_capture_fs"] + step * index, "capture index")
                if index:
                    launch = time - pin["insertion_fs"] - 2 * step
                    changed = ((vectors[index][1] ^ vectors[index-1][1]) >> bit) & 1
                    require(changes % 2 == changed, "transition parity")
                    histogram[changes, last - launch if changed else None] += 1
                index += 1
                changes = 0
            else:
                require(kind == "E" and index == len(vectors), line)
            last = time
        histograms.append([[count, fs, n] for (count, fs), n in histogram.items()])
    return dict(period_ps=period, vectors_sha256=gate_run.json_digest(vectors), histograms=histograms)


def save_run(variant, layout, record, logs):
    if variant == "csa5":
        run = json.loads((ARITHMETIC / "gates/csa5.json").read_text())
        record["events"] = events(logs, run)
        layout["logs"] = logs.name
        return
    manifest = json.loads((logs / "manifest.json").read_text())
    hashes = layout["sha256"]
    require(all(hashes[k] == v for k, v in manifest["source_sha256"].items()), "stale route")
    run = gate_run.collect(variant, logs)
    record["events"] = events(logs, run)
    if variant in MIXED:
        hashes["timing.json"] = digest(logs / "timing.json")
        record["timing"] = json.loads((logs / "timing.json").read_text())
        run["midpoints"] = json.loads((logs / "midpoints.json").read_text())
        run["evidence"]["midpoints.json"] = digest(logs / "midpoints.json")
    gate = HERE / f"{variant}.json"
    gate.write_text(json.dumps(run, indent=2) + "\n")
    layout.update(gate_sha256=digest(gate), logs=logs.name)


def witness(logs, period, launch, variant=WITNESS):
    key = f"ss_{period}"
    run = gate_run.collect(variant, logs)
    require(digest(logs / "ss.sdf") == run["inputs"]["ss.sdf"], "SS annotation")
    source = 50_001_000 + (launch + 1) * period * 1000
    trace = (logs / f"{key}_bit4_events.log").read_text().splitlines()
    end, = [int(t) for kind, t, *fields in map(str.split, trace)
            if kind == "C" and fields == [str(launch), "0"]]
    edges = [(end, "_506_/CLK", 1)]
    edges += [(int(t), "_506_/D", int(fields[0])) for kind, t, *fields in map(str.split, trace)
              if kind == "D" and source <= int(t) <= end]
    for line in (logs / f"{key}_probe.log").read_text().splitlines():
        _, t, name, value = line.split()
        if name.startswith("store_4/") and source - 3_000_000 < int(t) < end:
            edges.append((int(t), name, int(value)))
    inputs = [line.split()[2:] for line in (logs / f"{key}_stimulus.log").read_text().splitlines()]
    sample = dict(period_ps=period, launch=launch, events=sorted(edges), logs=logs.name,
                  words=inputs[launch:launch+2],
                  sdf_sha256=run["inputs"]["ss.sdf"], cells_sha256=run["inputs"]["cells.v"])
    if not run["cases"][key]["passed"]:
        sample["failure"] = run
    return sample


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=Path, default=PHYSICAL / "build/trials")
    parser.add_argument("--logs", type=Path, default=PHYSICAL / "build/vcs")
    parser.add_argument("--runs", nargs="+", metavar="VARIANT=RUN")
    parser.add_argument("--failures", nargs=2, metavar=("SS14700", "SS15100"))
    args = parser.parse_args()
    if args.runs:
        runs = dict(arg.split("=", 1) for arg in args.runs)
    else:
        saved = json.loads((HERE / "sources.json").read_text())["layouts"]
        runs = {key: v["logs"] for key, v in saved.items() if "logs" in v}
    require(set(runs) == set(MAIN) | set(MIXED), "expected one run per variant")
    failures = args.failures or json.loads((HERE / "sources.json").read_text())["failures"]
    layouts, snapshot = {}, {}
    for variant in (*MAIN, *MIXED):
        if variant in MIXED:
            layout, record = mixed(args.trials, variant)
        else:
            layout, record, graph = collect(args.trials, variant)
            if variant == "csa5":
                reference = graph
                layout["gate_sha256"] = digest(ARITHMETIC / "gates/csa5.json")
            else:
                require(graph == reference, f"{variant} changed logic")
        save_run(variant, layout, record, args.logs / runs[variant])
        report = args.trials / variant / "route" / layout["top"]
        info = json.loads((report / ("trial.json" if variant == "csa5" else "storage.json")).read_text())
        require(info["area_um2"] == layout["area_um2"] and info["delay_cells"] == layout["delay_cells"],
                "trial inventory")
        if variant != "csa5":
            zero = json.loads((report / "digital.json").read_text())
            require(zero["storage_sha256"] == digest(report / "storage.json"), "stale digital check")
            layout["sha256"]["digital.json"] = digest(report / "digital.json")
            layout["sha256"]["storage.json"] = zero["storage_sha256"]
            record["digital"] = zero["corners"]
            for name, corner in record["digital"].items():
                checks = report / "storage" / name / "digital_checks.json"
                corner["checks"] = json.loads(checks.read_text())
                corner["internal_floor_ps"] = info["corners"][name]["internal_floor_ps"]
        for field in ("tools", "core_um", "threads", "or_seed"):
            layout[field] = info[field]
        layouts[variant], snapshot[variant] = layout, record
    snapshot[WITNESS]["witness"] = [
        witness(args.logs / runs[WITNESS], 14300, 1115),
        witness(args.logs / failures[0], 14700, 1115),
        witness(args.logs / failures[1], 15100, 233),
    ]
    snapshot[FIX]["witness"] = [witness(args.logs / runs[FIX], 14700, 1115, FIX)]
    raw = HERE / "timing.json.gz"
    raw.write_bytes(gzip.compress(json.dumps(snapshot, separators=(",", ":")).encode(), mtime=0))
    source = dict(layouts=layouts, snapshot=digest(raw), failures=failures)
    (HERE / "sources.json").write_text(json.dumps(source, indent=2) + "\n")


if __name__ == "__main__":
    main()
