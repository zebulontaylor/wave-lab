"""Recover pin arrivals from copies of the archived SKY130 routes."""

import argparse
import csv
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[3]
SKY = HERE.parents[1] / "sky130"
GATES = SKY.parent / "arithmetic/gates"
SCRIPTS = WORKSPACE / "wave-physical/scripts"
sys.path.insert(0, str(SCRIPTS))
import screen


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def copy_checked(source, target, hashes):
    shutil.copyfile(source, target)
    if digest(target) != hashes[source.name]:
        raise ValueError(f"{source} differs from the archived route")


def inventory(netlist):
    """Trace the parity tree across the register cut in OpenROAD's flat Verilog."""
    pins, gates, depths = {}, {}, {}
    parity = "module parity_" in netlist
    registered = "module parity_pipe" in netlist or "module dot4_pipe" in netlist
    for kind, inst, fields in re.findall(
            r"sky130_fd_sc_hd__(\w+) (\w+) \((.*?)\);", netlist, re.S):
        ports = dict(re.findall(r"\.(\w+)\(([^()]+)\)", fields))
        if kind == "dfxtp_1":
            q = ports["Q"]
            if q.startswith(("data_q[", "a_q[", "b_q[")):
                pins[inst + "/Q"] = ("launch_Q", 0, 0, q)
                depths[q] = 0
            elif q.startswith(("partial_q[", "products_q[")):
                level = 3 if parity else ""
                pins[inst + "/D"] = ("cut_D", level, 0, ports["D"])
                pins[inst + "/Q"] = ("cut_Q", level, 1, q)
                depths[q] = 3
            elif q == "result" or q.startswith("sum["):
                level = 6 if parity else ""
                pins[inst + "/D"] = ("output_D", level, int(registered), ports["D"])
                pins[inst + "/Q"] = ("output_Q", level, 2, q)
            else:
                raise ValueError(f"unknown register {inst} driving {q}")
        elif kind in ("xor2_1", "xnor2_1"):
            port = "X" if kind == "xor2_1" else "Y"
            gates[ports[port]] = (inst + "/" + port, ports["A"], ports["B"])

    if parity:
        def depth(net):
            if net not in depths:
                pin, a, b = gates[net]
                level = depth(a) + 1
                if depth(b) + 1 != level:
                    raise ValueError(f"unbalanced parity gate {pin}")
                cycle = int(registered and level > 3)
                pins[pin] = (f"L{level}", level, cycle, net)
                depths[net] = level
            return depths[net]

        for net in gates:
            depth(net)
        for point, level, _, net in pins.values():
            if point.endswith("_D") and depth(net) != level:
                raise ValueError(f"incorrect {point} depth at {net}")
    return pins


