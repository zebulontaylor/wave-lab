"""Compare the arrival envelopes and capture constraints of routed dot products."""

from collections import Counter, defaultdict
import csv
import gzip
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
REPORTS = HERE.parents[1]
LAB = HERE.parents[2]
sys.path.insert(0, str(LAB.parent / "wave-eda"))
from timing.window import solve

GATES = {"dot4_unbalanced": "original", "csa2_wrong": "csa2", "csa2_3050": "csa2",
         "b1": "b1", "b2": "b2", "csa2": "csa2", "csa4": "csa4", "csa5": "csa5"}


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def timing_file(design):
    if design in ("pipe", "original"):
        name = "pipe" if design == "pipe" else "wave"
        return REPORTS / "sky130" / f"dot4_{name}.json"
    path = REPORTS / "arithmetic" / f"{design}.json"
    return path if path.is_file() else None


def load_snapshot(name, sources):
    path = HERE / name
    require(digest(path) == sources["snapshots"][name], f"{name} changed")
    return json.loads(gzip.decompress(path.read_bytes()))


def base_graph(snapshot):
    """Contract the added delay chains and retain each original pin connection."""
    connections = {}
    for pin, (role, label, _, wires, *_) in snapshot.items():
        if role == "padding":
            continue
        for load, src, _ in wires:
            while snapshot[src][0] == "padding":
                src = snapshot[src][3][0][1]
            connections[load] = src
        if role.endswith("_Q"):
            connections[pin] = label
    return connections


def graph(design, snapshot, layout, tt):
    """Count paths and shared launch flops within a stage. Stop at each register."""
    counts = Counter(rec[0] for rec in snapshot.values())
    launch, output, cut = layout["bits"]
    expected = {"launch_Q": launch, "output_Q": output, "output_D": output,
                "cut_Q": cut, "cut_D": cut, "padding": layout["delay_cells"]}
    require(all(counts[k] == n for k, n in expected.items()), f"{design} pin counts")
    require({r[1] for r in snapshot.values() if r[0] == "launch_Q"} ==
            {f"{a}[{bit}]" for a in "ab" for bit in range(16)}, f"{design} launches")
    require({r[1] for r in snapshot.values() if r[0] == "output_D"} ==
            {f"sum[{bit}]" for bit in range(10)}, f"{design} sums")
    nodes = {}

    def trace(pin):
        if pin in nodes:
            return nodes[pin]
        role, label, cell, wires, times, *check = snapshot[pin]
        lo, hi = math.floor(min(times[:2])), math.ceil(max(times[2:]))
        require(0 < lo <= hi and all(times[i] <= times[i + 2] for i in (0, 1)), pin)
        node = dict(pin=pin, role=role, label=label, cell=cell, wires=wires, times=times,
                    lo=lo, hi=hi, span=hi - lo)
        if role.endswith("_Q"):
            stage = {"launch_Q": 0, "cut_Q": 1, "output_Q": 2}[role]
            node.update(stage=stage, shortest=0, depth=0, paths=1, support={pin}, shared=set())
        else:
            parents = [trace(src) for _, src, _ in wires]
            stages = {p["stage"] for p in parents}
            require(len(stages) == 1 and 2 not in stages, f"{design} mixed generations at {pin}")
            stage, = stages
            if role.endswith("_D"):
                require(stage == (int(bool(cut)) if role == "output_D" else 0), pin)
                require(snapshot[pin[:-1] + "Q"][1] == label, pin)
                node.update(clock=check[0], paths_sta=check[1:])
            if role == "padding":
                require(len(parents) == 1, pin)
            roots = Counter(q for p in parents for q in p["support"])
            step = int(role == "logic")
            node.update(stage=stage, shortest=min(p["shortest"] for p in parents) + step,
                        depth=max(p["depth"] for p in parents) + step,
                        paths=sum(p["paths"] for p in parents), support=set(roots),
                        shared={q for q, n in roots.items() if n > 1})
            for (load, _, signal), parent in zip(wires, parents):
                require(all(a >= b - 0.001 for a, b in zip(signal, parent["times"])),
                        f"{design} upstream timing mismatch at {load}")
        nodes[pin] = node
        return node

    for name in snapshot:
        trace(name)
    for edge in tt["endpoints"]:
        name, direction = edge["name"].split(":")
        node = nodes[name]
        index = int(direction == "fall")
        early = node["times"][index] - node["clock"]
        late = node["times"][index + 2] - node["clock"]
        # The snapshot rounds both the D arrival and the clock to 0.001 ps.
        require(edge["early_ps"] - 0.002 <= early <= edge["early_ps"] + 1.002 and
                edge["late_ps"] - 1.002 <= late <= edge["late_ps"] + 0.002,
                f"{design} {name} clock frame")
    for check in tt.get("internal", []):
        node = nodes[check["name"]]
        require((node["lo"], node["hi"]) == (check["early_ps"], check["late_ps"]),
                f"{design} {node['pin']} timing")
    if not cut:
        expected = {p["pin"] for p in nodes.values() if p["role"] in ("logic", "padding")}
        require(expected == {p["name"] for p in tt["internal"]}, f"{design} internal coverage")
    return nodes


