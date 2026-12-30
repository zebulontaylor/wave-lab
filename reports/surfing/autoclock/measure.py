"""Measure gated clock delivery, launch/return order and idle settling."""

import argparse
from bisect import bisect_left
from collections import defaultdict
import json
import sys
from pathlib import Path
import re
from tempfile import TemporaryDirectory

if __package__:
    from . import stage, transient
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from autoclock import stage, transient

from surfing.reference.measure import band
from surfing.sync import check as timing
from surfing.tile.measure import check_pair, expected, span
from surfing.tile.run import graph, rail
from surfing.tile.trace import edges, events, payload_sha256, read_raw, rising, widths

LIMITS = stage.PHYSICAL / "surfing/sync/limits.json"
# Pinned transistor translation shared by the unloaded and loaded gate probes.
GATE_SHA = "691b6848caa18bb559d260695300f2c86038989d31c8689dc99a276a559574f3"


def budgets(tag, plan):
    bounds = json.loads(LIMITS.read_text())[tag+"_tree"]
    limits = timing.budgets(plan["period_ps"], bounds)
    for phase, width in (("high", plan["high_ps"]), ("low", plan["period_ps"] - plan["high_ps"])):
        limits["clock_"+phase] = bounds["min_"+phase] + 20 + stage.screen.error(width, 5, 1000)
    return bounds, limits


def margins(tag, plan, measured):
    bounds, limits = budgets(tag, plan)
    slack = {k: measured[k][0]-bound for k, bound in limits.items() if k in measured}
    for signal in ("clock", "data"):
        if signal+"_slew" not in measured:
            continue
        lo, hi = measured[signal+"_slew"]
        slack[signal+"_slew"] = min(lo-bounds["min_slew_ps"], bounds["max_"+signal+"_slew_ps"]-hi)
    return {k: round(v, 3) for k,v in slack.items()}


def results(plan):
    """The output register sees the old latch value on two fill cycles."""
    return [0, 0] + [graph.reference("tile", w) & 1 for w in plan["words"][:-2]]


def check_clocks(d, traces, time, volts, metrics):
    tree, plan, vdd = d["clock"], d["source"], d["supply_v"]
    period, physical = plan["period_ps"], plan["launch_ps"]
    raw = traces["raw"]
    if rising(raw) != plan["raw_ps"] or widths(raw) != [plan["high_ps"]]*len(plan["raw_ps"]):
        raise ValueError("raw clock differs from CAE timing")
    sta = stage.screen.read(stage.screen.HERE/"gate.json")
    config = sta["ss_trim" if d["corner"] == "ss" else d["corner"]]["sta"]
    for i, name in enumerate(("launch_enable", "drained")):
        previous = i
        changes = []
        for row in plan["changes"]:
            if row[i+1] != previous:
                changes.append((row[0]+config[name]["arrival_ps"], row[i+1]))
                previous = row[i+1]
        if timing.transitions(traces[name]) != changes:
            raise ValueError(f"{name} differs from delayed bridge events")
    permit = traces["permit"]
    if len(widths(permit)) != 2:
        raise ValueError("expected one gate permit per burst")
    for start, length in zip(rising(permit), widths(permit)):
        stop = start+length
        for edge in (start, stop):
            idx = bisect_left(plan["raw_ps"], edge)
            metrics["permit_lead"].append(plan["raw_ps"][idx]-edge)
    admitted = [edge for edge in plan["raw_ps"] if any(a < edge < b for a,b in zip(
        rising(permit), permit["fall_ps"], strict=True))]
    if admitted != physical:
        raise ValueError("unexpected launch permit across a raw edge")

    for pin in ["clk", *tree["leaves"]]:
        data = traces[pin]
        for level in (.1,.2,.5,.8,.9):
            points = edges(time, volts[pin], level*vdd)
            if len(widths(points)) != len(physical) or min(widths(points)) <= 0:
                raise ValueError(f"extra, runt or missing pulse at {pin}, {level} VDD")
        kind = "gate" if pin == "clk" else "clock"
        delay = [a-b for a,b in zip(rising(data), physical, strict=True)]
        if min(delay) <= 0 or max(delay) >= period:
            raise ValueError(f"clock outside the launch slot at {pin}")
        metrics[kind+"_delay"].extend(delay)
        metrics[kind+"_high"].extend(widths(data))
        # Exclude the parked interval from the low-phase range.
        metrics[kind+"_low"].extend(r-f for i, (r,f) in enumerate(zip(
            rising(data)[1:], data["fall_ps"][:-1], strict=True))
            if i != plan["useful"][0]+2)
        metrics[kind+"_slew"].extend(timing.slews(time, volts[pin], vdd))


