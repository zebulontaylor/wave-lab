"""Align TT pin arrivals on the uncut compact dot graph across three routed tiles."""

from collections import Counter, defaultdict
import csv
from decimal import Decimal
from graphlib import TopologicalSorter
import gzip
from hashlib import sha256
import io
import json
from math import ceil, floor
from pathlib import Path
import re
from statistics import median


HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
PHYSICAL = LAB.parent / "wave-physical"
COMPILER = HERE.parent / "compiler"
TT = "tt_025C_1v80"
SNAPSHOT = HERE / "routes.json.gz"
REPORTS = {
    "fw4_direct": LAB / "reports/four_wave/data/direct_route.json",
    "fw4_mid21": LAB / "reports/four_wave/data/mid21_route.json",
    "pipe4": PHYSICAL / "pareto/route/pipe4.json",
}
SCHEDULE = {"fw4_direct": None, "fw4_mid21": "pipe2d", "pipe4": "pipe4"}
ROLES = ("launch_Q", "logic", "cut_D", "cut_Q", "output_D", "output_Q")


def require(valid, message):
    if not valid:
        raise ValueError(message)


def compiler_rows(name):
    with (COMPILER / name).open() as stream:
        yield from csv.DictReader(stream)


def data_graph(text):
    """The routed tiles use scalar named ports. Only the data cells enter the DAG."""
    drivers, cells = {}, {}
    for kind, inst, block in re.findall(r"sky130_fd_sc_hd__(\w+) (\w+) \((.*?)\);", text, re.S):
        if not re.fullmatch(r"d[01]{2}_\d+_|m\d+_\d+|wp_delay_\d+_\d+", inst):
            continue
        ports = dict(re.findall(r"\.(\w+)\(([^()]+)\)", block))
        ports.pop("CLK", None)
        output, = ports.keys() & {"X", "Y", "Q"}
        wire = ports.pop(output)
        require(wire not in drivers and inst not in cells, f"duplicate driver at {inst}")
        drivers[wire] = inst
        cells[inst] = kind, output, wire, ports
    inputs = {i: {p: drivers[w] for p, w in ports.items() if w in drivers}
              for i, (_, _, _, ports) in cells.items()}
    graph = TopologicalSorter({i: set(pins.values()) for i, pins in inputs.items()})
    for inst in graph.static_order():
        kind, port, wire, ports = cells[inst]
        if inputs[inst]:
            require(inputs[inst].keys() == ports.keys(), f"undriven input at {inst}")
        else:
            require(port == "Q" and re.fullmatch(r"(rows|cols)\[\d+\]", ports["D"]),
                    f"unexpected source {inst}")
        yield inst, kind, inst + "/" + port, wire, ports, inputs[inst]


def inventory(design, text, trial):
    nodes = {r["node"]: r for r in compiler_rows("nodes.csv")}
    edges = defaultdict(dict)
    for row in compiler_rows("edges.csv"):
        edges[row["target"]][row["pin"]] = row["source"]
    stages = {r["node"]: int(r["stage"]) for r in compiler_rows("assignments.csv")
              if r["variant"] == SCHEDULE[design]}
    cycles = 4 // max(stages.values(), default=1)
    # Preserve the identity and depth of the original driver through storage and
    # padding. Only a bank advances the transaction to a new stage.
    source, depth, age, pins, branch = {}, {}, {}, {}, {}
    pads = Counter()
    for inst, kind, pin, wire, ports, inputs in data_graph(text):
        ages = {age[u] for u in inputs.values()}
        require(len(ages) <= 1, f"mixed launch ages into {inst}")
        stage = 1 + next(iter(ages), 0)
        age[inst] = stage - 1
        depth[inst] = max((depth[u] for u in inputs.values()), default=0)
        branch[inst] = pin, 0
        if inst.startswith(("wp_delay_", "m")):
            parent, = inputs.values()
            source[inst] = source[parent]
            dot, node = source[inst][:3], source[inst][3:]
            role = "padding" if inst.startswith("wp_delay_") else "cut"
            if role == "cut":
                require(inst.startswith(f"m{stage}_") and kind.startswith("dfxtp_"), inst)
            else:
                require(ports.keys() == {"A"}, inst)
                pads["sky130_fd_sc_hd__" + kind] += 1
                driver, count = branch[parent]
                branch[inst] = driver, count + 1
        else:
            source[inst] = inst
            dot, node = inst[:3], inst[3:]
            ref = nodes[node]
            role = dict(launch="launch", capture="output", logic="logic")[ref["role"]]
            depth[inst] += role == "logic"
            require(depth[inst] == int(ref["depth"]) and stage == stages.get(node, 1)
                    and kind.rsplit("_", 1)[0] == ref["kind"].rsplit("_", 1)[0],
                    f"wrong level, stage or cell at {inst}")
            # A row's launch flops belong to its first column, and vice versa.
            actual = {p: source[u] for p, u in inputs.items()}
            expected = {}
            for p, u in edges[node].items():
                owner = dot
                if nodes[u]["role"] == "launch":
                    owner = dot[:2] + "0" if nodes[u]["signal"].startswith("a") else "d0" + dot[2]
                expected[p] = owner + u
            require(actual == expected, f"changed dot wiring at {inst}")
            if role == "launch":
                bit = int(ref["signal"][4:-1])
                operand = (f"rows[{16 * int(dot[1]) + bit}]" if ref["signal"].startswith("a")
                           else f"cols[{16 * int(dot[2]) + bit}]")
                require(ports["D"] == operand, f"wrong operand at {inst}")
            if role == "output":
                bit = 10 * int(dot[1:], 2) + int(ref["outputs"])
                require(wire == f"sums[{bit}]", f"wrong result connection at {inst}")

        row = dict(design=design, stage=stage, cycle=age[inst] * cycles,
                   role=role, depth=depth[inst], pin=pin, kind=kind, dot=dot, node=node)
        if role in ("cut", "output"):
            driver, count = branch[inputs["D"]]
            pins[inst + "/D"] = dict(row, role=role + "_D", pin=inst + "/D",
                                     driver=driver, delay_cells=count)
            age[inst] += 1
        if role in ("launch", "cut", "output"):
            row.update(role=role + "_Q", cycle=age[inst] * cycles)
        pins[pin] = row
    n, m, mid = trial["bits"]
    require(pads == trial["delay_cell_counts"], f"padding inventory at {design}")
    counts = Counter(row["role"] for row in pins.values())
    require(counts == Counter(launch_Q=n, output_D=m, output_Q=m, cut_D=mid, cut_Q=mid,
                              logic=4 * 238, padding=trial["delay_cells"]), f"pin counts at {design}")
    return pins


