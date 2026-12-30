"""Check the archived STA evidence and export latency envelopes in ps."""

from collections import defaultdict
import csv
from decimal import Decimal
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SKY = HERE.parents[1] / "sky130"
GATES = SKY.parent / "arithmetic/gates"
sys.path.insert(0, str(HERE.parents[3] / "wave-eda"))
from timing.window import solve

POINTS = "launch_Q L1 L2 L3 cut_D cut_Q L4 L5 L6 output_D output_Q".split()
PIN_COUNTS = (64, 32, 16, 8, 8, 8, 4, 2, 1, 1, 1)


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_pins(sources):
    path = HERE / "pins.csv"
    require(digest(path) == sources["pins_sha256"], "pin snapshot changed")
    groups = defaultdict(dict)
    with path.open() as stream:
        for row in csv.DictReader(stream):
            pins = groups[row["design"], row["corner"]]
            require(row["pin"] not in pins, f"duplicate {row['pin']}")
            for field in ("early_rise_ps", "early_fall_ps", "late_rise_ps", "late_fall_ps"):
                row[field] = Decimal(row[field])
            row["early"] = math.floor(min(row["early_rise_ps"], row["early_fall_ps"]))
            row["late"] = math.ceil(max(row["late_rise_ps"], row["late_fall_ps"]))
            pins[row["pin"]] = row
    return groups


def validate_pins(pins, corner, summary, pulse, uncertainty):
    """Check the two clock frames against the archived per-transition D bounds."""
    require(sum(pin.endswith("/Q") for pin in pins) == summary["flops"], "missing Q pins")
    require(sum(pin.endswith("/D") for pin in pins) == summary["endpoints"], "missing D pins")
    require(pulse["checks"] == 2 * summary["flops"], "incomplete clock pulse checks")
    floor = math.ceil(10000 + 2 * (uncertainty - pulse["slack_ps"]))
    require(floor == pulse["min_period_ps"], "wrong clock pulse floor")
    for edge in corner["endpoints"]:
        pin, direction = edge["name"].split(":")
        row = pins[pin]
        clock = Decimal(row["capture_latency_ps"])
        early = math.floor(row[f"early_{direction}_ps"] - clock)
        late = math.ceil(row[f"late_{direction}_ps"] - clock)
        require((early, late) == (edge["early_ps"], edge["late_ps"]), edge["name"])
    if summary["top"] == "parity_wave":
        for node in corner["internal"]:
            row = pins[node["name"]]
            require((row["early"], row["late"]) == (node["early_ps"], node["late_ps"]),
                    node["name"])


def envelopes(pins, period):
    registered = any(p["point"] == "cut_Q" for p in pins.values())
    for point, count in zip(POINTS, PIN_COUNTS):
        if point.startswith("cut_") and not registered:
            continue
        rows = [p for p in pins.values() if p["point"] == point]
        require(len(rows) == count, f"expected {count} pins at {point}")
        first = min(rows, key=lambda p: p["early"])
        last = max(rows, key=lambda p: p["late"])
        widest = max(rows, key=lambda p: p["late"] - p["early"])
        cycle = int(first["cycle"])
        require(all(int(p["cycle"]) == cycle and p["depth"] == first["depth"] for p in rows),
                f"inconsistent positions at {point}")
        start = first["early"] + cycle * period
        end = last["late"] + cycle * period
        yield dict(design=first["design"], corner=first["corner"], period_ps=period,
                   point=point, depth=first["depth"], cycle=cycle, pins=count,
                   early_ps=start, late_ps=end, span_ps=end - start,
                   max_pin_span_ps=widest["late"] - widest["early"],
                   early_pin=first["pin"], late_pin=last["pin"], widest_pin=widest["pin"])


def dot4_bits(pins, corner, period, uncertainty):
    edges = defaultdict(list)
    for edge in corner["endpoints"]:
        edges[edge["name"].split(":")[0]].append(edge)
    for bit in range(10):
        q, = [p for p in pins.values() if p["net"] == f"sum[{bit}]"]
        pin = q["pin"].replace("/Q", "/D")
        row = pins[pin]
        paths = edges[pin]
        setup = max(p["late_ps"] + p["setup_ps"] + uncertainty for p in paths)
        hold = min(p["early_ps"] - p["hold_ps"] - uncertainty for p in paths)
        yield dict(design=row["design"], corner=row["corner"], period_ps=period, bit=bit,
                   pin=pin, early_ps=row["early"], late_ps=row["late"],
                   span_ps=row["late"] - row["early"],
                   earliest_capture_ps=setup, latest_capture_ps=period + hold,
                   setup_slack_ps=2 * period - setup, hold_slack_ps=hold - period)