def period_windows(design, data, layout):
    cycles = 1 if layout["bits"][2] else 2
    for corner in [c["name"] for c in data["corners"]] + ["all"]:
        timing = {**data, "corners": [c for c in data["corners"]
                                      if corner in ("all", c["name"])]}
        result = solve(timing, cycles)
        pulse = max(layout["pulses"][c["name"]]["min_period_ps"] for c in timing["corners"])
        checks = result["checks"]
        data_floor = result["min_period_ps"]
        lower = max(pulse, data_floor)
        upper = result["max_period_ps"]
        feasible = result["window_feasible"] and (upper is None or lower <= upper)
        require(layout["windows"][corner] == dict(min_period_ps=lower, max_period_ps=upper,
                feasible=feasible, pulse_floor_ps=pulse, data_floor_ps=data_floor),
                f"{design} {corner} timing window changed")
        internal = checks.get("internal", {})
        yield dict(design=design, corner=corner.split("_")[0], min_period_ps=lower,
                   max_period_ps=upper, feasible=feasible, pulse_floor_ps=pulse,
                   internal_floor_ps=data_floor - internal["slack_ps"] if internal else None,
                   setup_floor_ps=math.ceil((cycles * data_floor - checks["setup"]["slack_ps"]) / cycles),
                   setup_pin=checks["setup"]["node"], hold_pin=checks["hold"]["node"],
                   internal_pin=internal.get("node"))


def endpoints(design, nodes, data, period):
    edges = defaultdict(list)
    for row in data["corners"][0]["endpoints"]:
        edges[row["name"].split(":")[0]].append(row)
    uncertainty = data["uncertainty_ps"]
    for pin, paths in edges.items():
        node = nodes[pin]
        if node["role"] != "output_D":
            continue
        bit = int(node["label"][4:-1])
        offset = period * node["stage"]
        setup = offset + max(p["late_ps"] + p["setup_ps"] + uncertainty for p in paths)
        hold = offset + period + min(p["early_ps"] - p["hold_ps"] - uncertainty for p in paths)
        yield dict(design=design, bit=bit, pin=pin, period_ps=period,
                   early_ps=node["lo"] + offset, late_ps=node["hi"] + offset, span_ps=node["span"],
                   earliest_capture_ps=setup, latest_capture_ps=hold,
                   setup_slack_ps=2 * period - setup, hold_slack_ps=hold - 2 * period,
                   min_depth=node["shortest"], max_depth=node["depth"], paths=node["paths"],
                   launch_bits=len(node["support"]))


