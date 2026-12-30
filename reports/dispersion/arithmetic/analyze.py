"""Check archived arithmetic pulses and measure arrival spread in picoseconds."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SURF = HERE.parents[3] / "wave-physical/surfing"
sys.path[:0] = [str(SURF.parent), str(HERE.parents[1] / "surfing")]
from check.decode import require
from check.macro import verify_controls
from check.spice import verify_spice
from surfing.arithmetic import add2
from surfing.review import adder, phase, replay


def read(path):
    return json.loads((SURF / path).read_bytes())


def span(times):
    return round(max(times) - min(times), 4)


def adder_rows(report):
    """Use each wave's own root schedule, even when the clock circuit is absent."""
    adder.check(report)
    for corner, modes in report["runs"].items():
        for fast, run in modes.items():
            args = adder.arguments(corner, fast == "on")
            for launch, (inputs, outputs) in enumerate(zip(run["input_rise_ps"], run["rise_ps"], strict=True)):
                root = 500 + launch * args["period"]
                for bit, rise in zip(add2.OUTPUTS, outputs, strict=True):
                    yield dict(corner=corner, fast=fast, launch=launch, bit=bit,
                               phase_ps=inputs[0] - root, arrival_ps=round(rise - root, 4),
                               latency_ps=round(rise - inputs[0], 4))


def stage_rows(corner, trace):
    """Measure each gate over all 16 words and all gates within each word."""
    roots = trace["edges"]["clk"]["rise_ps"]
    times = {}
    for level, (gates, tap) in enumerate(zip(add2.stages(7), trace["pins"]["taps"], strict=True), 1):
        names = [gate[0] for gate in gates]
        fast = trace["edges"][tap]["rise_ps"]
        for name in names:
            pulses = add2.events(trace, add2.rails(name))
            times[name] = [round(rise - root, 4) for (rise, _, _), root in zip(pulses, roots, strict=True)]
        rows = [times[name] for name in names]
        local = [arrival - (edge - root) for row in rows
                 for arrival, edge, root in zip(row, fast, roots, strict=True)]
        yield dict(corner=corner, level=level, cells=len(gates), launches=len(roots),
                   root_span_ps=span([t for row in rows for t in row]), local_span_ps=span(local),
                   max_node_span_ps=max(span(row) for row in rows),
                   max_wave_span_ps=max(span(wave) for wave in zip(*rows, strict=True)))


def vote_rows(corner, trace):
    """The second agreeing input enables the carry, even if a third arrives later."""
    roots = trace["edges"]["clk"]["rise_ps"]
    majority = next(g for g in add2.stages(7)[-2] if g[1] == "smaj")
    output, _, *inputs = majority
    pulses = {name: add2.events(trace, add2.rails(name)) for name in (*inputs, output, "s2")}
    for launch, (word, root) in enumerate(zip(trace["source"]["words"], roots, strict=True)):
        gen, _, rail = pulses[output][launch]
        matched = sorted(pulses[name][launch][0] for name in inputs
                         if pulses[name][launch][2][-1] == rail[-1])
        ready = matched[1]
        yield dict(corner=corner, launch=launch, a=word & 3, b=word >> 2, votes=len(matched),
                   carry=int(rail.endswith("t")), ready_ps=round(ready - root, 4),
                   delay_ps=round(gen - ready, 4), gen_ps=round(gen - root, 4),
                   s2_ps=round(pulses["s2"][launch][0] - root, 4))


def macro_rows(report):
    """Pair the two transmitter threshold shifts on the extracted five-stage adder."""
    verify_controls(report)
    groups = [add2.INPUTS] + [[gate[0] for gate in row] for row in add2.stages(2)]
    for fast in ("on", "off"):
        early, late = (read(f"macro/traces/{fast}_{setting}.json") for setting in ("early", "late"))
        roots = early["edges"]["clk"]["rise_ps"]
        for level, (names, tap) in enumerate(zip(groups, early["pins"]["taps"], strict=True)):
            taps = [trace["edges"][tap]["rise_ps"] for trace in (early, late)]
            for signal in names:
                left, right = (add2.events(trace, add2.rails(signal)) for trace in (early, late))
                for launch, (a, b, root, t0, t1) in enumerate(zip(left, right, roots, *taps, strict=True)):
                    require(a[2] == b[2], f"{signal} launch {launch} changed polarity")
                    shift = b[0] - a[0]
                    yield dict(fast=fast, level=level, launch=launch, signal=signal,
                               early_ps=round(a[0] - root, 4), late_ps=round(b[0] - root, 4),
                               shift_ps=round(shift, 4), tap_shift_ps=round(t1 - t0, 4),
                               relative_shift_ps=round(shift - (t1 - t0), 4))


