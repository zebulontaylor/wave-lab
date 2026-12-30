"""Sweep ideal carry-fork delays on the original csa1 TT route."""

import argparse
import csv
import gzip
from itertools import groupby, product
import json
from math import ceil, floor, isclose, isfinite
import os
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
PHYSICAL = LAB.parent / "wave-physical"
SOURCE = PHYSICAL / "build/trials/csa1/route/dot4csa_wave"
ARCHIVE = HERE.parent / "tree_sta"
sys.path.insert(0, str(PHYSICAL / "scripts"))
import screen

TT = screen.CORNERS[0]
FORKS = {"_493_/Y": (493, "_494_/A", "_496_/B"),
         "_492_/X": (492, "_495_/A", "_496_/A")}
GATES = set(FORKS) | {"_494_/Y", "_495_/Y", "_496_/Y", "_497_/Y", "_498_/Y", "_501_/Y"}
RECEIVERS = {8: "_510_/D", 9: "_511_/D"}
SINKS = {sink: pin for pin, (_, *sinks) in FORKS.items() for sink in sinks}
PINS = GATES | SINKS.keys() | set(RECEIVERS.values())
EDGES = tuple(product(("min", "max"), ("rise", "fall")))
KEYS = {(pin, *edge) for pin in PINS for edge in EDGES}
ZERO = ("fixed", 0, 0)
RAW = ("raw", 0, 0)
RESTORED = ("restored", 0, 0)
PROBES = {ZERO, ("fixed", 200, 0), ("fixed", 500, 0), ("fixed", 500, 500),
          ("fixed", 1800, 0), ("fixed", 0, 1800), ("fixed", 1800, 1800),
          ("early", 500, 0), ("early", 1000, 1000)}


def grid():
    """Use finer steps near the first path switches and extend past the plateau."""
    points = {("fixed", a, b) for a, b in product(range(0, 501, 10), repeat=2)}
    for mode, stop in [("fixed", 1800), ("early", 1000)]:
        for t in (*range(0, 501, 2), *range(510, stop + 1, 10)):
            points.add((mode, t, 0))
        for t in range(0, stop + 1, 10):
            points.update({(mode, t, t), (mode, 0, t)})
    return sorted(points, key=lambda p: (p[0] == "early", p[2], p[1]))


def inputs(lib):
    manifest = json.loads((ARCHIVE / "sources.json").read_text())
    hashes = manifest["layouts"]["csa"]["sha256"]
    archive = ARCHIVE / "pins.json.gz"
    files = [SOURCE / name for name in ("routed.v", "routed.spef", "timing.json")]
    files.extend([lib, archive])
    for path in files:
        expected = (manifest["snapshots"] if path == archive else hashes)[path.name]
        if screen.digest(path) != expected:
            raise ValueError(f"Changed csa1 input {path}")
    timing = json.loads((SOURCE / "timing.json").read_text())
    corner, = [c for c in timing["corners"] if c["name"] == TT]
    with gzip.open(archive) as stream:
        pins = json.load(stream)["csa"]
    return corner, timing["uncertainty_ps"], pins, files


def run(work, lib, points):
    with (work / "grid.tsv").open("w") as stream:
        for point in points:
            print(*point, int(point in PROBES), sep="\t", file=stream)
    screen.run(["sta", "-no_init", "-exit", str(HERE / "sweep.tcl")], work, "sta.log",
               LIB=str(lib), TOP="dot4csa_wave", INTERNAL="1",
               MEASURE=str(PHYSICAL / "scripts/measure.tcl"),
               NETLIST=str(SOURCE / "routed.v"), PARASITICS=str(SOURCE / "routed.spef"))
    log = (work / "sta.log").read_text()
    if "Warning:" in log or (work / "limits.rpt").read_text().strip():
        raise ValueError(f"Check OpenSTA warnings and limits in {work}")
    if not log.startswith("OpenSTA 2.7.0 "):
        raise ValueError(f"Expected OpenSTA 2.7.0 in {work / 'sta.log'}")
    screen.check_annotation(work / "parasitics.rpt")
    return log.splitlines()[0]


def check_baseline(work, corner):
    pins = {p["name"] for p in corner["internal"]}
    endpoints = {p["name"].split(":")[0] for p in corner["endpoints"]}
    if screen.internals(work / "internal.tsv", pins, 20) != corner["internal"]:
        raise ValueError("Changed csa1 internal bounds")
    if screen.endpoints(work / "paths.tsv", endpoints) != corner["endpoints"]:
        raise ValueError("Changed csa1 receiver bounds")
    with (work / "paths.tsv").open() as stream:
        return {key(row): row for row in csv.DictReader(stream, delimiter="\t")}