def check_quiet(plan, time, volts, vdd, dynamic):
    """Find the last 10% crossing in each burst, including the three held words."""
    n = plan["useful"][0] + 3
    clocks = plan["launch_ps"]
    tail = []
    for start, end in ((clocks[n-1], clocks[n]), (clocks[-1], plan["stop_ps"])):
        a, b = bisect_left(time, start), bisect_left(time, end)
        last = a
        for node in dynamic:
            k = b-1
            while k > last and volts[node][k] < .1*vdd:
                k -= 1
            last = max(k, last)
        tail.append(round(time[last+1] - start, 3))
    return tail


def check_pulses(d, traces, time, volts, metrics):
    plan, vdd, tree = d["source"], d["supply_v"], d["clock"]
    truth = [expected(d["graph"], w) for w in plan["words"]]
    waves = {}
    dynamic = ["clk", *tree["leaves"]]
    for pin in [f"b{i}_src" for i in range(4)]:
        if len(widths(traces[pin])) != len(truth):
            raise ValueError(f"missing spine launch at {pin}")
        dynamic.append(pin)
    for i in d["active"]:
        pair = rail(i)
        pulses = waves[i] = events(pair, traces)
        if [p[2] for p in pulses] != [v[i] for v in truth]:
            raise ValueError(f"incorrect or missing pulse on {pair}")
        _, gap = check_pair(pair, pulses, volts, time, vdd)
        metrics["rail_gap"].append(gap)
        metrics["rail_width"].extend(p[1] for p in pulses)
        for pin in [*pair, f"f{i}"]:
            if pin[0] == "f" and len(widths(traces[pin])) != len(truth):
                raise ValueError(f"wrong assist pulse count at {pin}")
            if min(traces[pin]["peak_v"], default=vdd) < .9*vdd:
                raise ValueError(f"pulse below 90% VDD at {pin}")
            dynamic.append(pin)
    output = d["graph"]["outputs"][0]
    for j in range(1,len(truth)):
        if j == plan["useful"][0]+3:
            continue
        # Positive when all of launch j's TX pulses have risen before the
        # last arithmetic rail from launch j-1 reaches half supply.
        metrics["tx_before_prior_output"].append(
            waves[output][j-1][0] - max(waves[i][j][0] for i in d["tx"]))
        first = min(waves[i][j][0] for i in d["tx"])
        last = max(t+width for t,width,_ in (wave[j-1] for wave in waves.values()))
        metrics["between_words"].append(first-last)
    return waves, check_quiet(plan, time, volts, vdd, dynamic)