def arrivals(pins, data):
    """Return min and max over both polarities in the root clock frame, in ps."""
    times = {}
    for line in data["internal.tsv"].splitlines():
        pin, *values = line.split()
        if pin in pins:
            require(pin not in times, f"duplicate output {pin}")
            times[pin] = [Decimal(v) * 1000 for v in values]
    paths = defaultdict(dict)
    for row in csv.DictReader(io.StringIO(data["paths.tsv"]), delimiter="\t"):
        pin = row["pin"]
        key = row["sense"], row["edge"]
        require(pin.endswith("/D") and key not in paths[pin], f"unexpected path at {pin}")
        require(pins[row["launch"]]["cycle"] == pins[pin]["cycle"], f"wrong launch for {pin}")
        paths[pin][key] = Decimal(row["arrival_ps"])
    keys = [(s, e) for s in ("min", "max") for e in ("rise", "fall")]
    for pin, bounds in paths.items():
        require(bounds.keys() == set(keys), f"incomplete path coverage at {pin}")
        times[pin] = [bounds[k] for k in keys]
    require(pins.keys() == times.keys(), "missing or extra STA pins")
    for pin, row in pins.items():
        er, ef, lr, lf = times[pin]
        require(0 < er <= lr and 0 < ef <= lf, f"invalid arrival at {pin}")
        if row["role"] == "padding":
            continue
        early, late = floor(min(er, ef)), ceil(max(lr, lf))
        yield dict(row, early_ps=early, late_ps=late, span_ps=late - early,
                   driver=row.get("driver", ""), delay_cells=row.get("delay_cells", ""))


def levels(rows):
    groups = defaultdict(list)
    for r in rows:
        depth = r["depth"] if r["role"] == "logic" else ""
        groups[r["stage"], r["role"], depth].append(r)
    for (stage, role, depth), pins in groups.items():
        early = min(pins, key=lambda p: p["early_ps"])
        late = max(pins, key=lambda p: p["late_ps"])
        widest = max(pins, key=lambda p: p["span_ps"])
        yield dict(design=early["design"], stage=stage, cycle=early["cycle"], role=role, depth=depth,
                   pins=len(pins), early_ps=early["early_ps"], late_ps=late["late_ps"],
                   span_ps=late["late_ps"] - early["early_ps"],
                   median_pin_span_ps=median(p["span_ps"] for p in pins),
                   max_pin_span_ps=widest["span_ps"], early_pin=early["pin"],
                   late_pin=late["pin"], widest_pin=widest["pin"])


def analyze(design, data):
    trial = json.loads(data["trial.json"])
    ref = json.loads(REPORTS[design].read_text())
    if design == "pipe4":
        require(sha256(data["trial.json"].encode()).hexdigest() == ref["sha256"]["trial.json"],
                "changed pipe4 trial")
    else:
        require(trial == ref, f"changed {design} trial")
    require(sha256(data["routed.v"].encode()).hexdigest() == trial["sha256"]["routed.v"],
            f"changed {design} routed netlist")
    pins = inventory(design, data["routed.v"], trial)
    return sorted(arrivals(pins, data),
                  key=lambda r: (r["stage"], ROLES.index(r["role"]), r["depth"], r["pin"]))


def build():
    snapshot = SNAPSHOT.read_bytes()
    manifest = json.loads((HERE / "sources.json").read_text())
    require(sha256(snapshot).hexdigest() == manifest["sha256"], "changed pin archive")
    saved = json.loads(gzip.decompress(snapshot))
    require(manifest["corner"] == TT and REPORTS.keys() == saved.keys(), "wrong timing inputs")
    result = {"levels.csv": [], "pins.csv": []}
    for design in REPORTS:
        digests = {key: sha256(value.encode()).hexdigest() for key, value in saved[design].items()}
        require(digests == manifest["layouts"][design], f"changed timing inputs at {design}")
        rows = analyze(design, saved[design])
        result["pins.csv"].extend(rows)
        result["levels.csv"].extend(levels(rows))
    return result


def exports():
    for name, rows in build().items():
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        yield name, stream.getvalue()


if __name__ == "__main__":
    for name, contents in exports():
        (HERE / name).write_text(contents)
        print(name, contents.count("\n") - 1, "rows")
