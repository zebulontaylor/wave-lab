"""Compare the saved carry-save routes and recompute their capture windows."""

import argparse
from collections import Counter
import csv
import gzip
from hashlib import sha256
import io
import json
from math import ceil, floor, isclose
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[3]
sys.path.insert(0, str(WORKSPACE / "wave-eda"))
from timing.window import solve

ARCHIVE = HERE / "routes.json.gz"
UNPADDED = ("csa1", "control", "group", "sym", "group_sym", "mux", "group_mux")
BASES = {"csa2": "csa1", "csa3": "csa1", "csa4": "csa1", "csa5": "csa1",
         "group_mux_tt": "group_mux", "group_sym_tt": "group_sym", "mux_tt": "mux",
         "sym_tt": "sym", "group_tt": "group", "group_mux_mix": "group_mux",
         "fork1": "csa1", "fork2": "csa1"}
SCREENS = (*UNPADDED, *BASES)
PREFIX = "sky130_fd_sc_hd__"
CONDITIONS = ("bits", "tools", "core_um", "die_um", "or_seed", "threads",
              "clock_sinks")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return sha256(data).hexdigest()


def recover(trials):
    """Copy only the timing, pin map and provenance needed for offline checks."""
    archive = {}
    for design in SCREENS:
        name = design if design.startswith("csa") else "csax_" + design
        folder = trials / name
        manifest, = (folder / "route").glob("*/trial.json")
        route = manifest.parent
        trial = json.loads(manifest.read_text())
        hashes = trial["sha256"]
        mapped = folder / trial["top"]
        for path in (mapped / "mapped.v", route / "routed.spef", route / "openroad.log"):
            require(digest(path.read_bytes()) == hashes[path.name], str(path))
        log = (route / "openroad.log").read_text()
        require(f"ROUTE top={trial['top']} routed=1 drc=0 antenna=0" in log, str(route))
        area, = re.findall(r"^Design area ([0-9.]+) um\^2", log, re.M)
        require(float(area) == trial["area_um2"], f"{name} area")
        files = {key: (route / key).read_text() for key in
                 ("trial.json", "routed.v", "summary.json", "timing.json", "equivalence.json")}
        for corner in json.loads(files["timing.json"])["corners"]:
            key = corner["name"] + "/paths.tsv"
            files[key] = (route / key).read_text()
        if design in BASES:
            files["plan.json"] = (mapped / "plan.json").read_text()
            files["edit.json"] = (mapped / "equivalence.json").read_text()
        archive[design] = files
    return archive


def load():
    data = ARCHIVE.read_bytes()
    require(digest(data) == (HERE / "routes.sha256").read_text().strip(), "archive hash")
    return json.loads(gzip.decompress(data))


def inventory(netlist, trial):
    """Resolve each outcome by its Q connection, even when the cell IDs change."""
    outputs, launches, drivers, inputs, kinds = {}, {}, {}, {}, {}
    for kind, instance, body in re.findall(PREFIX + r"(\w+) (\w+) \((.*?)\);", netlist, re.S):
        if instance.startswith(("clkbuf_", "clkload", "ANTENNA_")):
            continue
        ports = {p: n.strip().lstrip("\\") for p, n in re.findall(r"\.(\w+)\(([^()]*)\)", body)}
        if kind.startswith("dfxtp_"):
            if ports["Q"].startswith("sum["):
                bit = int(ports["Q"][4:-1])
                require(bit not in outputs, f"duplicate sum[{bit}]")
                outputs[bit] = (instance + "/D", ports["D"])
            else:
                launches[instance + "/Q"] = ports["D"]
            continue
        port, = ports.keys() & {"X", "Y"}
        pin = f"{instance}/{port}"
        wire = ports.pop(port)
        require(wire not in drivers, f"multiple drivers for {wire}")
        drivers[wire] = pin
        inputs[pin] = ports
        kinds[pin] = kind
    require(set(outputs) == set(range(10)), "result bits")
    expected = {f"{side}[{i}]" for side in "ab" for i in range(16)}
    require(len(launches) == 32 and set(launches.values()) == expected, "launch bits")
    pads = Counter(PREFIX + k for p, k in kinds.items() if p.startswith("wp_delay_"))
    require(sum(pads.values()) == trial["delay_cells"], "delay inventory")
    if "delay_cell_counts" in trial:
        require(pads == trial["delay_cell_counts"], "delay cell types")
    return outputs, launches, drivers, inputs, kinds