def key(row):
    return row["pin"], row["sense"], row["edge"]


def setting(row):
    return row["mode"], int(row["d493_ps"]), int(row["d492_ps"])


def samples(stream):
    for point, rows in groupby(csv.DictReader(stream, delimiter="\t"), setting):
        data = {}
        for row in rows:
            k = key(row)
            if k in data or k not in KEYS:
                raise ValueError(f"Duplicate or unexpected {k} at {point}")
            for field in ("arrival_ps", "slew_ps"):
                row[field] = float(row[field])
                if not isfinite(row[field]) or row[field] <= 0:
                    raise ValueError(f"Invalid {field} at {point}, {k}")
            path = row["path"].split()
            if not path[0].endswith("/Q") or path[-1] != row["pin"]:
                raise ValueError(f"Invalid path at {point}, {k}")
            forks = set(path) & FORKS.keys()
            if len(forks) > 1:
                raise ValueError(f"Unexpected serial carry forks at {point}, {k}")
            row["via"] = FORKS[forks.pop()][0] if forks else "other"
            data[k] = row
        if data.keys() != KEYS:
            raise ValueError(f"Missing paths at {point}, {KEYS - data.keys()}")
        yield point, data


def near(actual, expected, message):
    if not isclose(float(actual), float(expected), abs_tol=0.01):
        raise ValueError(f"{message}: got {actual}, expected {expected}")


def check_raw(data, pins):
    """Check both polarities at the drivers, wire ends, gates and receivers."""
    reference = {pin: pins[pin][4] for pin in GATES | set(RECEIVERS.values())}
    for pin in GATES:
        for sink, driver, times in pins[pin][3]:
            if sink in SINKS:
                if SINKS[sink] != driver:
                    raise ValueError(f"Unexpected driver at {sink}")
                reference[sink] = times
    for (pin, sense, edge), row in data.items():
        near(row["arrival_ps"], reference[pin][EDGES.index((sense, edge))], pin)
    for pin in RECEIVERS.values():
        for sense, route in zip(("min", "max"), pins[pin][6:8], strict=True):
            winner = extreme(data, pin, sense)
            if winner["path"].split() != [name for name, _ in route]:
                raise ValueError(f"Changed {sense} path at {pin}")
    return reference


def check_sample(point, data, raw):
    """A fixed offset must move each branch by exactly the requested amount."""
    mode, d493, d492 = point
    for k, row in data.items():
        pin, sense, edge = k
        base = raw[k]
        near(row["slew_ps"], base["slew_ps"], f"Slew at {point}, {k}")
        if mode == "early" and sense == "max":
            near(row["arrival_ps"], base["arrival_ps"], f"Late arrival at {point}, {k}")
        if pin in FORKS or pin in SINKS:
            fork = SINKS.get(pin, pin)
            delta = d493 if fork == "_493_/Y" else d492
            if mode == "early" and sense == "max":
                delta = 0
            near(row["arrival_ps"], base["arrival_ps"] + delta, f"Fork arrival at {point}, {k}")
            if row["path"] != base["path"]:
                raise ValueError(f"Changed path to {pin} at {point}")
        if sense == "min" and row["arrival_ps"] > data[pin, "max", edge]["arrival_ps"]:
            raise ValueError(f"Reversed interval at {point}, {pin}, {edge}")
        if point in (ZERO, RESTORED):
            near(row["arrival_ps"], base["arrival_ps"], f"Zero delay at {point}, {k}")


def extreme(data, pin, sense):
    choose = min if sense == "min" else max
    return choose((data[pin, sense, edge] for edge in ("rise", "fall")),
                  key=lambda r: r["arrival_ps"])


def interval(data, pin):
    return (floor(extreme(data, pin, "min")["arrival_ps"]),
            ceil(extreme(data, pin, "max")["arrival_ps"]))


def receiver(data, pin, checks, uncertainty):
    """Use each edge's own setup or hold margin before taking the worst bound."""
    lo, hi = interval(data, pin)
    first, last = [], []
    for sense, edge in EDGES:
        k = pin, sense, edge
        check = checks[k]
        arrival = data[k]["arrival_ps"] - float(check["capture_latency_ps"])
        margin = ceil(float(check["margin_ps"])) + uncertainty
        if sense == "min":
            last.append(floor(arrival) - margin)
        else:
            first.append(ceil(arrival) + margin)
    result = dict(early_ps=lo, late_ps=hi, span_ps=hi - lo, min_period_ps=max(first) - min(last))
    for label, sense in (("early", "min"), ("late", "max")):
        winner = extreme(data, pin, sense)
        result.update({f"{label}_via": winner["via"], f"{label}_edge": winner["edge"],
                       f"{label}_path": winner["path"]})
    return result


