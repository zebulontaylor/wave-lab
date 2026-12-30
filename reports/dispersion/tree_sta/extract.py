"""Recover timing and data dependencies from copies of the routed dot products."""

import argparse
from collections import defaultdict
import csv
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from analyze import GATES, HERE, LAB, REPORTS, digest, read, require, timing_file

PHYSICAL = LAB.parent / "wave-physical"
SCRIPTS = PHYSICAL / "scripts"
sys.path.insert(0, str(SCRIPTS))
import screen

TRIALS = {
    "pipe": ("control", "dot4_pipe"),
    "cut": ("cut", "dot4cut_pipe"),
    "original": ("control", "dot4_wave"),
    **{name: (name, "dot4_wave") for name in ("probe", "b1", "b2")},
    "csa": ("csa1", "dot4csa_wave"),
    **{name: (name, "dot4csa_wave") for name in (
        "csa2", "csa3", "csa4", "csa5", "mix1", "mix1_shared", "mix2", "mix3", "mix4")},
    **{name: (name, "dot4compact_wave") for name in (
        "compact1", "compact_greedy", "compact_mix1", "compact_mix2")},
}


def checked(path, hashes):
    require(digest(path) == hashes[path.name], f"changed input {path}")
    return path


def inventory(netlist, mapped):
    """Use mapped port directions to classify cells, routed wires to connect pins."""
    mapped = {i: c for i, c in mapped.items() if c["type"] != "$scopeinfo"}
    cells = {}
    for kind, inst, block in re.findall(
            r"sky130_fd_sc_hd__(\w+) (\w+) \((.*?)\);", netlist, re.S):
        if inst in mapped:
            ports = dict(re.findall(r"\.(\w+)\(([^()]+)\)", block))
            cells[inst] = kind, {p: n.replace(" ", "").lstrip("\\") for p, n in ports.items()}
    require(cells.keys() == mapped.keys(), "missing mapped cell in routed netlist")
    pins, drivers, loads = {}, {}, {}
    for inst, (kind, ports) in cells.items():
        cell = mapped[inst]
        directions = cell["port_directions"]
        require(screen.PREFIX + kind == cell["type"] and ports.keys() == directions.keys(), inst)
        output, = [p for p in ports if directions[p] == "output"]
        pin = f"{inst}/{output}"
        net = ports[output]
        require(net not in drivers, f"multiple drivers of {net}")
        drivers[net] = pin
        if kind == "dfxtp_1":
            if re.fullmatch(r"[ab]\[\d+\]", ports["D"]):
                role, label = "launch_Q", ports["D"]
            elif net.startswith("sum["):
                role, label = "output_Q", net
            else:
                role, label = "cut_Q", ports["D"]
            pins[pin] = [role, label, kind, []]
            if role != "launch_Q":
                d = inst + "/D"
                pins[d] = [role.replace("_Q", "_D"), label, kind, []]
                loads[d] = [("D", ports["D"])]
        else:
            role = "padding" if inst.startswith("wp_delay_") else "logic"
            pins[pin] = [role, "", kind, []]
            loads[pin] = [(p, n) for p, n in ports.items() if p != output]
    for pin, inputs in loads.items():
        inst = pin.split("/")[0]
        pins[pin][-1].extend((f"{inst}/{port}", drivers[net]) for port, net in inputs)
    return pins


def arrivals(path):
    rows = {}
    for line in path.read_text().splitlines():
        pin, *times = line.split()
        require(pin not in rows, f"repeated {pin}")
        rows[pin] = [round(float(ns) * 1000, 3) for ns in times]
    return rows