def extract(work, top, corner, lib, pins, uncertainty):
    name = corner["name"]
    work.mkdir()
    screen.run(["sta", "-no_init", "-exit", str(SCRIPTS / "measure.tcl")],
               work, "sta.log", TOP=top, NETLIST="../routed.v", LIB=str(lib),
               PARASITICS="../routed.spef", INTERNAL="1")
    if "Warning:" in (work / "sta.log").read_text() or (work / "limits.rpt").stat().st_size:
        raise ValueError(f"{top} {name} has STA warnings or electrical violations")
    screen.check_annotation(work / "parasitics.rpt")
    clocks = {pin[:-1] + "CLK" for pin in pins if pin.endswith("/Q")}
    pulse = screen.check_pulses(work / "pulse.rpt", clocks, uncertainty)
    endpoints = {pin for pin in pins if pin.endswith("/D")}
    paths = work / "paths.tsv"
    if screen.endpoints(paths, endpoints) != corner["endpoints"]:
        raise ValueError(f"{top} {name} differs from the archived endpoint timing")
    internal = work / "internal.tsv"
    if "internal" in corner:
        expected = {pin["name"] for pin in corner["internal"]}
        if screen.internals(internal, expected, 20) != corner["internal"]:
            raise ValueError(f"{top} {name} differs from the archived internal timing")

    # Use the original root-clock frame for all pins. The timing solver
    # separately subtracts capture insertion when checking D setup and hold.
    times = {}
    for line in internal.read_text().splitlines():
        pin, *values = line.split()
        if pin in pins:
            times[pin] = [str(Decimal(value) * 1000) for value in values] + [""]
    with paths.open() as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            pin = row["pin"]
            values = times.setdefault(pin, [""] * 5)
            index = 2 * (row["sense"] == "max") + (row["edge"] == "fall")
            values[index] = row["arrival_ps"]
            if values[4] and values[4] != row["capture_latency_ps"]:
                raise ValueError(f"{pin} has different capture latencies")
            values[4] = row["capture_latency_ps"]
    if times.keys() != pins.keys():
        raise ValueError(f"{top} {name} incomplete pin timing")
    rows = [[top, name, *pins[pin], pin, *times[pin]] for pin in sorted(pins)]
    return rows, pulse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", type=Path, default=WORKSPACE / "wave-physical/build/route")
    parser.add_argument("--lib", type=Path, default=os.environ.get("SKY130HD"))
    args = parser.parse_args()
    if args.lib is None:
        parser.error("supply --lib or set SKY130HD")
    version = subprocess.check_output(["sta", "-version"], text=True).strip()
    if version != "2.7.0":
        parser.error(f"expected OpenSTA 2.7.0, found {version}")
    records = json.loads((SKY / "routed.json").read_text())
    evidence = [SKY / "routed.json", SKY / "pin_checks.json",
                GATES / "parity_edges.json", GATES / "dot4_unbalanced.json"]
    sources = {
        "opensta": version,
        "scripts": {name: digest(SCRIPTS / name)
                    for name in ("measure.tcl", "pulse.py", "screen.py")},
        "evidence": {str(path.relative_to(SKY.parent)): digest(path) for path in evidence},
        "layouts": {},
    }
    rows = []
    with tempfile.TemporaryDirectory(dir=HERE) as folder:
        for pair in records:
            if pair["design"] not in ("parity", "dot4"):
                continue
            for variant in ("pipe", "wave"):
                summary = pair[variant]
                top, hashes = summary["top"], summary["sha256"]
                root = Path(folder) / top
                root.mkdir()
                for file in ("routed.v", "routed.spef"):
                    copy_checked(args.routes / top / file, root / file, hashes)
                netlist = (root / "routed.v").read_text()
                pins = inventory(netlist)
                if sum(pin.endswith("/Q") for pin in pins) != summary["flops"]:
                    raise ValueError(f"{top} incomplete register inventory")
                timing = SKY / f"{top}.json"
                if digest(timing) != hashes["timing.json"]:
                    raise ValueError(f"{top} timing input changed")
                data = json.loads(timing.read_text())
                pulses = {}
                for corner in data["corners"]:
                    name = corner["name"]
                    lib = args.lib.resolve() / (screen.PREFIX + name + ".lib")
                    if digest(lib) != hashes[lib.name]:
                        raise ValueError(f"{lib} does not match the archived library")
                    arrivals, pulses[name] = extract(root / name, top, corner, lib, pins,
                                                     data["uncertainty_ps"])
                    rows.extend(arrivals)
                sources["layouts"][top] = {"sha256": hashes, "pulses": pulses}
        with (HERE / "pins.csv").open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("design", "corner", "point", "depth", "cycle", "net", "pin",
                             "early_rise_ps", "early_fall_ps", "late_rise_ps", "late_fall_ps",
                             "capture_latency_ps"))
            writer.writerows(rows)
        sources["pins_sha256"] = digest(HERE / "pins.csv")
        (HERE / "sources.json").write_text(json.dumps(sources, indent=2) + "\n")


if __name__ == "__main__":
    main()
