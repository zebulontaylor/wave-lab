"""Prepare the matched fast24 PE cuts and replay their pulse traces."""

import argparse
from collections import defaultdict
import csv
import fcntl
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile

import analyze
from analyze import ARCHIVE, HERE, PE, PERIOD, require
from transient import PHYSICAL, crossings

from int8 import transient as kernel
from surfing.single_rail import generic_transient, generic_vectors, map as mapper, spice
from surfing.wires.report import digest

LAB = HERE.parents[2]
BUILD = LAB / "build"
SOURCE = PHYSICAL / "build/int8_fast24"
ROUTE = SOURCE / "route/surf"
CANDIDATE = SOURCE / "mul/physical/attempt_0"
CONTROL = SOURCE / "transient"
# The HD transistor reference uses the zero-bias junction estimate.
DIODE_FF = 0.68


def read(path):
    return json.loads(path.read_text())


def write(path, contents):
    path.write_text(json.dumps(contents, indent=2, allow_nan=False) + "\n")


def inputs():
    """Use the translated PE3 models without fetching or regenerating them."""
    require(digest(ARCHIVE) == analyze.ARCHIVE_SHA256, "changed archive")
    with tarfile.open(ARCHIVE) as archive:
        meta = json.load(archive.extractfile("surf/transient/meta.json"))
        result = json.load(archive.extractfile("surf/transient/results.json"))
    require(digest(CONTROL / "meta.json") == result["meta_sha256"], "PE3 metadata")
    liberty = Path(os.environ.get("SKY130HD", kernel.OPENROAD / "test/sky130hd")) / mapper.TT
    paths = [ROUTE / n for n in ("mapped.json", "routed.v", "routed.spef", "cells.tsv", "pulses.json")]
    paths.extend((CANDIDATE / "design.json", liberty, CANDIDATE / "route/pulse_relay.spice"))
    for path in paths:
        require(digest(path) == meta["route_sha256"][path.name], str(path))
    for name, sha in meta["sha256"].items():
        require(digest(CONTROL / name) == sha, name)
    ports = {}
    for name in ("hd.spice", "pulse_relay.spice"):
        for line in (CONTROL / name).read_text().splitlines():
            if line.startswith(".subckt "):
                _, cell, *pins = line.split()
                ports[cell] = pins
    return meta, liberty, ports


def terminals(design, pe):
    """Extend the last-PE cut with the forwarding DFF at each operand tap."""
    prefix = f"pe{pe}_"
    top = read(ROUTE / "mapped.json")["modules"]["int8_array"]
    cells = {name: (kind.removeprefix(mapper.PREFIX), float(area))
             for name, kind, area in map(str.split, (ROUTE / "cells.tsv").read_text().splitlines())}
    expected = {prefix + c["name"]: c["type"] for c in design["cells"]}
    require(expected == {n: k for n, (k, _) in cells.items() if n.startswith(prefix)}, prefix)
    nets, aliases, bits = defaultdict(dict), {}, {}
    for cell in design["cells"]:
        name = cell["name"]
        for pin, net in cell["pins"].items():
            bit, = top["cells"][prefix + name]["connections"][pin]
            require(bits.setdefault(bit, net) == net, f"shorted net at {name}:{pin}")
            key = f"{name}:{pin}"
            aliases[key] = prefix + key
            nets[net][prefix + key] = "output" if pin == mapper.output_pin(cell["type"]) else "input"
    receivers = {}
    for name, cell in top["cells"].items():
        if name.startswith(prefix):
            continue
        for pin, (bit,) in cell["connections"].items():
            if bit not in bits:
                continue
            net = bits[bit]
            kind = cells[name][0]
            require(kind.startswith("dfxtp_"), f"{name}:{pin} at {net}")
            if pin == "Q" and net in design["inputs"]:
                label, role = net, "output"
            elif pin == "D" and net in design["outputs"] + design["inputs"]:
                label = net if net in design["outputs"] else "forward_" + net
                role = "input"
                receivers[label] = kind
            else:
                raise ValueError(f"unexpected cut at {name}:{pin}")
            require(label not in aliases, f"duplicate terminal for {label}")
            aliases[label] = f"{name}:{pin}"
            nets[net][aliases[label]] = role
    for port in design["phases"] + design["evaluates"]:
        aliases[port] = port.replace("phase", "fast") + f"_{pe}"
        nets[port][aliases[port]] = "output"
    # Antenna repairs occur after mapping. Recover their exact tap from routed
    # Verilog, then let the SPEF reader check the complete pin inventory.
    verilog = (ROUTE / "routed.v").read_text()
    wires = {}
    for cell, fields in re.findall(r"(?:sky130_fd_sc_hd__\w+|pulse_relay) (\w+) \((.*?)\);",
                                   verilog, re.S):
        for pin, wire in re.findall(r"\.(\w+)\(([^()]+)\)", fields):
            wires[f"{cell}:{pin}"] = wire
    selected = {}
    for name, pins in nets.items():
        for pin in pins:
            wire = wires[pin] if ":" in pin else re.sub(r"_(\d+)$", r"[\1]", pin)
            require(selected.setdefault(wire, name) == name, wire)
    diodes = {}
    for pin, wire in wires.items():
        if pin.endswith(":DIODE") and wire in selected:
            label = pin.split(":")[0].lower()
            net = selected[wire]
            require(cells[pin.split(":")[0]][0] == "diode_2", pin)
            nets[net][pin] = "input"
            aliases[label] = pin
            diodes[label] = net
    require(len(bits) == len(nets) and len(aliases) == sum(map(len, nets.values())), prefix)
    require(set(receivers) == set(design["outputs"]) | {
        f"forward_i{i}" for i in range(16) if (i < 8 and pe % 2 == 0) or (i >= 8 and pe < 2)
    }, f"missing receiver at {prefix}")
    return nets, aliases, receivers, diodes


