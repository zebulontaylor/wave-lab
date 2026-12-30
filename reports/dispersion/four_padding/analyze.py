"""Measure driver-to-D delays using the annotated TT maximum for each arc."""

import csv
from decimal import Decimal
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import re

import numpy as np

HERE = Path(__file__).resolve().parent
PHYS = HERE.parents[3] / "wave-physical"
CONFIG = {"direct": ("fw4_direct", 1500), "hybrid": ("fw4_mid21", 1500), "registered": ("pipe4", 1780)}


def require(valid, message):
    if not valid:
        raise ValueError(message)


def maximum(triple):
    _, _, ns = triple.split(":")
    fs = Decimal(ns) * 1_000_000
    require(0 <= fs == int(fs), f"invalid maximum {ns}")
    return int(fs)


def delays(style, netlist, sdf, models):
    require("(TIMESCALE 1ns)" in sdf, "expected SDF ns")
    cells, outputs, captures = {}, {}, {}
    for kind, inst, block in re.findall(r"sky130_fd_sc_hd__(\w+) (\w+) \((.*?)\);", netlist, re.S):
        ports = dict(re.findall(r"\.(\w+)\(([^()]+)\)", block))
        cells[inst] = kind, ports
        for p in ports.keys() & {"Q", "X", "Y"}:
            outputs[ports[p]] = inst, p
        if ports.get("Q", "").startswith("sums["):
            captures[int(ports["Q"][5:-1])] = inst
    require(captures.keys() == set(range(40)), "incomplete result bank")
    buffers = {name for name, body in re.findall(r"module sky130_fd_sc_hd__(\w+)(.*?)endmodule", models, re.S)
               if "assign X = (A);" in body}
    arcs = {}
    for line in sdf.splitlines():
        if line.startswith("  (INSTANCE "):
            name = line.strip()[10:-1]
        if line.startswith("    (INTERCONNECT ") or line.startswith("    (IOPATH A X "):
            kind, a, b, r, f = line.strip()[1:-1].split()
            if kind == "IOPATH":
                a, b = name + "/" + a, name + "/" + b
            require((a, b) not in arcs, f"duplicate arc at {a} to {b}")
            arcs[a, b] = (maximum(r[1:-1]), maximum(f[1:-1]))
    for index in range(40):
        inst = captures[index]
        pin = inst + "/D"
        net, load = cells[inst][1]["D"], pin
        wires, pads = [], []
        while True:
            src, port = outputs[net]
            driver = src + "/" + port
            wires.append(arcs[driver, load])
            if not src.startswith("wp_delay_"):
                break
            kind, ports = cells[src]
            require(kind in buffers and port == "X" and ports.keys() == {"A", "X"}, src)
            net, load = ports["A"], src + "/A"
            pads.append(arcs[load, driver])
        rise, fall = map(sum, zip(*wires, *pads))
        wr, wf = map(sum, zip(*wires))
        yield dict(style=style, design=CONFIG[style][0], dot=f"{index//10:02b}", bit=index%10,
                   index=index, driver=driver, pin=pin, delay_cells=len(pads), rise_fs=rise,
                   fall_fs=fall, wire_rise_fs=wr, wire_fall_fs=wf)


def as_csv(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def build():
    meta = json.loads((HERE / "sources.json").read_text())
    raw = (HERE / "sdf.json.gz").read_bytes()
    require(sha256(raw).hexdigest() == meta["archive_sha256"], "changed SDF archive")
    payloads = json.loads(gzip.decompress(raw))
    levels = HERE.parent / "four_levels"
    routes = json.loads(gzip.decompress((levels / "routes.json.gz").read_bytes()))
    with (levels / "pins.csv").open() as stream:
        reference = {(r["design"], r["pin"]): r for r in csv.DictReader(stream)}
    rows = []
    for style, (design, _) in CONFIG.items():
        text = routes[design]["routed.v"]
        payload = payloads[style]
        for run in meta["runs"]:
            if run["style"] == style:
                for name, contents in {"routed.v": text, **payload}.items():
                    require(sha256(contents.encode()).hexdigest() == run["files"][name],
                            f"changed {design} {name}")
        rows.extend(delays(style, text, payload["tt.sdf"], payload["cells.v"]))
    for row in rows:
        pin = reference[row["design"], row["pin"]]
        require((row["driver"], row["delay_cells"]) == (pin["driver"], int(pin["delay_cells"])),
                f"changed branch at {row['pin']}")
    return rows


def verify(rows):
    """Reconstruct signed probe timestamps from D traces, then compare with VCS fingerprints."""
    meta = json.loads((HERE / "sources.json").read_text())
    raw = (HERE / "matches.csv").read_bytes()
    require(sha256(raw).hexdigest() == meta["matches_sha256"], "changed probe results")
    matches = list(csv.DictReader(io.StringIO(raw.decode())))
    lookup = {(r["style"], r["source"], int(r["index"])): r for r in matches}
    require(len(lookup) == len(matches) == 480, "missing or repeated pin")
    positions = HERE.parent / "four_positions"
    reports = json.loads((positions / "sources.json").read_text())
    cases = {c["run"]: c for c in reports["cases"]}
    with np.load(positions / "traces.npz") as data:
        for run in meta["runs"]:
            style, source = run["style"], f"{run['source']:02b}"
            case = cases[run["run"]]
            require(case["returncode"] == run["status"] and case["q_captures"] == 400000
                    and case["sdf"] == run["files"]["tt.sdf"]
                    and all(run["files"][k] == v for k, v in case["files"].items()),
                    "different gate evidence")
            prefix = f"{run['stream']}_{style}_{source}"
            counts = data[prefix + "_count"].reshape(9999, 40)
            last = data[prefix + "_last_fs"].reshape(9999, 40)
            origin = 50_001_000 + np.arange(1, 10000, dtype="<i8") * CONFIG[style][1] * 1000
            for row in rows:
                if row["style"] != style:
                    continue
                i = row["index"]
                ref = lookup[style, source, i]
                n = counts[:, i]
                # Launch 0 is all zeros. Each D event reverses the current bit.
                changed = n % 2 != 0
                high = np.cumsum(n) % 2 != 0
                delay = np.where(high, row["rise_fs"], row["fall_fs"])
                time = origin + last[:, i] - delay
                signed = np.where(changed, np.where(high, time, -time), 0).astype("<i8")
                require(sha256(signed.tobytes()).hexdigest() == ref["changed_probe_sha256"],
                        f"probe time or polarity mismatch at {prefix} {row['pin']}")
                require(int(ref["rises"]) == np.count_nonzero(signed > 0)
                        and int(ref["falls"]) == np.count_nonzero(signed < 0)
                        and int(ref["unchanged_with_activity"]) == np.count_nonzero((n > 0) & ~changed)
                        and int(ref["d_events"]) == 1 + int(n.sum())
                        and int(ref["probes"]) == int(ref["d_events"]) + int(ref["unmatched_probes"])
                        and ref["timing_pass"] == str(case["passed"]), "changed trace statistics")
    return matches


if __name__ == "__main__":
    table = build()
    matches = verify(table)
    (HERE / "delays.csv").write_text(as_csv(table))
    print(len(table), "branches,", sum(int(r["rises"]) + int(r["falls"]) for r in matches),
          "final transitions matched")