def measure(work, top, lib, pins, data, summary):
    corner = data["corners"][0]
    name = corner["name"]
    require(name == screen.CORNERS[0], "expected TT first")
    screen.run(["sta", "-no_init", "-exit", str(HERE / "measure.tcl")], work, "sta.log",
               TOP=top, NETLIST="routed.v", LIB=str(lib), PARASITICS="routed.spef",
               INTERNAL="1", MEASURE=str(SCRIPTS / "measure.tcl"))
    require("Warning:" not in (work / "sta.log").read_text()
            and not (work / "limits.rpt").stat().st_size, f"{top} STA warning")
    screen.check_annotation(work / "parasitics.rpt")
    clocks = {p[:-1] + "CLK" for p in pins if p.endswith("/Q")}
    pulse = screen.check_pulses(work / "pulse.rpt", clocks, data["uncertainty_ps"])
    require(pulse == summary["corners"][name]["pulse"], "clock pulse check changed")
    endpoints = {p for p in pins if p.endswith("/D")}
    require(screen.endpoints(work / "paths.tsv", endpoints) == corner["endpoints"],
            f"{top} endpoint check changed")
    if "internal" in corner:
        expected = {p["name"] for p in corner["internal"]}
        require(screen.internals(work / "internal.tsv", expected, 20) == corner["internal"],
                f"{top} internal check changed")
    raw = arrivals(work / "internal.tsv") | arrivals(work / "fanin.tsv")
    with (work / "paths.tsv").open() as stream:
        clocks = {r["pin"]: round(float(r["capture_latency_ps"]), 3)
                  for r in csv.DictReader(stream, delimiter="\t")}
    paths = defaultdict(list)
    for line in (work / "witnesses.tsv").read_text().splitlines():
        d, sense, pin, time = line.split()
        paths[d, sense].append([pin, round(float(time) * 1000, 3)])
    for pin, record in pins.items():
        record[3] = [(load, driver, raw[load]) for load, driver in record[3]]
        record.append(raw[pin])
        if pin in endpoints:
            record.append(clocks[pin])
            record.extend(paths[pin, sense] for sense in ("min", "max"))
    return pins


def archive(path, data):
    raw = json.dumps(data, separators=(",", ":")).encode()
    path.write_bytes(gzip.compress(raw, mtime=0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=Path, default=PHYSICAL / "build/trials")
    parser.add_argument("--lib", type=Path, default=os.environ.get("SKY130HD"))
    args = parser.parse_args()
    if args.lib is None:
        parser.error("supply --lib or set SKY130HD")
    version = subprocess.check_output(["sta", "-version"], text=True).strip()
    require(version == "2.7.0", f"expected OpenSTA 2.7.0, found {version}")
    original = read(REPORTS / "arithmetic/results.json")["layouts"]
    layouts, snapshot, extra = {}, {}, {}
    with tempfile.TemporaryDirectory(prefix="dispersion-tree-sta.", dir=LAB / "build") as root:
        for design, (trial, top) in TRIALS.items():
            folder = args.trials / trial
            route = folder / "route" / top
            record = read(route / "trial.json")
            hashes = record["sha256"]
            summary = read(route / "summary.json")
            require(record["bits"][:2] == [32, 10] and record["core_um"] == 130, design)
            require(not any(c["slew_or_cap_violations"] for c in summary["corners"].values()), design)
            if design in original:
                require(hashes == original[design]["sha256"], f"archive differs for {design}")
            data = read(checked(route / "timing.json", hashes))
            path = timing_file(design)
            if path is None:
                extra[design] = data
            else:
                require(read(path) == data and digest(path) == hashes["timing.json"], design)
            proof = read(checked(route / "equivalence.json", hashes))
            require(proof["equivalent"] and proof["routed"] and
                    proof["edited_sha256"] == hashes["routed.v"] and
                    proof["base_sha256"] == hashes["mapped.v"], f"unproved route {design}")
            mapped = read(checked(folder / top / "mapped.json", hashes))["modules"][top]["cells"]
            require(digest(folder / top / "mapped.v") == hashes["mapped.v"], design)
            work = Path(root) / design
            work.mkdir()
            for name in ("routed.v", "routed.spef"):
                shutil.copyfile(route / name, work / name)
                checked(work / name, hashes)
            libs = [checked(args.lib.resolve() / (screen.PREFIX + corner + ".lib"), hashes)
                    for corner in screen.CORNERS]
            pins = inventory((work / "routed.v").read_text(), mapped)
            snapshot[design] = measure(work, top, libs[0], pins, data, summary)
            layouts[design] = dict(trial=trial, top=top, bits=record["bits"],
                                   area_um2=record["area_um2"], delay_cells=record["delay_cells"],
                                   windows=record["windows"], sha256=hashes,
                                   pulses={k: c["pulse"] for k, c in summary["corners"].items()})
            print(design, len(pins), "pins")
    archive(HERE / "pins.json.gz", snapshot)
    archive(HERE / "timing.json.gz", extra)
    scripts = (HERE / "measure.tcl", HERE / "extract.py", SCRIPTS / "measure.tcl",
               SCRIPTS / "pulse.py", SCRIPTS / "screen.py")
    sources = dict(opensta=version, layouts=layouts,
                   scripts={str(p.relative_to(LAB.parent)): digest(p) for p in scripts},
                   gates={name: digest(REPORTS / "arithmetic/gates" / f"{name}.json") for name in GATES},
                   snapshots={name: digest(HERE / name) for name in ("pins.json.gz", "timing.json.gz")})
    (HERE / "sources.json").write_text(json.dumps(sources, indent=2) + "\n")


if __name__ == "__main__":
    main()