def tile_rows(report, samples):
    """Pair homologous gates within a single launch, keeping the failed control visible."""
    phase.check(report)
    source = report["source"]
    loaded, reference = report["paths"][0], report["paths"][3]
    for fast in ("on", "off"):
        mode = fast + "_loaded"
        case = report["cases"][mode]
        require(bool(case["failure"]) == (fast == "off"), f"unexpected {mode} status")
        replay.replay(samples[mode], report, mode)
        rows = case["rows"]
        for level, (left, right) in enumerate(zip(loaded, reference, strict=True)):
            for x, y in zip(left, right, strict=True):
                for launch, (a, b) in enumerate(zip(rows[str(x)], rows[str(y)], strict=True)):
                    require(a[4] == b[4], f"mismatched rails at level {level} launch {launch}")
                    root = 1000 * (source["rise_ps"] + launch * source["period_ps"])
                    gap, tap, relative = phase.diff(b, a)
                    yield dict(fast=fast, level=level, launch=launch, loaded_node=x, reference_node=y,
                               loaded_ps=(a[0] - root) / 1000, reference_ps=(b[0] - root) / 1000,
                               gap_ps=gap / 1000, tap_gap_ps=tap / 1000, relative_gap_ps=relative / 1000)


def tile_levels(corner, trace):
    """Use the full-tree extrema, checking both boundary levels against their pulses."""
    verify_spice(trace, "tile", corner, rev="grouped")
    roots = trace["edges"]["clk"]["rise_ps"]
    levels = trace["levels"]
    for key, stage in (("inputs", levels[0]), ("outputs", levels[-1])):
        delays = [rise - root for row, root in zip(trace[key], roots, strict=True)
                  for rise in row["rise_ps"]]
        require([round(min(delays), 3), round(max(delays), 3)] == stage["data_delay_ps"],
                f"{corner} {key} range disagrees with the recorded arrivals")
    for stage in levels:
        yield dict(corner=corner, level=stage["level"], cells=stage["count"], launches=len(roots),
                   root_span_ps=span(stage["data_delay_ps"]), local_span_ps=span(stage["data_minus_fast_ps"]),
                   tap_span_ps=span(stage["fast_delay_ps"]))


def tables():
    result = dict(adder=list(adder_rows(read("review/adder.json"))),
                  macro=list(macro_rows(read("macro/results.json"))),
                  tile=list(tile_rows(read("review/phase_tile_grouped.json"), read("review/tile_samples.json"))),
                  levels=[], votes=[], tile_levels=[])
    runs = {r["name"]: r for r in read("arithmetic/results.json")["runs"]}
    for corner, suffix in (("tt", ""), ("ff", "_ff"), ("ss", "_ss")):
        name = f"{corner}_links"
        path = f"arithmetic/traces/{name}.json"
        trace = read(path)
        require(runs[name]["passed"] and runs[name]["trace_sha256"] == sha256((SURF / path).read_bytes()).hexdigest(),
                f"unverified {name} trace")
        verify_spice(trace, "add2", corner, linked=True)
        result["levels"].extend(stage_rows(corner, trace))
        result["votes"].extend(vote_rows(corner, trace))
        result["tile_levels"].extend(tile_levels(corner, read(f"tile/grouped/tile{suffix}.json")))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate the CSV files instead of checking them")
    args = parser.parse_args()
    for name, rows in tables().items():
        buffer = StringIO()
        writer = csv.DictWriter(buffer, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        path = HERE / f"{name}.csv"
        if args.write:
            path.write_text(buffer.getvalue())
        else:
            require(path.read_text() == buffer.getvalue(), f"stale {path.name}")
        print(f"{path.name}  {len(rows)} rows")


if __name__ == "__main__":
    main()