def summarize(point, data, checks, unchanged, uncertainty):
    mode, d493, d492 = point
    row = dict(mode=mode, d493_ps=d493, d492_ps=d492)
    for bit, pin in RECEIVERS.items():
        result = receiver(data, pin, checks, uncertainty)
        row.update({f"b{bit}_{field}": value for field, value in result.items()})
    intervals = {**unchanged, **{pin: interval(data, pin) for pin in GATES}}
    pin = max(intervals, key=lambda p: intervals[p][1] - intervals[p][0])
    lo, hi = intervals[pin]
    row.update(internal_floor_ps=hi - lo + 20 + uncertainty, limiting_pin=pin,
               limiting_early_ps=lo, limiting_late_ps=hi)
    for pin, (number, *_) in FORKS.items():
        lo, hi = intervals[pin]
        row.update({f"fork{number}_early_ps": lo, f"fork{number}_late_ps": hi,
                    f"fork{number}_span_ps": hi - lo})
    return row


def validate_probes(work, checks, probes):
    expected = {(point, pin, *edge) for point in probes for pin in RECEIVERS.values()
                for edge in EDGES}
    with (work / "checks.tsv").open() as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            point, k = setting(row), key(row)
            expected.remove((point, *k))
            near(row["arrival_ps"], probes[point][k]["arrival_ps"], f"Receiver at {point}, {k}")
            for name in ("capture_latency_ps", "margin_ps"):
                near(row[name], checks[k][name], f"{name} at {point}, {k}")
    if expected:
        raise ValueError(f"Missing receiver checks {expected}")


def wire_rows(reference, raw, restored):
    for sink, driver in SINKS.items():
        for i, (sense, edge) in enumerate(EDGES):
            row = dict(driver=driver, sink=sink, sense=sense, edge=edge)
            for label, data in (("raw", raw), ("restored", restored)):
                for name, pin in (("driver", driver), ("sink", sink)):
                    row[f"{label}_{name}_ps"] = data[pin, sense, edge]["arrival_ps"]
                row[f"{label}_wire_ps"] = row[f"{label}_sink_ps"] - row[f"{label}_driver_ps"]
            row["saved_wire_ps"] = round(reference[sink][i] - reference[driver][i], 3)
            near(row["raw_wire_ps"], row["saved_wire_ps"], f"Extracted wire at {sink}")
            yield row


def save(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def export(work, corner, uncertainty, pins, points):
    checks = check_baseline(work, corner)
    unchanged = {p["name"]: (p["early_ps"], p["late_ps"]) for p in corner["internal"]
                 if p["name"] not in GATES}
    results, probes = [], {}
    with (work / "arrivals.tsv").open() as stream, (work / "paths.csv").open("w") as output:
        reader = samples(stream)
        first, raw = next(reader)
        if first != RAW:
            raise ValueError("Missing unmodified route")
        reference = check_raw(raw, pins)
        writer = csv.DictWriter(output, fieldnames=next(iter(raw.values())).keys(), lineterminator="\n")
        writer.writeheader()
        for expected, (point, data) in zip([*points, RESTORED], reader, strict=True):
            if point != expected:
                raise ValueError(f"Expected {expected}, got {point}")
            check_sample(point, data, raw)
            if point in PROBES or point == RESTORED:
                probes[point] = data
            if point != RESTORED:
                results.append(summarize(point, data, checks, unchanged, uncertainty))
                writer.writerows(data.values())
    validate_probes(work, checks, probes)
    save(work / "wires.csv", list(wire_rows(reference, raw, probes[RESTORED])))
    save(work / "sweep.csv", results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lib", type=Path, default=os.environ.get("SKY130HD"),
                        help="directory containing the csa1 Liberty files")
    args = parser.parse_args()
    if not args.lib:
        parser.error("set SKY130HD or supply --lib")
    lib = args.lib.resolve() / f"{screen.PREFIX}{TT}.lib"
    corner, uncertainty, pins, files = inputs(lib)
    build = LAB / "build"
    build.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="dispersion-saturation-", dir=build))
    points = grid()
    print(f"{len(points)} settings in {work}", flush=True)
    version = run(work, lib, points)
    export(work, corner, uncertainty, pins, points)
    files += [Path(__file__), HERE / "sweep.tcl", PHYSICAL / "scripts/measure.tcl"]
    screen.dump(work / "manifest.json", dict(opensta=version, corner=TT, points=len(points),
                                             sha256={p.name: screen.digest(p) for p in files}))
    print(work / "sweep.csv")


if __name__ == "__main__":
    main()
