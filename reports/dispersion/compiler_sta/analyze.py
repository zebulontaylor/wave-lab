"""Join routed register arrivals to their source nets in the compact dot product."""

from collections import Counter, defaultdict
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import re
from statistics import median


HERE = Path(__file__).resolve().parent
PARETO = HERE.parents[3] / "wave-physical/pareto"
SNAPSHOT = HERE / "routes.json.gz"
KERNEL = "dot4compact_wave"
TOP = "tiledcompact_pipe"


def read(path):
    return json.loads(path.read_text())


def checked(text, expected, name):
    if sha256(text.encode()).hexdigest() != expected:
        raise ValueError(f"{name} differs from the routed archive")
    return json.loads(text)


def connections(module):
    """Index data pins by the wire numbers in this particular Yosys module."""
    drivers, loads = {}, defaultdict(list)
    for inst, cell in module["cells"].items():
        for pin, (bit,) in cell["connections"].items():
            if pin == "CLK":
                continue
            name = f"{inst}/{pin}"
            if cell["port_directions"][pin] == "output":
                if bit in drivers:
                    raise ValueError(f"multiple drivers of {bit}")
                drivers[bit] = name
            else:
                loads[bit].append(name)
    return drivers, loads


def midpoint_bank(inst):
    """The hand cut uses mid_N. The scheduler uses mBANK_INDEX."""
    if re.fullmatch(r"mid_\d+", inst):
        return 1
    match = re.fullmatch(r"m([1-9]\d*)_\d+", inst)
    if not match:
        raise ValueError(f"unknown midpoint {inst}")
    return int(match[1])


def inventory(kernel, tile, widths):
    """Trace each D wire back through any forwarding flops to its kernel driver."""
    original, _ = connections(kernel)
    drivers, loads = connections(tile)
    wires = {net["bits"][0]: name for name, net in tile["netnames"].items()
             if len(net["bits"]) == 1}
    ports = tile["ports"]
    inputs = set(ports["rows"]["bits"] + ports["cols"]["bits"])
    results = {bit: f"sums[{i}]" for i, bit in enumerate(ports["sums"]["bits"])}
    cells = tile["cells"]
    pins = {}
    for inst, cell in cells.items():
        if not cell["type"].startswith("sky130_fd_sc_hd__dfxtp_"):
            continue
        d = cell["connections"]["D"][0]
        q = cell["connections"]["Q"][0]
        if d in inputs:
            continue
        bank = len(widths) - 1 if q in results else midpoint_bank(inst)
        # The tile allocates fresh wire numbers. Only the suffix of dRC_nN
        # carries the original kernel bit, including after a chain of flops.
        source = d
        age = bank
        while drivers[source].startswith("m"):
            previous = drivers[source].split("/")[0]
            age -= 1
            if midpoint_bank(previous) != age:
                raise ValueError(f"unexpected forwarding path into {inst}")
            source = cells[previous]["connections"]["D"][0]
        match = re.fullmatch(r"(d[01][01])_n(\d+)", wires[source])
        if not match:
            raise ValueError(f"missing kernel bit at {inst}")
        dot, bit = match.groups()
        bit = int(bit)
        if drivers[source] != dot + original[bit]:
            raise ValueError(f"wrong kernel driver at {inst}")
        pins[f"{inst}/D"] = dict(bank=bank, dot=dot, bit=bit, node=original[bit].split("/")[0],
                                 driver=drivers[d], wire=wires[d], loads=" ".join(sorted(loads[q])),
                                 result=results.get(q, ""))
    if Counter(row["bank"] for row in pins.values()) != Counter(dict(enumerate(widths[1:], 1))):
        raise ValueError("register inventory differs from stage widths")
    return pins