def endpoints(design, corner, paths, graph, uncertainty):
    outputs, launches, drivers, inputs, kinds = graph
    pins = {p["name"]: p for p in corner["endpoints"]}
    internal = {p["name"]: p for p in corner["internal"]}
    expected = {pin + ":" + edge for pin, _ in outputs.values() for edge in ("rise", "fall")}
    require(pins.keys() == expected, f"{design} D coverage")
    checks = {}
    for row in csv.DictReader(io.StringIO(paths), delimiter="\t"):
        name = row["pin"] + ":" + row["edge"]
        sense = row["sense"]
        key = name, sense
        require(key not in checks and sense in ("min", "max"), f"{design} {key}")
        arrival = float(row["arrival_ps"])
        relative = arrival - float(row["capture_latency_ps"])
        margin = float(row["margin_ps"])
        if sense == "min":
            measured = floor(relative), ceil(margin)
            recorded = pins[name]["early_ps"], pins[name]["hold_ps"]
            slack = relative - margin
        else:
            measured = ceil(relative), ceil(margin)
            recorded = pins[name]["late_ps"], pins[name]["setup_ps"]
            slack = 10000 - relative - margin
        require(measured == recorded and isclose(slack, float(row["slack_ps"]), abs_tol=0.05),
                f"{design} {key} timing")
        checks[key] = (arrival, launches[row["launch"]], row["edge"])
    require(len(checks) == 40, f"{design} path coverage")
    for bit, (pin, wire) in sorted(outputs.items()):
        edges = [pin + ":rise", pin + ":fall"]
        rows = [pins[name] for name in edges]
        early = min(row["early_ps"] for row in rows)
        late = max(row["late_ps"] for row in rows)
        setup = max(row["late_ps"] + row["setup_ps"] + uncertainty for row in rows)
        hold = min(row["early_ps"] - row["hold_ps"] - uncertainty for row in rows)
        first = min(checks[name, "min"] for name in edges)
        last = max(checks[name, "max"] for name in edges)
        raw_early, raw_late = floor(first[0]), ceil(last[0])
        driver = drivers[wire]
        logic = driver
        pads = 0
        while logic.startswith("wp_delay_"):
            logic = drivers[inputs[logic]["A"]]
            pads += 1
        upstream = [internal[drivers[wire]] for wire in inputs[logic].values()]
        yield dict(design=design, corner=corner["name"].split("_")[0], bit=bit, pin=pin,
                   early_ps=early, late_ps=late, span_ps=late - early,
                   setup_floor_ps=ceil(setup / 2), hold_ceiling_ps=hold,
                   early_launch=first[1], late_launch=last[1],
                   driver_pin=driver, driver_cell=kinds[driver],
                   raw_early_ps=raw_early, raw_late_ps=raw_late, raw_span_ps=raw_late - raw_early,
                   early_edge=first[2], late_edge=last[2],
                   logic_pin=logic, logic_cell=kinds[logic], output_pads=pads,
                   logic_early_ps=internal[logic]["early_ps"], logic_late_ps=internal[logic]["late_ps"],
                   earliest_input_driver=min(upstream, key=lambda p: p["early_ps"])["name"],
                   latest_input_driver=max(upstream, key=lambda p: p["late_ps"])["name"])


def window(design, trial, summary, timing, kinds, bits):
    corners = timing["corners"]
    name = corners[0]["name"] if len(corners) == 1 else "all"
    result = solve(timing, cycles=2)
    checks = result["checks"]
    data_floor = result["min_period_ps"]
    pulse = max(summary["corners"][c["name"]]["pulse"]["min_period_ps"] for c in corners)
    lower = max(data_floor, pulse)
    upper = result["max_period_ps"]
    bounds = dict(min_period_ps=lower, max_period_ps=upper, feasible=lower <= upper,
                  pulse_floor_ps=pulse, data_floor_ps=data_floor)
    require(bounds == trial["windows"][name], f"{design} {name} period")
    internal = checks["internal"]["node"]
    setup = checks["setup"]["node"]
    hold = checks["hold"]["node"]
    pin_bits = {b["pin"]: b["bit"] for b in bits}
    row = dict(design=design, corner=name.split("_")[0], area_um2=trial["area_um2"],
               delay_cells=trial["delay_cells"], **bounds,
               setup_floor_ps=ceil((2 * data_floor - checks["setup"]["slack_ps"]) / 2),
               hold_ceiling_ps=upper, internal_floor_ps=data_floor - checks["internal"]["slack_ps"],
               internal_pin=internal, internal_cell=kinds[internal],
               setup_pin=setup, setup_bit=pin_bits[setup.split(":")[0]],
               hold_pin=hold, hold_bit=pin_bits[hold.split(":")[0]],
               setup_corner=checks["setup"]["corner"].split("_")[0],
               hold_corner=checks["hold"]["corner"].split("_")[0],
               internal_corner=checks["internal"]["corner"].split("_")[0],
               any_phase_floor_ps=max(pulse, result["min_period_any_phase_ps"]),
               window_width_ps=upper - lower)
    if name != "all":
        for prefix in ("", "raw_"):
            early = min(b[prefix + "early_ps"] for b in bits)
            late = max(b[prefix + "late_ps"] for b in bits)
            widest = max(bits, key=lambda b: b[prefix + "span_ps"])
            row.update({prefix + "early_ps": early, prefix + "late_ps": late,
                        prefix + "span_ps": late - early, prefix + "widest_bit": widest["bit"],
                        prefix + "max_pin_span_ps": widest[prefix + "span_ps"]})
    return row