def levels(design, nodes, period):
    groups = defaultdict(list)
    for node in nodes.values():
        role = node["role"]
        if role == "padding":
            continue
        depth = node["depth"] if role == "logic" else 0
        groups[node["stage"], role, depth].append(node)
    order = ["launch_Q", "cut_Q", "logic", "cut_D", "output_D", "output_Q"]
    for (stage, role, depth), pins in sorted(
            groups.items(), key=lambda g: (g[0][0], order.index(g[0][1]), g[0][2])):
        offset = stage * period
        lo, hi = min(p["lo"] for p in pins), max(p["hi"] for p in pins)
        spans = [p["span"] for p in pins]
        yield dict(design=design, stage=stage, point=role, depth=max(p["depth"] for p in pins),
                   pins=len(pins), early_ps=lo + offset, late_ps=hi + offset, span_ps=hi - lo,
                   max_pin_span_ps=max(spans), median_pin_span_ps=statistics.median(spans))


def joins(design, nodes, period):
    """Keep the spread across an input bank distinct from spread at one input."""
    for node in nodes.values():
        wires = node["wires"]
        if len(wires) < 2:
            continue
        offset = node["stage"] * period
        early = min(wires, key=lambda w: min(w[2][:2]))
        late = max(wires, key=lambda w: max(w[2][2:]))
        lo = math.floor(min(early[2][:2]))
        hi = math.ceil(max(late[2][2:]))
        widest = max(math.ceil(max(t[2:])) - math.floor(min(t[:2])) for _, _, t in wires)
        yield dict(design=design, stage=node["stage"], pin=node["pin"], cell=node["cell"],
                   depth=node["depth"], inputs=len(wires), paths=node["paths"],
                   shared_launch_bits=len(node["shared"]), early_input=early[0],
                   late_input=late[0], early_ps=lo + offset, late_ps=hi + offset,
                   input_span_ps=hi - lo, max_input_pin_span_ps=widest,
                   output_early_ps=node["lo"] + offset, output_late_ps=node["hi"] + offset,
                   output_span_ps=node["span"])


def witnesses(design, nodes, period):
    """Trace extreme arrivals to each result and verify each wire in the STA path."""
    for node in nodes.values():
        if node["role"] != "output_D":
            continue
        offset = node["stage"] * period
        for sense, path in zip(("min", "max"), node["paths_sta"]):
            extreme = min(node["times"][:2]) if sense == "min" else max(node["times"][2:])
            require(path[-1] == [node["pin"], extreme], f"{design} {node['pin']} {sense}")
            require(path[0][0] in node["support"], f"{design} {node['pin']} bad launch")
            for i in range(1, len(path), 2):
                load, src = path[i][0], path[i - 1][0]
                target = nodes[path[min(i + 1, len(path) - 1)][0]]
                require(any(p == load and q == src for p, q, _ in target["wires"]),
                        f"{design} disconnected witness at {load}")
            gates = [nodes[p] for p, _ in path if p in nodes and
                     nodes[p]["role"] in ("logic", "padding")]
            launch = nodes[path[0][0]]
            yield dict(design=design, bit=int(node["label"][4:-1]), sense=sense,
                       launch=launch["label"], start_q=launch["pin"], end_d=node["pin"],
                       logic_cells=sum(g["role"] == "logic" for g in gates),
                       delay_cells=sum(g["role"] == "padding" for g in gates),
                       arrival_ps=round(offset + extreme, 3),
                       route=" ".join(f"{p}@{t + offset:.3f}" for p, t in path))


def gate_cases(layouts, timings, windows, bits):
    for filename, design in GATES.items():
        record = read(REPORTS / "arithmetic/gates" / f"{filename}.json")
        hashes = layouts[design]["sha256"]
        for key in ("routed.v", "timing.json"):
            require(record["inputs"][key] == hashes[key], f"{filename} {key}")
        require(record["compiler"] == "Y-2026.03_Full64", filename)
        for name, case in record["cases"].items():
            corner, period = name.split("_")
            period = int(period)
            cycles = case["expected_latency"]
            timing = timings[design]
            data = {**timing, "corners": [c for c in timing["corners"]
                                           if c["name"].startswith(corner + "_")]}
            result = solve(data, cycles, period_ps=period)
            pulse = windows[design, corner]["pulse_floor_ps"]
            legal = result["feasible"] and period >= pulse
            require(legal == case["passed"], f"{filename} {name} STA and gate status")
            failure = case["first_bad_launch"]
            if failure:
                bit, = [r["bit"] for r in bits[design] if r["pin"] == failure["pin"] + "/D"]
                require(f"output {bit} " in failure["reason"], filename)
            else:
                require(case["launch"]["checked"] == 10000 and len(case["pins"]) == 10 and
                        all(p["captures"] == 10000 for p in case["pins"].values()), filename)
            yield dict(design=design, corner=corner, period_ps=period, cycles=cycles,
                       legal=legal, passed=case["passed"], first_bad_launch=failure["index"] if failure else None,
                       bit=bit if failure else None, evidence=filename + ".json")