def arrivals(corner, pins, limits, uncertainty):
    """Keep both edges until selecting the earliest and latest arrival at each pin."""
    checks = {}
    for row in corner["endpoints"]:
        pin, edge = row["name"].split(":")
        if (pin, edge) in checks or not 0 <= row["early_ps"] <= row["late_ps"]:
            raise ValueError(f"duplicate or invalid check at {row['name']}")
        checks[pin, edge] = row
    if checks.keys() != {(pin, edge) for pin in pins for edge in ("rise", "fall")}:
        raise ValueError(f"missing or extra endpoints at {corner['name']}")
    # Pair each arrival with the constraint for the same data edge.
    def setup(row):
        return row["late_ps"] + row["setup_ps"] + uncertainty

    def hold(row):
        return row["early_ps"] - row["hold_ps"] - uncertainty

    by_bank = defaultdict(list)
    for row in checks.values():
        pin = row["name"].split(":")[0]
        by_bank[pins[pin]["bank"]].append(row)
    for bank, bounds in enumerate(limits, 1):
        slow = max(by_bank[bank], key=setup)
        fast = min(by_bank[bank], key=hold)
        if bounds != dict(setup_floor_ps=setup(slow), hold_slack_ps=hold(fast),
                          setup_limit=slow["name"], hold_limit=fast["name"]):
            raise ValueError(f"{corner['name']} bank {bank} limits changed")
    for pin, mapping in pins.items():
        rise, fall = checks[pin, "rise"], checks[pin, "fall"]
        early = min(rise, fall, key=lambda row: row["early_ps"])
        late = max(rise, fall, key=lambda row: row["late_ps"])
        yield dict(**mapping, pin=pin, early_ps=early["early_ps"], late_ps=late["late_ps"],
                   span_ps=late["late_ps"] - early["early_ps"],
                   early_edge=early["name"].split(":")[1], late_edge=late["name"].split(":")[1])


def summarize(rows, limits):
    early = min(rows, key=lambda row: row["early_ps"])
    late = max(rows, key=lambda row: row["late_ps"])
    spans = [row["span_ps"] for row in rows]
    return dict(bits=len(rows), early_ps=early["early_ps"], early_pin=early["pin"],
                late_ps=late["late_ps"], late_pin=late["pin"],
                span_ps=late["late_ps"] - early["early_ps"], median_span_ps=median(spans),
                max_pin_span_ps=max(spans), **limits)


def build(snapshot):
    stages = read(PARETO / "pipeline/stages.json")
    if snapshot["layouts"].keys() != stages.keys():
        raise ValueError("missing or extra pipeline layouts")
    shared = stages["pipe3"]["kernel_sha256"]
    kernel = checked(snapshot["kernel"], shared["mapped.json"], KERNEL)["modules"][KERNEL]
    pin_rows, bank_rows = [], []
    for name, report in stages.items():
        saved = snapshot["layouts"][name]
        hashes = read(PARETO / "route" / f"{name}.json")["sha256"]
        trial = checked(saved["trial"], hashes["trial.json"], name)
        tile = checked(saved["mapped"], trial["sha256"]["mapped.json"], name)["modules"][TOP]
        timing = checked(saved["timing"], report["timing_sha256"], name)
        if (report["kernel_sha256"] != shared or report["timing_sha256"] != hashes["timing.json"]
                or report["timing_sha256"] != trial["sha256"]["timing.json"]
                or report["uncertainty_ps"] != timing["uncertainty_ps"]
                or {c["name"] for c in timing["corners"]} != report["corners"].keys()):
            raise ValueError(f"timing inputs differ for {name}")
        pins = inventory(kernel, tile, report["stage_widths"])
        for corner in timing["corners"]:
            limits = report["corners"][corner["name"]]["stages"]
            label = dict(design=name, corner=corner["name"][:2])
            grouped = defaultdict(list)
            for row in arrivals(corner, pins, limits, timing["uncertainty_ps"]):
                grouped[row["bank"]].append(row)
            for bank, bounds in enumerate(limits, 1):
                rows = grouped[bank]
                pin_rows.extend(dict(**label, **row) for row in rows)
                bank_rows.append(dict(**label, bank=bank, **summarize(rows, bounds)))
    return {"pins.csv": pin_rows, "banks.csv": bank_rows}


def exports():
    snapshot = json.loads(gzip.decompress(SNAPSHOT.read_bytes()))
    for name, rows in build(snapshot).items():
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        yield name, stream.getvalue()


if __name__ == "__main__":
    for name, contents in exports():
        (HERE / name).write_text(contents)
        print(name, contents.count("\n") - 1, "rows")
