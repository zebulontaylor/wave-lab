"""Bind extracted adder pulses to the cells and masks in its Magic drawing."""

from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
import json

from reports.surfing.check.decode import require
from reports.surfing.check.verify import unique, verify_macro
from surfing.arithmetic import add2
from surfing.macro import route, run


@lru_cache(maxsize=2)
def drawing(links=2):
    """Store rectangles as nanometers in the original lower-left coordinate system."""
    layout = route.Adder(links=links)
    layers = defaultdict(list)
    for layer, *coords in layout.rects:
        layers[layer].extend(coords)
    cells = {}
    for name, (kind, x, row, _) in layout.placement.items():
        cell, pins, _ = layout.instances[name]
        if kind == "surf_rx":
            probes = [pins["q"]]
        elif kind == "surf_tx":
            probes = [pins["one"], pins["zero"]]
        elif kind == "surf_tap":
            probes = [pins["y"]]
        elif kind.startswith("inv"):
            probes = [pins["out"]]
        else:
            probes = [pins["yt"], pins["yf"]]
        cells[name] = dict(kind=kind, x=x, y=row*route.HEIGHT, width=cell.width, pins=probes,
                           low=pins.get("in", "").startswith(("clk", "fclk")))
    routes = {}
    for net, (lane, tracks) in layout.routes.items():
        # Follow each metal 2 access point up metal 3 to the common metal 4 track.
        legs = [[x, y, via, y, via, lane]
                for (x, y, *_), via in zip(layout.terminals[net], tracks, strict=True)]
        if min(tracks) < max(tracks):
            legs.append([min(tracks), lane, max(tracks), lane])
        routes[net] = legs
    return dict(hash=sha256(layout.script().encode()).hexdigest(), layers=layers, cells=cells,
                routes=routes,
                labels={k: [x, y] for k, (_, x, y) in layout.labels.items()},
                width=layout.width, pitch=route.HEIGHT, height=len(layout.rows)*route.HEIGHT+340)


def waveforms(data, layout):
    """Match launches by measured stage order, including active-low inverter outputs."""
    edge = data["edges"]
    activity = {}
    for name, cell in layout["cells"].items():
        signals = cell["pins"]
        probe = signals[0]
        if cell["kind"] == "surf_rx":
            activity[name] = sorted(edge[probe]["rise_ps"] + edge[probe]["fall_ps"])
            continue
        if cell["low"]:
            pairs = zip(edge[probe]["fall_ps"], edge[probe]["rise_ps"], strict=True)
            intervals = [(a, b, probe) for a, b in pairs]
        else:
            intervals = add2.events(data, signals)
        activity[name] = intervals
    return activity


def verify(path, data):
    args = data["deck_args"]
    require(args["links"] in (2, 5), "unknown extracted layout")
    eight = args["links"] == 5
    file = "eight.json" if eight else "results.json"
    report = json.loads((path.parent.parent / file).read_bytes(), object_pairs_hook=unique)
    layout = drawing(args["links"])
    geometry = report["geometry"]
    require(layout["hash"] == geometry["drawing_sha256"], "adder layout differs from extracted drawing")
    require(geometry["cells"] == len(layout["cells"])
            and geometry["footprint_um2"] == round(layout["width"] * layout["height"] / 1e6, 4),
            "cell count or adder dimensions differ")
    trial, = [r for r in report["runs"] if r["name"] == args["name"]]
    require(trial["passed"] and trial["trace_sha256"] == sha256(path.read_bytes()).hexdigest(),
            "missing or changed passing measurement for extracted adder")
    canonical = json.loads((route.HERE / file).read_bytes(), object_pairs_hook=unique)
    require(trial in canonical["runs"], "extracted adder measurements differ from archive")
    summary = verify_macro(data, args["corner"], eight=eight)
    summary.update(q_window_ps=trial["q_window_ps"], energy_pj=trial["supply_energy_pj_per_launch"])
    activity = waveforms(data, layout)
    return summary, activity, dict(layout, area=geometry["footprint_um2"]), trial["samples_sha256"]