def check_meta(meta, cells=None):
    """Restore the omitted area in memory for already-staged decks."""
    if cells is None:
        cells = (ROUTE / "cells.tsv").read_bytes()
    require(sha256(cells).hexdigest() == meta["route_sha256"]["cells.tsv"], "changed cell table")
    prefix = f"pe{meta['pe']}_"
    area = math.fsum(float(line.split()[2]) for line in cells.decode().splitlines()
                     if line.startswith(prefix))
    require(area > 0 and math.isclose(meta.setdefault("area_um2", area), area, abs_tol=1e-8),
            "wrong PE area")
    generic_transient.inventory(meta)


def prepare_pe(root, pe, control, liberty, ports):
    """Keep the original scalar waveform, eight signed pairs and fixed read."""
    folder = root / f"pe{pe}"
    folder.mkdir()
    design = read(CANDIDATE / "design.json")
    plan = read(ROUTE / "pulses.json")
    nets, aliases, receivers, diodes = terminals(design, pe)
    loads = kernel.receiver_loads(liberty, receivers)
    (names, wires, stats), wire_ff = kernel.wiring((ROUTE / "routed.spef").read_text(), nets, aliases)
    relays = {r["name"]: r for r in plan["stages"][1]["relays"]}
    for cell in design["cells"]:
        port = cell["pins"].get("X")
        if port in design["outputs"]:
            row = relays[f"pe{pe}_" + cell["name"]]
            # OpenSTA uses the TT diode input capacitance. The SPICE deck
            # uses the HD reference's fixed zero-bias junction load.
            total = wire_ff[port] + loads[port] + 0.893 * list(diodes.values()).count(port)
            require(row["capture"]["pin"] == aliases[port].replace(":", "/") and
                    abs(total - row["x_load_ff"]) < .0001, port)
    words = [(a & 255) | (b & 255) << 8 for a, b in kernel.PAIRS]
    products = [a * b & 65535 for a, b in kernel.PAIRS]
    bits = generic_vectors.expected(design, words)
    require(generic_vectors.pack(design, bits) == products, "incorrect signed products")
    require(words == control["words"] and products == control["expected_words"], "changed operands")
    text, meta = spice.deck(design, plan["scalar_schedule"], words, ports, names, wires, bits, "tt", 5)
    for i, port in enumerate(design["outputs"]):
        label = f"Cout{i} {port} 0 "
        require(text.count(label + "6f\n") == 1, port)
        text = text.replace(label + "6f\n", f"{label}{loads[port]:g}f\n")
    forwards = {p: load for p, load in loads.items() if p.startswith("forward_")}
    wires = "".join(f"Cdiode{i} {name} 0 {DIODE_FF}f\n" for i, name in enumerate(sorted(diodes)))
    text = text.replace(".save i(vdd)", "".join(
        f"Cforward{i} {name} 0 {load:g}f\n" for i, (name, load) in enumerate(sorted(forwards.items()))
    ) + wires + ".save i(vdd)")
    for name in ("models.spice", "hd.spice", "pulse_relay.spice"):
        shutil.copyfile(CONTROL / name, folder / name)
    deck = folder / "run.sp"
    deck.write_text(text)
    if pe == 3:
        require(digest(deck) == control["sha256"]["run.sp"], "PE3 deck differs from the archived run")
    meta.update(pe=pe, input_ports=design["inputs"], output_ports=design["outputs"],
                output_load_ff={p: loads[p] for p in design["outputs"]}, forward_load_ff=forwards,
                relay_counts=control["relay_counts"], expected_words=products,
                scalar_launch_ps=plan["scalar_launch_ps"], read_ps=plan["scalar_read_ps"],
                boundary={key: pin for key, pin in aliases.items() if ":" not in key},
                diodes=diodes, diode_ff=DIODE_FF,
                interconnect=stats, schedule=plan["scalar_schedule"], route_sha256=control["route_sha256"],
                sha256={p.name: digest(p) for p in folder.iterdir()})
    check_meta(meta)
    write(folder / "meta.json", meta)
    return meta