def check_banks(d, traces, time, volts, metrics):
    plan, tree, vdd = d["source"], d["clock"], d["supply_v"]
    period, words = plan["period_ps"], plan["words"]
    launch = plan["launch_ps"]
    # The bridge retires a result on the next raw edge. Enforce both
    # that deadline and the synchronous fixture's gated-root read point.
    reads = [min(root+.9*period, raw+period-20) for root,raw in zip(
        rising(traces["clk"]), launch, strict=True)]
    if timing.transitions(traces["clear"]) != [(115,0)] or volts["q0"][0] > .1*vdd:
        raise ValueError("receiver failed to clear")
    for bit, leaf in enumerate(tree["launch"]):
        ext, q = f"ext{bit}", f"d{bit}"
        levels = [(w >> bit) & 1 for w in words]
        changes = [(launch[i]-period//5,v) for i,v in enumerate(levels) if i and levels[i-1] != v]
        if timing.transitions(traces[ext]) != changes:
            raise ValueError(f"wrong external drive for {ext}")
        clocks = rising(traces[leaf])
        metrics["data_slew"].extend(timing.slews(time, volts[ext], vdd))
        timing.check_changes(q, traces[q], levels, clocks, reads)
        if bit in d["tx"]:
            active = timing.transitions(edges(time, volts[f"f{bit}"], .1*vdd))
            if [v for _,v in active] != [1,0]*len(words):
                raise ValueError(f"wrong TX timing pulse count at {bit}")
        for j, want in enumerate(levels):
            val, start, end = band(time, volts[ext], clocks[j], vdd)
            got, ready, until = band(time, volts[q], reads[j], vdd)
            if val != want or got != want:
                raise ValueError(f"launch {j} bit {bit} expected {want}, D={val}, Q={got}")
            metrics["input_setup"].append(clocks[j]-start)
            metrics["input_hold"].append(end-clocks[j])
            if bit in d["tx"]:
                metrics["tx_lead"].append(active[2*j][0]-ready)
                metrics["tx_trail"].append(until-active[2*j+1][0])

    levels = results(plan)
    clocks = rising(traces[tree["capture"][0]])
    metrics["data_slew"].extend(timing.slews(time, volts["q0"], vdd))
    captured = []
    for j, edge in enumerate(clocks):
        val, start, end = band(time, volts["q0"], edge, vdd)
        q, settled, until = band(time, volts["out0"], reads[j], vdd)
        captured.append([val, q])
        metrics["setup"].append(edge-start)
        metrics["hold"].append(end-edge)
        metrics["before_read"].append(reads[j]-settled)
        if until < launch[j]+period:
            raise ValueError(f"result {j} changed before consumption")
    # All other capture flops have grounded D. Verify they stay low after fill.
    for bit in range(1,40):
        if max(volts[f"out{bit}"][bisect_left(time, reads[0])-1:]) > .1*vdd:
            raise ValueError(f"unexpected change at inactive capture Q {bit}")
    return captured, levels, clocks, reads


def measure(d, work):
    plan = d["source"]
    if (work / "run.sp").read_text() != d["deck"] or json.loads((work / "schedule.json").read_text()) != plan:
        raise ValueError("changed deck or schedule")
    log = (work / "run.log").read_text().lower()
    version = re.search(r"(ngspice-\S+) done", log)
    if not version or any(s in log for s in ("warning", "error", "aborted")):
        raise ValueError("check SPICE diagnostics")
    # Rebuild the included pulse and register models using the same pinned
    # input cards. A matching run.sp alone does not bind its includes.
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        transient.run.stage_deck(d, root)
        transient.registered.hd.stage(root, d["corner"])
        files = {p.name: stage.digest(p) for p in sorted(root.iterdir())}
    files["gate.spice"] = GATE_SHA
    for name, checksum in files.items():
        if stage.digest(work/name) != checksum:
            raise ValueError(f"changed SPICE input {name}")
    raw = work/"trace.raw"
    time, volts = read_raw(raw, plan["stop_ps"])
    traces = {pin:edges(time, data, d["supply_v"]/2) for pin,data in volts.items()}
    report = dict(tag=d["corner"], simulator=version[1], step_ps=d["step_ps"],
                  samples_sha256=payload_sha256(raw), sha256=files,
                  launches=plan["useful"], source_gap_ps=plan["source_gap_ps"],
                  replay_gap_ps=plan["replay_gap_ps"], errors=[])
    metrics = defaultdict(list)
    try:
        check_clocks(d, traces, time, volts, metrics)
    except ValueError as exc:
        report["errors"].append(str(exc))
    pulses = None
    try:
        waves, tail = check_pulses(d, traces, time, volts, metrics)
        pulses = waves[d["graph"]["outputs"][0]]
        report.update(last_tx_ps=[max(waves[i][j][0] for i in d["tx"]) for j in range(len(pulses))],
                      first_tx_ps=[min(waves[i][j][0] for i in d["tx"]) for j in range(len(pulses))],
                      last_fall_ps=[round(max(t+width for t,width,_ in
                                         (wave[j] for wave in waves.values())), 3)
                                    for j in range(len(pulses))],
                      output_ps=[p[0] for p in pulses], rail=[p[2] for p in pulses])
        report["tail_ps"] = tail
        if max(tail) > 3*plan["period_ps"]:
            report["errors"].append("tail exceeds three periods after the final drain edge")
    except ValueError as exc:
        report["errors"].append(str(exc))
    try:
        captured, want, clocks, reads = check_banks(d, traces, time, volts, metrics)
        report.update(leaf_ps=clocks, read_ps=[round(x,3) for x in reads],
                      receiver=[item[0] for item in captured], captured=[item[1] for item in captured])
        for j, ((val, q), bit) in enumerate(zip(captured, want, strict=True)):
            if val != bit or q != bit:
                report["errors"].append(f"cycle {j} expected {bit}, latch={val}, Q={q}")
                break
        timing.check_changes("out0", traces["out0"], want, clocks, reads)
        if pulses is not None:
            timing.check_changes("q0", traces["q0"], want, [0,0,*[p[0] for p in pulses[:-2]]], clocks)
    except ValueError as exc:
        report["errors"].append(str(exc))
    report["measured_ps"] = {key:span(v) for key,v in metrics.items() if v}
    _, needed = budgets(d["corner"], plan)
    report["slack_ps"] = margins(d["corner"], plan, report["measured_ps"])
    if set(report["slack_ps"]) != {*needed, "clock_slew", "data_slew"}:
        report["errors"].append("incomplete timing coverage")
    for k,v in report["slack_ps"].items():
        if v < 0:
            report["errors"].append(f"negative {k} margin {v} ps")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", choices=stage.TAGS)
    parser.add_argument("logs", type=Path)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    data = transient.from_cae(args.logs)["cases"][args.tag]
    d = transient.design(args.tag, data["bursts"])
    report = measure(d, args.work)
    (args.work/"results.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
    print(report.get("slack_ps"), report["errors"])
    raise SystemExit(int(bool(report["errors"])))