def build():
    sources = read(HERE / "sources.json")
    layouts = sources["layouts"]
    snapshot = load_snapshot("pins.json.gz", sources)
    timings = load_snapshot("timing.json.gz", sources)
    for name, expected in sources["gates"].items():
        require(digest(REPORTS / "arithmetic/gates" / f"{name}.json") == expected, name)
    archived = read(REPORTS / "arithmetic/results.json")["layouts"]
    windows = {}
    bases = {}
    for design, layout in layouts.items():
        hashes = layout["sha256"]
        top = layout["top"]
        if not layout["delay_cells"]:
            bases[top] = hashes["mapped.v"], base_graph(snapshot[design])
        else:
            require((hashes["base.v"], base_graph(snapshot[design])) == bases[top],
                    f"{design} base connectivity changed")
        path = timing_file(design)
        if path:
            require(digest(path) == hashes["timing.json"] and hashes == archived[design]["sha256"],
                    f"{design} changed archive")
            timings[design] = read(path)
        else:
            encoded = json.dumps(timings[design], indent=2, allow_nan=False) + "\n"
            require(sha256(encoded.encode()).hexdigest() == hashes["timing.json"], design)
        for row in period_windows(design, timings[design], layout):
            windows[design, row["corner"]] = row
    require(layouts.keys() == snapshot.keys() == timings.keys(), "missing route")
    period = windows["cut", "tt"]["min_period_ps"]
    bits, curves, merges, paths, summary = {}, [], [], [], []
    for design, layout in layouts.items():
        data = timings[design]
        nodes = graph(design, snapshot[design], layout, data["corners"][0])
        bits[design] = sorted(endpoints(design, nodes, data, period), key=lambda r: r["bit"])
        levels_here = list(levels(design, nodes, period))
        curves.extend(levels_here)
        joins_here = list(joins(design, nodes, period))
        merges.extend(joins_here)
        paths.extend(witnesses(design, nodes, period))
        result = {r["point"]: r for r in levels_here}
        output = result["output_D"]
        window = windows[design, "tt"]
        legal = period >= window["min_period_ps"] and (
            window["max_period_ps"] is None or period <= window["max_period_ps"])
        family = layout["top"].split("_")[0]
        summary.append(dict(design=design, family=family, flops=sum(layout["bits"]),
                            delay_cells=layout["delay_cells"], area_um2=layout["area_um2"],
                            period_ps=period, legal=legal, early_ps=output["early_ps"],
                            late_ps=output["late_ps"], span_ps=output["span_ps"],
                            max_pin_span_ps=output["max_pin_span_ps"],
                            internal_floor_ps=window["internal_floor_ps"], joins=len(joins_here),
                            rejoins=sum(j["shared_launch_bits"] > 0 for j in joins_here),
                            mid_d_span_ps=result.get("cut_D", {}).get("span_ps"),
                            mid_q_span_ps=result.get("cut_Q", {}).get("span_ps")))
    return {"layouts.csv": summary, "bits.csv": [r for rows in bits.values() for r in rows],
            "levels.csv": curves, "joins.csv": merges, "paths.csv": paths,
            "windows.csv": list(windows.values()),
            "gates.csv": list(gate_cases(layouts, timings, windows, bits))}


def exports():
    for name, rows in build().items():
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        yield name, stream.getvalue()


if __name__ == "__main__":
    for name, content in exports():
        (HERE / name).write_text(content)
        print(name, content.count("\n") - 1, "rows")