def prepare():
    control, liberty, ports = inputs()
    root = Path(tempfile.mkdtemp(prefix="dispersion-int8-", dir=BUILD))
    print(root, flush=True)
    for pe in reversed(PE):
        meta = prepare_pe(root, pe, control, liberty, ports)
        print(f"PE{pe}", len(meta["forward_load_ff"]), "forwarding loads", meta["interconnect"])
    write(root / "manifest.json", {f"pe{i}": digest(root / f"pe{i}/meta.json") for i in PE})
    return root


def verified(root, pe):
    folder = root / f"pe{pe}"
    require(digest(folder / "meta.json") == read(root / "manifest.json")[f"pe{pe}"], folder)
    meta = read(folder / "meta.json")
    require(meta["pe"] == pe and meta["period_ps"] == PERIOD, folder)
    for name, sha in meta["sha256"].items():
        require(digest(folder / name) == sha, name)
    check_meta(meta)
    return folder, meta


def execute(root, pe):
    """Run only an explicitly requested cut. Leave completed or failed runs intact."""
    folder, meta = verified(root, pe)
    require(pe != 3, "PE3 uses the archived trace")
    if (folder / "results.json").exists():
        print(f"PE{pe} already measured", flush=True)
        return
    log = folder / "run.log"
    raw = folder / "trace.raw"
    if raw.exists() or log.exists():
        text = log.read_text()
        require(raw.is_file() and re.search(r"ngspice-\S+ done\s*$", text)
                and not re.search(r"error|warning|aborted", text, re.I), f"incomplete run in {folder}")
        print(f"PE{pe} reusing completed transient", flush=True)
    else:
        print(f"PE{pe} running", flush=True)
        spice.run.simulate(folder)
    result = generic_transient.measure(meta, raw, meta["read_ps"])
    result.update(pe=pe, meta_sha256=digest(folder / "meta.json"), pairs=kernel.PAIRS)
    write(folder / "results.json", result)
    print(f"PE{pe}", result["verdict"], result["errors"], "read margin", result["margin_ps"], flush=True)
    require(result["passed"], f"see {folder / 'results.json'}")


def measured(root, pe, digital):
    folder, meta = verified(root, pe)
    if pe == 3:
        with tarfile.open(ARCHIVE) as archive:
            result = json.load(archive.extractfile("surf/transient/results.json"))
        require(meta["sha256"]["run.sp"] == digest(CONTROL / "run.sp"), "PE3 control")
        folder = CONTROL
    else:
        result = read(folder / "results.json")
    require(result["meta_sha256"] == digest(folder / "meta.json") and result["passed"] and
            result["observed_words"] == meta["expected_words"], f"PE{pe} invalid results")
    require(math.isclose(result["area_um2"], meta["area_um2"], abs_tol=1e-8), "wrong PE area")
    events = list(crossings(folder, meta, result, digital))
    require(len(events) == 128, f"PE{pe} missing highs")
    return events


def by_stage(rows):
    """Compare each PE and the full array on the same active data subset."""
    measured_pes = sorted({r["pe"] for r in rows})
    groups = [*measured_pes, "all"] if measured_pes == list(PE) else measured_pes
    for pe in groups:
        for stage in (0, 1):
            selected = [r for r in rows if pe in (r["pe"], "all") and r["stage"] == stage]
            if not selected:
                continue
            for launch in ("all", *sorted({r["launch"] for r in selected})):
                group = [r for r in selected if launch in ("all", r["launch"])]
                record = dict(pe=pe, stage=stage, launch=launch, highs=len(group),
                              pins=len({r["relay"] for r in group}))
                for field in ("e50", "x50", "x90", "width50", "e_to_x50", "receiver50",
                              "sdf_e", "sdf_x", "sdf_e_to_x"):
                    values = [r[field + "_ps"] for r in group if r[field + "_ps"] is not None]
                    record[field + "_min_ps"] = min(values) if values else None
                    record[field + "_max_ps"] = max(values) if values else None
                    record[field + "_span_ps"] = round(max(values) - min(values), 3) if values else None
                record["latest_vs_ready_ps"] = max(round(r["x90_ps"] - r["model_ready_ps"], 3)
                                                   for r in group)
                yield record


