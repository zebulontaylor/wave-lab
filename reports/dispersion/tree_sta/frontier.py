"""Measure the live driver envelope at each logic depth of the routed TT dot products."""

import argparse
from collections import defaultdict
import csv
from graphlib import TopologicalSorter
from io import StringIO
import math

import analyze


def graph(snapshot):
    """Assign each pin to the register bank it follows and count only logic gates."""
    inputs = {pin: [src for _, src, _ in record[3]] for pin, record in snapshot.items()}
    nodes = {}
    for pin in TopologicalSorter(inputs).static_order():
        role, _, _, _, times, *_ = snapshot[pin]
        if role.endswith("_Q"):
            stage = {"launch_Q": 0, "cut_Q": 1, "output_Q": 2}[role]
            depth = 0
        else:
            parents = [nodes[src] for src in inputs[pin]]
            stage, = {p["stage"] for p in parents}
            depth = max(p["depth"] for p in parents) + int(role == "logic")
        early, late = min(times[:2]), max(times[2:])
        lo, hi = math.floor(early), math.ceil(late)
        nodes[pin] = dict(role=role, inputs=inputs[pin], stage=stage, depth=depth,
                          early=early, late=late, lo=lo, hi=hi, span=hi - lo)
    return nodes


def frontiers(nodes):
    """Return the distinct drivers crossing each cut, indexed by stage and depth."""
    last = defaultdict(int)
    for node in nodes.values():
        stage = node["stage"]
        last[stage] = max(last[stage], node["depth"])

    live = defaultdict(set)
    for dst in nodes.values():
        stage = dst["stage"]
        # Keep the D loads beyond the final cut, even on direct Q-to-D wires.
        stop = last[stage] + 1 if dst["role"].endswith("_D") else dst["depth"]
        for src in dst["inputs"]:
            # A wire inside a delay chain crosses no cut. A separate branch
            # from the same source can still cross several.
            for depth in range(nodes[src]["depth"], stop):
                live[stage, depth].add(src)
    return live


def rows(design, nodes, period):
    banks = defaultdict(set)
    for pin, node in nodes.items():
        if node["role"].endswith(("_Q", "_D")):
            banks[node["stage"], node["role"]].add(pin)
    live = frontiers(nodes)

    def measure(stage, point, depth, pins, level=None):
        early = min(pins, key=lambda p: (nodes[p]["early"], p))
        late = min(pins, key=lambda p: (-nodes[p]["late"], p))
        lo, hi = nodes[early]["lo"], nodes[late]["hi"]
        offset = stage * period
        return dict(design=design, stage=stage, point=point, depth=depth, pins=len(pins),
                    bypass_drivers=sum(nodes[p]["depth"] < depth for p in pins) if level else None,
                    delay_drivers=sum(nodes[p]["role"] == "padding" for p in pins) if level else None,
                    early_ps=lo + offset, late_ps=hi + offset, span_ps=hi - lo,
                    early_pin=early, late_pin=late,
                    level_pins=level["pins"] if level else None,
                    level_span_ps=level["span_ps"] if level else None,
                    delta_ps=hi - lo - level["span_ps"] if level else None)

    for level in analyze.levels(design, nodes, period):
        stage, point, depth = level["stage"], level["point"], level["depth"]
        if point != "logic":
            yield measure(stage, point, depth, banks[stage, point])
        if point in ("launch_Q", "cut_Q", "logic"):
            yield measure(stage, "frontier", depth, live[stage, depth], level)


def build():
    sources = analyze.read(analyze.HERE / "sources.json")
    snapshots = analyze.load_snapshot("pins.json.gz", sources)
    layouts = sources["layouts"]
    analyze.require(snapshots.keys() == layouts.keys(), "missing layout")
    period = layouts["cut"]["windows"]["tt_025C_1v80"]["min_period_ps"]
    return [row for design in layouts for row in rows(design, graph(snapshots[design]), period)]


def export():
    data = build()
    stream = StringIO()
    writer = csv.DictWriter(stream, fieldnames=data[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
    return stream.getvalue().encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate frontier.csv")
    args = parser.parse_args()
    path = analyze.HERE / "frontier.csv"
    content = export()
    if args.write:
        path.write_bytes(content)
    else:
        analyze.require(content == path.read_bytes(), "frontier.csv differs from the pin snapshot")
    print(path.name, content.count(b"\n") - 1, "rows", "written" if args.write else "verified")