def build(archive):
    tables = {"bits.csv": [], "windows.csv": []}
    require(set(archive) == set(SCREENS), "trial coverage")
    reference = json.loads(archive["csa1"]["trial.json"])
    explore = json.loads(archive["control"]["trial.json"])["sha256"]["dot4csa_explore.sv"]
    for design in SCREENS:
        files = archive[design]
        trial = json.loads(files["trial.json"])
        hashes = trial["sha256"]
        if BASES.get(design, design) == "csa1":
            require(hashes["dot4csa.sv"] == reference["sha256"]["dot4csa.sv"],
                    f"{design} original RTL")
        else:
            require(hashes["dot4csa_explore.sv"] == explore, f"{design} exploration RTL")
        # The first two CSA manifests predate the summary.json hash.
        checked = ["routed.v", "timing.json", "equivalence.json"]
        if design not in ("csa1", "csa2") or "summary.json" in hashes:
            checked.append("summary.json")
        for name in checked:
            require(digest(files[name].encode()) == hashes[name], f"{design} {name}")
        require(all(trial[k] == reference[k] for k in CONDITIONS) and
                trial.get("wave_cycles", 2) == 2 and not trial.get("capture_clock_stages") and
                not trial.get("launch_clock_stages"),
                f"{design} layout conditions")
        require(all(hashes[k] == h for k, h in reference["sha256"].items() if k.endswith(".lib")),
                f"{design} libraries")
        proof = json.loads(files["equivalence.json"])
        require(proof["equivalent"] and proof["routed"] and proof["registers"] == 42 and
                proof["output_bits"] == 10 and proof["base_sha256"] == hashes["mapped.v"] and
                proof["edited_sha256"] == hashes["routed.v"], f"{design} routing proof")
        if design in BASES:
            base = json.loads(archive[BASES[design]]["trial.json"])["sha256"]["mapped.v"]
            edit = json.loads(files["edit.json"])
            plan = json.loads(files["plan.json"])
            require(plan["mapped_sha256"] == base and plan["top"] == trial["top"],
                    f"{design} repair plan")
            require(edit["equivalent"] and edit["base_sha256"] == hashes["base.v"] == base and
                    edit["edited_sha256"] == hashes["mapped.v"] and
                    edit["plan_sha256"] == hashes["plan.json"] == digest(files["plan.json"].encode()),
                    f"{design} repair proof")
        else:
            require(not trial["delay_cells"], f"{design} unexpected padding")
        timing = json.loads(files["timing.json"])
        summary = json.loads(files["summary.json"])
        require(all(hashes[k] == v for k, v in summary["sha256"].items()),
                f"{design} summary hashes")
        graph = inventory(files["routed.v"], trial)
        kinds = graph[-1]
        require(timing["uncertainty_ps"] == 20 and summary["internal_pins"] == len(kinds),
                f"{design} timing assumptions")
        require([c["name"].split("_")[0] for c in timing["corners"]] == ["tt", "ff", "ss"],
                f"{design} corners")
        all_bits = []
        for c in timing["corners"]:
            name = c["name"]
            screen = summary["corners"][name]
            require(not screen["slew_or_cap_violations"] and screen["pulse"]["checks"] == 84,
                    f"{design} {name} physical checks")
            require({p["name"] for p in c["internal"]} == kinds.keys() and
                    all(p["guard_ps"] == 20 for p in c["internal"]), f"{design} {name} internal pins")
            bits = list(endpoints(design, c, files[name + "/paths.tsv"], graph,
                                  timing["uncertainty_ps"]))
            row = window(design, trial, summary, {**timing, "corners": [c]}, kinds, bits)
            require((row["early_ps"], row["late_ps"]) ==
                    (screen["earliest_ps"], screen["latest_ps"]), f"{design} {name} arrival range")
            tables["windows.csv"].append(row)
            all_bits.extend(bits)
        tables["bits.csv"].extend(all_bits)
        tables["windows.csv"].append(window(design, trial, summary, timing, kinds, all_bits))
    return tables


def exports(tables):
    for name, rows in tables.items():
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        yield name, stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, metavar="TRIALS", help="refresh from saved trial directories")
    args = parser.parse_args()
    archive = recover(args.record) if args.record else load()
    tables = build(archive)
    if args.record:
        data = gzip.compress(json.dumps(archive, separators=(",", ":")).encode(), mtime=0)
        ARCHIVE.write_bytes(data)
        (HERE / "routes.sha256").write_text(digest(data) + "\n")
    for name, content in exports(tables):
        (HERE / name).write_text(content)
    print(f"{len(archive)} layouts, {len(tables['bits.csv'])} bit ranges, "
          f"{len(tables['windows.csv'])} period windows")


if __name__ == "__main__":
    main()