def analyze_cuts(root):
    digital = {r["relay"]: r for r in analyze.build()["relays.csv"]}
    events = []
    for pe in PE:
        if pe == 3 or (root / f"pe{pe}/results.json").exists():
            events.extend(measured(root, pe, digital))
    critical = [r for r in events if r["relay"] == "pe1_l1_19"]
    if critical:
        require([r["launch"] for r in critical] == [3, 4, 6], "missing bit-1 pulses")
        for row in critical:
            print("pe1_l1_19", "launch", row["launch"], "E→X", row["e_to_x50_ps"], "ps",
                  "SDF", row["sdf_e_to_x_ps"], "ps")
    summary = list(by_stage(events))
    for name, rows in (("array_pulses.csv", events), ("array_summary.csv", summary)):
        with (root / name).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    for row in summary:
        if row["launch"] == "all":
            print("PE", row["pe"], "bank", row["stage"], "highs", row["highs"],
                  "X50 span", row["x50_span_ps"], "ps", "X90 span", row["x90_span_ps"], "ps",
                  "SDF", row["sdf_x_span_ps"], "ps")
    return events, summary


def record(root):
    """Publish the verified crossings and compact per-cut evidence for offline replay."""
    events, _ = analyze_cuts(root)
    require(len(events) == 512, "expected all four verified cuts")
    cuts = []
    for pe in PE:
        folder = CONTROL if pe == 3 else root / f"pe{pe}"
        meta = read(folder / "meta.json")
        result = read(folder / "results.json")
        log = (folder / "run.log").read_text()
        version, = re.findall(r"^(ngspice-\S+) done$", log, re.M)
        require(result["passed"] and not result["errors"] and not result["diagnostics"], folder)
        require(result["meta_sha256"] == digest(folder / "meta.json"), folder)
        require(meta["period_ps"] == PERIOD and result["read_ps"] == meta["read_ps"], folder)
        cuts.append(dict(pe=pe, simulator=version, deck_sha256=meta["sha256"]["run.sp"],
                         meta_sha256=result["meta_sha256"], samples_sha256=result["samples_sha256"],
                         results_sha256=digest(folder / "results.json"), log_sha256=digest(folder / "run.log"),
                         samples=result["samples"], products=result["observed_words"],
                         read_margin_ps=result["margin_ps"], forward_loads=len(meta.get("forward_load_ff", {})),
                         diodes=meta.get("diodes", {})))
    files = ("array_pulses.csv", "array_summary.csv")
    for name in files:
        shutil.copyfile(root / name, HERE / name)
    evidence = dict(period_ps=PERIOD, read_ps=meta["read_ps"], scalar_launch_ps=meta["scalar_launch_ps"],
                    operands=kernel.PAIRS, route_sha256=meta["route_sha256"], cuts=cuts,
                    csv_sha256={name: digest(HERE / name) for name in files})
    write(HERE / "array_evidence.json", evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "check", "run", "analyze", "record"))
    parser.add_argument("root", nargs="?", type=Path)
    parser.add_argument("--pe", type=int, choices=(0, 1, 2), action="append")
    args = parser.parse_args()
    require(args.action == "run" or args.pe is None, "--pe applies only to run")
    if args.action == "prepare":
        require(args.root is None, "prepare uses a fresh directory")
        prepare()
        return
    require(args.root is not None, "supply the directory printed by prepare")
    root = args.root.resolve()
    require(root.parent == BUILD.resolve() and root.name.startswith("dispersion-int8-"),
            f"expected an isolated build under {BUILD}")
    for pe in PE:
        verified(root, pe)
    if args.action == "check":
        print("All decks and model hashes verified")
        return
    with (root / "batch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "record":
            record(root)
            return
        if args.action == "run":
            for pe in args.pe or [1, 2, 0]:
                execute(root, pe)
        analyze_cuts(root)


if __name__ == "__main__":
    main()
