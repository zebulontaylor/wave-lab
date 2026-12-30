"""Compare the saved five-bank cuts and read selected relay pins from existing traces."""

import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
PHYSICAL = HERE.parents[3] / "wave-physical"
EVIDENCE = PHYSICAL / "surfing/single_rail/evidence"
sys.path.insert(0, str(PHYSICAL))
from surfing.single_rail import map as mapper, pulse_check
from surfing.single_rail.check import dot4
from surfing.tile.trace import edges, payload_sha256, read_raw

ARCHIVES = {"compact": "compact5.tar.xz", "retimed": "retime5.tar.xz"}
TRIALS = {"c5p1390": 1390, "rt1280": 1280, "rt1260": 1260}
PINS = {"l3_260", "l3_267", "l3_269", "l4_41", "l4_42", "l4_43"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load():
    """Bind the gate and timing records to each routed netlist."""
    optimized = json.loads((EVIDENCE / "optimized.json").read_text())
    reports = {row["archive"]: row for row in optimized.values() if row.get("archive") in ARCHIVES.values()}
    designs = {}
    for layout, filename in ARCHIVES.items():
        report = reports[filename]
        hashes = report["route"]["sha256"]
        with tarfile.open(EVIDENCE / filename) as archive:
            for name in ("design.json", "mapped.v", "design.spef"):
                data = archive.extractfile("route/" + name).read()
                require(sha256(data).hexdigest() == hashes[name], f"{filename} {name}")
            design = json.load(archive.extractfile("design.json"))
            require(design == json.load(archive.extractfile("route/design.json")), filename)
            require(design["sha256"]["mapped.v"] == hashes["mapped.v"], filename)
            require(report["balance"] == json.load(archive.extractfile("balance.json")), filename)
            require(report["banks"] == design["banks"] and report["verdict"] == "pass", filename)
            designs[layout] = design
    rejected = json.loads((EVIDENCE / "rejected.json").read_text())["rt1280"]
    hashes = reports[ARCHIVES["retimed"]]["route"]["sha256"]
    require(rejected["mapped_sha256"] == hashes["mapped.v"] and
            rejected["spef_sha256"] == hashes["design.spef"], "rt1280 route")
    trials = {report["schedule"]["period_ps"]: report for report in reports.values()}
    trials[1280] = rejected
    for burst in ("training", "fresh", "challenge", "holdout"):
        first, second = trials[1390][burst], trials[1260][burst]
        require(first["verdict"] == second["verdict"] == "pass", burst)
        require(first["expected_words"] == second["expected_words"], burst)
        require(first["observed_words"] == second["observed_words"] == first["expected_words"], burst)
    return designs, trials


def gates(design):
    """Collapse delay and relay wires to find each original gate's consumers."""
    wires = {port: (port, 0) for port in design["inputs"]}
    rows = {}
    sinks = defaultdict(list)
    relays = defaultdict(list)
    for cell in design["cells"]:
        name, kind, pins = (cell[key] for key in ("name", "type", "pins"))
        if kind == mapper.RELAY:
            net, _ = wires[pins["D"]]
            relays[net].append(name)
            wires[pins["X"]] = (net, 0)
            if pins["X"] in design["outputs"]:
                sinks[net].append(pins["X"])
        elif kind in mapper.DELAYS:
            wires[pins["X"]] = wires[pins["A"]]
        elif name.startswith("g"):
            output = mapper.output_pin(kind)
            net = pins[output]
            inputs = {pin: wires[wire] for pin, wire in pins.items() if pin != output}
            for pin, (source, _) in inputs.items():
                sinks[source].append(f"{name}/{pin}")
            depth = 1 + max(d for _, d in inputs.values())
            wires[net] = (net, depth)
            rows[net] = dict(gate=name, net=net, kind=kind, stage=cell["stage"], depth=depth)

    require(not (relays.keys() - rows.keys()), "unexpected primary input crossing")
    for net, row in rows.items():
        row.update(sinks=" ".join(sorted(sinks[net])), relays=" ".join(relays[net]))
        require(row["depth"] <= design["depth_limit"], net)
        require(sinks[net], f"unused gate {net}")
    return rows


def cut_rows(designs):
    compact, retimed = (gates(designs[key]) for key in ARCHIVES)
    require(compact.keys() == retimed.keys(), "gate sets differ")
    for net in sorted(compact, key=lambda n: int(n[1:])):
        first, second = compact[net], retimed[net]
        row = {key: first[key] for key in ("gate", "net", "kind", "sinks")}
        require(all(row[key] == second[key] for key in row), f"changed logic for {net}")
        for name, data in (("compact", first), ("retimed", second)):
            for key in ("stage", "depth", "relays"):
                row[f"{name}_{key}"] = data[key]
        yield row


def bank_rows(designs, trials):
    for layout, design in designs.items():
        report = next(t for t in trials.values() if t["archive"] == ARCHIVES[layout] and
                      t["fresh"]["verdict"] == "pass")
        for bank in report["balance"]["stages"]:
            stage = bank["stage"]
            cells = [c for c in design["cells"] if c["stage"] == stage]
            logic_gates = sum(c["name"].startswith("g") and c["type"] not in mapper.DELAYS for c in cells)
            relays = sum(c["type"] == mapper.RELAY for c in cells)
            delays = sum(c["type"] in mapper.DELAYS for c in cells)
            require(relays == design["banks"][stage]["relays"], f"{layout} bank {stage}")
            yield dict(layout=layout, stage=stage, logic_gates=logic_gates, relays=relays,
                       delays=delays, **bank["after"], target_ps=bank["target_ps"])


def fail(*args):
    raise ValueError(args)


def pin_rows(folder, trial):
    """Use the checker's sampled data bounds and interpolated local control edges."""
    result = trial["fresh"]
    schedule = trial["schedule"]
    meta = json.loads((folder / "meta.json").read_text())
    raw = folder / "trace.raw"
    require(payload_sha256(raw) == result["samples_sha256"], raw)
    require(sha256((folder / "run.sp").read_bytes()).hexdigest() == result["sha256"]["run.sp"], folder)
    require(meta["schedule"] == schedule and meta["corner"] == "tt", folder)
    require(meta["guard_ps"] == schedule["guard_ps"] and meta["supply_v"] == 1.8, folder)
    hashes = trial["route"]["sha256"] if "route" in trial else {
        "mapped.v": trial["mapped_sha256"], "design.spef": trial["spef_sha256"]}
    for name in ("mapped.v", "design.spef"):
        require(meta["route_sha256"][name] == hashes[name], f"{folder} {name}")
    require([dot4(w) for w in meta["words"]] == result["expected_words"], folder)
    time, volts = read_raw(raw, meta["stop_ps"])
    require(len(time) == result["samples"], raw)
    audit = pulse_check.audit(meta, time, volts, result["read_ps"])
    for key in ("diagnostics", "observed_words", "stages", "verdict"):
        require(audit[key] == result[key], f"{folder} {key}")
    launches, period = meta["launches_ps"], meta["period_ps"]
    supply, guard = meta["supply_v"], meta["guard_ps"]
    for stage in meta["stages"][3:]:
        controls = pulse_check.clocks(stage, launches, period, time, volts, supply, fail)
        for pulse in stage["pulses"]:
            name = pulse["name"]
            if name not in PINS:
                continue
            x = edges(time, volts[pulse["x"]], .5 * supply)
            highs = iter(zip(x["rise_ps"], x["fall_ps"], strict=True))
            for i, (launch, bit) in enumerate(zip(launches, pulse["values"], strict=True)):
                opening, _, _, closing = controls[pulse["e"]][i]
                fast_fall = controls[pulse["fast"]][i][2]
                band = pulse_check.settled(time, volts[pulse["d"]], bit, opening, closing, supply)
                require(band is not None, f"{name} word {i} changed during E")
                rise, fall = next(highs) if bit else (None, None)
                setup, hold = opening - band[0], band[1] - closing
                row = dict(period_ps=period, word=i, sum=result["observed_words"][i], relay=name, bit=bit,
                           d_start_ps=band[0] - launch, d_end_ps=band[1] - launch,
                           e_open_ps=opening - launch, e_close_ps=closing - launch,
                           setup_ps=setup, hold_ps=hold, guard_ps=guard,
                           pass_guard=int(min(setup, hold) >= guard),
                           x_rise_ps=rise - launch if bit else None, x_fall_ps=fall - launch if bit else None,
                           fast_fall_ps=fast_fall - launch)
                yield {key: round(v, 3) if isinstance(v, float) else v for key, v in row.items()}


def write(name, rows):
    with (HERE / name).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, help="directory containing the three saved trial folders")
    args = parser.parse_args()
    designs, trials = load()
    tables = {"cuts.csv": list(cut_rows(designs)), "banks.csv": list(bank_rows(designs, trials))}
    if args.raw:
        words = [json.loads((args.raw / name / "fresh/meta.json").read_text())["words"] for name in TRIALS]
        require(words[0] == words[1] == words[2], "different fresh inputs")
        tables["pins.csv"] = [row for name, period in TRIALS.items()
                              for row in pin_rows(args.raw / name / "fresh", trials[period])]
    for name, rows in tables.items():
        write(name, rows)
        print(name, len(rows), "rows")


if __name__ == "__main__":
    main()
