#!/usr/bin/env python3
"""Prove and place a fixed suite without starting a router or circuit simulator."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from time import monotonic

if __package__:
    from .cases import freeze, suite
else:
    from cases import freeze, suite

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
EDA = LAB.parent / "wave-eda"
PHYSICAL = LAB.parent / "wave-physical"
sys.path.insert(0, str(PHYSICAL))

from surfing.compile_rc.model import Scorer, summary
from surfing.compile_route.place import read
from surfing.wires.build import SITE


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def write(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def measure(log, cwd, arguments):
    """Use a fresh process for each peak. wait4 includes its reaped children on Linux."""
    start = monotonic()
    with log.open("x") as stream, subprocess.Popen(
        [sys.executable, "-B", *arguments], cwd=cwd, stdout=stream, stderr=subprocess.STDOUT
    ) as proc:
        _, status, usage = os.wait4(proc.pid, 0)
        proc.returncode = os.waitstatus_to_exitcode(status)
    return dict(exit=proc.returncode, wall_s=round(monotonic()-start, 4),
                cpu_s=round(usage.ru_utime + usage.ru_stime, 4),
                peak_mib=round(usage.ru_maxrss/(2**20 if sys.platform == "darwin" else 1024), 2))


def logic(case, path):
    graph = load(path)
    if (graph["name"] != case.top or
            (len(graph["inputs"]), len(graph["outputs"])) != case.widths):
        raise ValueError("wrong region or port widths")
    counts = Counter(n["op"] for n in graph["nodes"])
    widths = Counter(n["level"] for n in graph["nodes"])
    selection = load(path.parent / "selection.json")
    canonical = json.dumps(graph, sort_keys=True, separators=(",", ":")).encode()
    if sha256(canonical).hexdigest() != selection["graph_sha256"] or selection["proof"] == "failed":
        raise ValueError("selection report does not cover the proved graph")
    return dict(selected=selection["selected"], proof=selection["proof"], score=selection["score"],
                levels=graph["depth"], peak_level=max(widths.values()), cells=len(graph["nodes"]),
                relays=counts["sbuf"], counts=counts, graph_sha256=digest(path))


def placement(path, data):
    layout = read(path)
    report = load(path / "preflight.json")
    if (layout.graph["lower_sha256"] != data["graph_sha256"]
            or report["depth"] != data["levels"] or report["met2_edge_conflicts"]
            or any(report["counts"][k] != v for k, v in data["counts"].items())):
        raise ValueError("placement differs from proved graph or fails the metal-2 check")
    scorer = Scorer(layout)
    wires = scorer.rows()
    pairs = scorer.groups["pairs"]
    rc = summary(wires, pairs)
    if rc["sinks"] != report["sink_pins"] or rc["nets"] != sum(report["nets"].values()):
        raise ValueError("incomplete wire model")
    relay = data["relays"] * report["widths"].get("sbuf", 0) * SITE
    data_peak = max(wires[rail]["cap_ff"] for pair in pairs.items() for rail in pair)
    return dict(relay_um2=round(relay, 4), cell_um2=report["cell_area_um2"],
                row_um2=report["placed_core_area_um2"], utilization=report["utilization"],
                physical_cells=report["physical_cells"], spines=report["spines"],
                peak_data_span_um=report["hpwl_um"]["data"]["maximum"],
                peak_data_ff=round(data_peak, 4),
                wire_estimate={k: round(rc[k], 4) for k in ("peak_ff", "max_res_ohm", "max_pair_delta_ff")},
                placement_sha256=report["sha256"]["placement.tcl"])


def benchmark(case, directory, options, map_only, place_options):
    directory.mkdir()
    for name, body in case.files().items():
        (directory / name).write_text(body)
    row = dict(case=case.name, launch=case.widths[0], capture=case.widths[1])
    folder = directory / "logic"
    graph = folder / (case.top + ".json")
    placed = directory / "placed"
    commands = [
        ("map", EDA, ["-m", "surfing.lower", directory / "region.json", directory / "region.sv",
                      *options, "--out", folder, "--report", folder / "selection.json"]),
        ("place", PHYSICAL, ["-m", "surfing.compile_route", graph, directory / "train.hex",
                            placed, "--inputs-only", *place_options]),
    ]
    for stage, cwd, argv in commands[:1 if map_only else 2]:
        log = directory / f"{stage}.log"
        try:
            row[stage] = measure(log, cwd, argv)
            if row[stage]["exit"]:
                message = log.read_text(errors="replace").strip().splitlines()
                raise ValueError(message[-1] if message else f"exit {row[stage]['exit']}")
            if stage == "map":
                row.update(logic(case, graph))
            else:
                row.update(placement(placed, row))
        except (KeyError, ValueError, OSError, RuntimeError) as exc:
            return dict(row, status=stage + " failed", error=str(exc).replace(str(directory), "."))
    return dict(row, status="proved" if map_only else "placed")


def table(rows):
    yield "| Case | I/O | Levels | Cells | Relays | Relay µm² | Cell µm² | Occupied | C (fF) | R (Ω) | Map s | Place s | MiB | Result |"
    yield "|" + "---|" * 14
    for row in rows:
        metrics = row.get("wire_estimate", {})
        values = [row["case"], f"{row['launch']}/{row['capture']}", row.get("levels", "–"),
                  row.get("cells", "–"), row.get("relays", "–")]
        for name, fmt in (("relay_um2", ".1f"), ("cell_um2", ".1f"), ("utilization", ".1%")):
            values.append(format(row[name], fmt) if name in row else "–")
        values.extend(format(metrics[k], ".1f") if k in metrics else "–"
                      for k in ("peak_ff", "max_res_ohm"))
        values.extend(format(row[stage]["wall_s"], ".2f") if stage in row else "–"
                      for stage in ("map", "place"))
        peaks = [row[stage]["peak_mib"] for stage in ("map", "place") if stage in row]
        values.extend([format(max(peaks), ".0f") if peaks else "–", row["status"]])
        yield "| " + " | ".join(map(str, values)) + " |"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new build directory")
    parser.add_argument("--map-only", action="store_true")
    parser.add_argument("--mapper", choices=["generic", "arithmetic", "prefix", "auto"], default="generic")
    parser.add_argument("--scheduler", choices=["balanced", "relay", "auto"], default="balanced")
    parser.add_argument("--optimize", action="store_true")
    parser.add_argument("--optimize-placement", action="store_true")
    args = parser.parse_args()
    cases = list(suite())
    if freeze(cases) != load(HERE/"suite.json"):
        parser.error("generated suite differs from suite.json")
    options = ["--mapper", args.mapper, "--scheduler", args.scheduler]
    if args.optimize:
        options.append("--optimize")
    place_options = ["--optimize"] if args.optimize_placement else []
    out = args.out.absolute()
    out.mkdir(parents=True)
    versions = dict(python=platform.python_version())
    for tool, flag in (("yosys", "-V"), ("g++", "--version")):
        versions[tool] = subprocess.check_output([tool, flag], text=True).splitlines()[0]
    rows = []
    report = dict(suite_sha256=digest(HERE/"suite.json"), versions=versions, options=options,
                  place_options=place_options, map_only=args.map_only, rows=rows)
    for case in cases:
        row = benchmark(case, out / case.name, options, args.map_only, place_options)
        rows.append(row)
        print(case.name, row["status"], row.get("error", ""), flush=True)
        write(out / "results.json", report)
    (out / "table.md").write_text("\n".join(table(rows)) + "\n")
    return int(any("error" in row for row in rows))


if __name__ == "__main__":
    sys.exit(main())
