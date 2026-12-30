"""Reduce the saved TT propagation and arrival reports to active guard constraints."""

import csv
import json
import re
import sys
from collections import defaultdict
from graphlib import TopologicalSorter
from hashlib import sha256
from itertools import groupby, product
from math import ceil
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
FOUR = LAB / "reports/four_wave"
sys.path[:0] = [str(LAB.parent / "wave-eda"), str(HERE.parent)]
from balance.graph import EDGES, Arc, Graph
from balance.mixed import branches
from balance.pareto import local
from int8.analyze import polarity, require

TT = "tt_025C_1v80"


def read(path):
    return json.loads(path.read_text())


def delays(line):
    """OpenSTA's first and last SDF fields are the early and late arc views."""
    triples = re.findall(r"\(([\d.]+):[\d.]+:([\d.]+)\)", line)
    require(len(triples) in (1, 2), line)
    return [(float(a) * 1000, float(b) * 1000) for a, b in (triples * 2)[:2]]


def graph(name, folder):
    gate = LAB.parent / "wave-physical/build/gate" / name
    manifest = read(gate / "manifest.json")
    sdf = (gate / "tt.sdf").read_bytes()
    require(sha256(sdf).hexdigest() == manifest["annotation"]["tt"]["sdf_sha256"], name)
    require((gate / "tt/paths.tsv").read_bytes() == (folder / "paths.tsv").read_bytes(), name)
    require((gate / "tt/clock.tsv").read_bytes() == (folder / "clock.tsv").read_bytes(), name)
    require(b"(TIMESCALE 1ns)" in sdf, "expected delay units in ns")
    clocks = {}
    for row in (folder / "clock.tsv").read_text().splitlines()[1:]:
        pin, lo, hi = row.split()
        require(lo == hi, pin)
        clocks[pin.replace("/CLK", "/Q")] = float(lo) * 1000
    measured = {}
    for row in (folder / "internal.tsv").read_text().splitlines():
        pin, *vals = row.split()
        for i, edge in enumerate(EDGES):
            measured[pin, edge] = (float(vals[i]) * 1000, float(vals[i + 2]) * 1000)
    inputs = defaultdict(list)
    wires = {}
    cond = None
    for text in sdf.decode().splitlines():
        line = text.strip()
        if line.startswith("(CELLTYPE "):
            kind = line.split('"')[1].removeprefix("sky130_fd_sc_hd__")
        elif line.startswith("(INSTANCE "):
            inst = line.split()[1].rstrip(")")
        elif line.startswith("(INTERCONNECT "):
            _, src, dst, *_ = line.split()
            wires[dst] = src, delays(line)
        elif line.startswith("(COND "):
            cond = int(line[-1])
        elif line.startswith("(IOPATH ") and inst.startswith(("d", "wp_delay_")):
            if kind.startswith("dfxtp_"):
                continue
            _, src, dst, *_ = line.split()
            sink = f"{inst}/{src}"
            driver, wire = wires[sink]
            invert = False if kind == "buf_1" else polarity(kind, cond)
            cond = None
            for i, (lo, hi) in enumerate(delays(line)):
                j = i ^ invert
                arc = Arc((driver, EDGES[j]), sink, lo + wire[j][0], hi + wire[j][1])
                inputs[f"{inst}/{dst}", EDGES[i]].append(arc)
    guard = {p: 20 for p, e in inputs}
    capture = {n + "/D" for n in manifest["middles"] + manifest["captures"]}
    launch = {
        (n + "/Q", e): measured[n + "/Q", e]
        for n in manifest["launches"] + manifest["middles"]
        for e in EDGES
    }
    for pin in capture:
        driver, wire = wires[pin]
        for e, (lo, hi) in zip(EDGES, wire):
            inputs[pin, e].append(Arc((driver, e), pin, lo, hi))
    ends = {}
    with (folder / "paths.tsv").open() as f:
        paths = list(csv.DictReader(f, delimiter="\t"))
    for r in paths:
        key = r["pin"], r["edge"]
        checks = ends.setdefault(key, [float(r["capture_latency_ps"]), None, None])
        checks[1 if r["sense"] == "max" else 2] = max(0, ceil(float(r["margin_ps"])))
    g = Graph(TT, launch, inputs, guard, ends, 20)
    require(set(ends) == {(p, e) for p in capture for e in EDGES}, "incomplete capture set")
    require(len(paths) == 2 * len(ends), "expected early and late checks")
    times = g.arrivals([])
    residuals = [abs(times[k][i] - measured[k][i]) for k in times if k[0] in guard for i in (0, 1)]
    for r in paths:
        key = r["pin"], r["edge"]
        i = int(r["sense"] == "max")
        arrival = float(r["arrival_ps"])
        residuals.append(abs(times[key][i] - arrival))
        measured.setdefault(key, [None, None])[i] = arrival
    require(max(residuals) < 0.008, f"{name} TT arrival mismatch")
    return g, clocks, measured