def window(top, name, timing, pulses, cycles, period):
    result = solve(timing, cycles, period_ps=period)
    checks = result["checks"]
    internal = checks.get("internal", {})
    pulse_floor = max(pulses[c["name"]]["min_period_ps"] for c in timing["corners"])
    low = max(result["min_period_ps"], pulse_floor)
    high = result["max_period_ps"]
    return dict(design=top, corner=name, cycles=cycles, period_ps=period,
                min_period_ps=low, max_period_ps=high,
                setup_floor_ps=math.ceil((cycles * period - checks["setup"]["slack_ps"]) / cycles),
                internal_floor_ps=period - internal["slack_ps"] if internal else None,
                pulse_floor_ps=pulse_floor, legal=result["feasible"] and period >= pulse_floor,
                setup_slack_ps=checks["setup"]["slack_ps"], hold_slack_ps=checks["hold"]["slack_ps"],
                internal_slack_ps=internal.get("slack_ps"),
                setup_pin=checks["setup"]["node"], hold_pin=checks["hold"]["node"],
                internal_pin=internal.get("node"))


def build():
    sources = read(HERE / "sources.json")
    for path, expected in sources["evidence"].items():
        require(digest(SKY.parent / path) == expected, f"{path} changed")
    groups = load_pins(sources)
    checks = read(SKY / "pin_checks.json")
    tested = {key.split("_")[0]: int(key.split("_")[1]) for key, record in checks.items()
              if record["expected_latency"] == 2 and record["captures"] == 10000}
    gate_runs = {"dot4_wave": read(GATES / "dot4_unbalanced.json"),
                 "parity_wave": read(GATES / "parity_edges.json")}
    require(not gate_runs["dot4_wave"]["cases"]["tt_3963"]["passed"],
            "missing failed dot product control")
    curves, windows, bits = [], [], []
    for pair in read(SKY / "routed.json"):
        if pair["design"] not in ("parity", "dot4"):
            continue
        for variant in ("pipe", "wave"):
            summary = pair[variant]
            top = summary["top"]
            source = sources["layouts"][top]
            path = SKY / f"{top}.json"
            require(source["sha256"] == summary["sha256"], f"{top} source hashes changed")
            require(digest(path) == summary["sha256"]["timing.json"], f"{top} timing changed")
            if top in gate_runs:
                for key in ("routed.v", "timing.json"):
                    require(gate_runs[top]["inputs"][key] == summary["sha256"][key], key)
            data = read(path)
            for corner in data["corners"]:
                name = corner["name"]
                validate_pins(groups[top, name], corner, summary, source["pulses"][name],
                              data["uncertainty_ps"])
            for scenario in pair["scenarios"]:
                name = scenario["corner"]
                timing = {**data, "corners": [c for c in data["corners"]
                                              if name == "all" or c["name"] == name]}
                reference = scenario["baseline"]["evaluated_period_ps"]
                cycles = 1 if variant == "pipe" else 2
                saved = scenario["baseline" if cycles == 1 else "wave_at_baseline"]
                require(solve(timing, cycles, period_ps=reference) == saved, f"{top} {name}")
                row = window(top, name, timing, source["pulses"], cycles, reference)
                windows.append(row)
                if name == "all":
                    continue
                pins = groups[top, name]
                if top == "dot4_wave":
                    bits.extend(dot4_bits(pins, timing["corners"][0], reference, data["uncertainty_ps"]))
                if top.startswith("parity"):
                    if row["legal"]:
                        curves.extend(envelopes(pins, reference))
                    if top == "parity_wave":
                        period = tested[name.split("_")[0]]
                        test = window(top, name, timing, source["pulses"], cycles, period)
                        require(test["legal"], f"unexpected failed gate point at {period} ps")
                        windows.append(test)
                        curves.extend(envelopes(pins, period))
                        if name.startswith("tt_"):
                            for count in (1, 2):
                                control = window(top, name, timing, source["pulses"], count, 2000)
                                require(control["legal"] == (count == checks["tt_2000"]["expected_latency"]),
                                        "unexpected capture at 2000 ps")
                                windows.append(control)
    return {"envelopes.csv": curves, "windows.csv": windows, "dot4.csv": bits}


def exports():
    for name, rows in build().items():
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        yield name, stream.getvalue()


if __name__ == "__main__":
    for filename, content in exports():
        (HERE / filename).write_text(content)
        print(f"{filename} {content.count(chr(10)) - 1} rows")