def edited(g, delta):
    """Use the same chain order and first-stage estimates as local.recheck."""
    tag = f"mid15_plus{delta}" if delta else "mid15"
    plan = read(FOUR / "plans" / (tag + ".json"))
    counts = defaultdict(lambda: [0] * len(local.CELLS))
    for e in plan["edits"]:
        idx = local.CELLS.index(e["cell"].removeprefix(local.PREFIX))
        require(not any(counts[e["sink"]][idx:]) and not e.get("also"), tag)
        counts[e["sink"]][idx] = e["count"]
    terms = []
    for pin, ns in counts.items():
        for (r, f), stages in groupby(local.stages(ns)):
            terms.append((pin, len(list(stages)), {"rise": r, "fall": f}))
    return g.edited(terms)


def prune(rows, reserve=0):
    """Keep any affine cost that can bind between 0 and 5% variation."""

    def high(row):
        return 20 * row[1] + row[2]

    kept = []
    for r in sorted(set(rows), key=lambda r: (r[1], high(r), r), reverse=True):
        if not any(k[1] >= r[1] + reserve and high(k) >= high(r) + 20 * reserve for k in kept):
            kept.append(r)
    return kept


def constraints(g, clocks, measured=None):
    """Propagate extreme paths as affine lines in fs, with negated early arrivals."""

    def fs(v):
        return round(v * 1000)

    times = {}
    order = TopologicalSorter({v: {a.source for a in arcs} for v, arcs in g.inputs.items()})
    for v in order.static_order():
        for i, sign in enumerate((-1, 1)):
            if v in g.launch:
                value = fs(g.launch[v][i])
                rows = [(v[0], sign * value, value - fs(clocks[v[0]]))]
            else:
                rows = []
                for a in g.inputs[v]:
                    cost = fs(a.late if i else a.early)
                    for pin, val, slope in times[a.source, i]:
                        rows.append((pin, val + sign * cost, slope + cost))
            times[v, i] = prune(rows)
            if measured is not None and len(times[v, i]) == 1:
                # The original TT arrivals avoid cumulative rounding of SDF arcs.
                pin, _, _ = times[v, i][0]
                value = fs(measured[v][i])
                times[v, i] = [(pin, sign * value, value - fs(clocks[pin]))]

    uncertainty = fs(g.uncertainty)
    out = defaultdict(list)
    for (pin, edge), (latency, s, h) in g.endpoints.items():
        section = 1 if pin.startswith("m") else 2
        for i, kind, offset in [
            (0, "hold", fs(latency) + fs(h)),
            (1, "setup", fs(s) - fs(latency)),
        ]:
            for _, val, slope in times[(pin, edge), i]:
                out[f"{kind}{section}"].append(
                    (pin + ":" + edge, val + offset + uncertainty, slope)
                )

    def arrivals(pin, i):
        return [r for edge in EDGES for r in times[(pin, edge), i]]

    for pin in g.guard:
        for (_, e, se), (_, l, sl) in product(arrivals(pin, 0), arrivals(pin, 1)):
            out["internal"].append((pin, e + l + uncertainty + fs(g.guard[pin]), se + sl, e, se))
    for sink, arcs in branches(g).items():
        if arcs[0][0] in g.endpoints:
            continue
        source = arcs[0][1].source[0]
        if sink.startswith("wp_delay_"):
            # Noninverting delay cell. Only the opposite edge can cancel its output.
            pairs = (
                (times[(source, EDGES[1 - i]), 0], times[(sink[:-1] + "X", edge), 1], 0)
                for i, edge in enumerate(EDGES)
            )
        else:
            pairs = [(arrivals(source, 0), arrivals(source, 1), max(fs(a.late) for _, a in arcs))]
        for early, late, cost in pairs:
            for (_, e, se), (_, l, sl) in product(early, late):
                out["branch"].append((sink, e + l + cost + uncertainty, se + sl + cost))
    # Internal early and late edges round separately, adding up to two ps.
    return {k: prune(rows, 2000 if k == "internal" else 0) for k, rows in sorted(out.items())}


def direct():
    path = LAB.parent / "wave-physical/build/gate/fw4_direct/timing.json"
    route = read(FOUR / "data/direct_route.json")
    require(sha256(path.read_bytes()).hexdigest() == route["sha256"]["timing.json"], path)
    timing = read(path)
    require(timing["uncertainty_ps"] == 20, path)
    ends = next(c["endpoints"] for c in timing["corners"] if c["name"] == TT)
    require(len(ends) == 80, path)
    return {
        "setup": max(ends, key=lambda r: r["late_ps"] + max(0, r["setup_ps"])),
        "hold": min(ends, key=lambda r: r["early_ps"] - max(0, r["hold_ps"])),
        "signed_hold_ps": min(r["early_ps"] - r["hold_ps"] - 20 for r in ends),
    }


def extract():
    root = LAB / "build/four_wave"
    g, clocks, measured = graph("fw4_mid21", root / "fw4_mid21/guard" / TT)
    models = {"fw4_mid21": constraints(g, clocks, measured)}
    g, clocks, _ = graph("compact_cut15", root / "fw4_mid15/sta" / TT)
    for delta in (0, 200, 400):
        models[f"mid15_{delta}"] = constraints(edited(g, delta), clocks)
    trial = read(
        LAB.parent / "wave-physical/build/trials/compact_cut15/route/tiledcompact_pipe/trial.json"
    )
    models["seed_clock_ps"] = trial["windows"][TT]["pulse_floor_ps"]
    models["direct"] = direct()
    return models


if __name__ == "__main__":
    print(json.dumps(extract(), indent=2))
