"""Associate dual-rail events with their intended pulse and measure each join."""

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import csv
import gzip
from hashlib import sha256
import io
from itertools import combinations
import json
from pathlib import Path
import re

from bench import (CAPTURE, CASES, EXTRA, GRAPH, LEAD, PERIOD, PHYS,
                   Case, design, inputs, run)
from surfing.reference.measure import band
from surfing.sync.check import budgets, check_changes, slews
from surfing.tile.measure import Reject, check_q, expected, measure
from surfing.tile.trace import edges, events, payload_sha256, read_raw, widths

VDD = 1.8
NODES = {g["id"]: g for g in GRAPH["nodes"]}


def fmt(x):
    return round(x, 3)


def interval(values):
    return [fmt(min(values)), fmt(max(values))]


def width(values):
    return fmt(max(values)-min(values))


def low_edges(time, volts, a, b):
    """Find the two 10% edges enclosing this specific half-supply pulse."""
    low = .1*VDD
    while a and volts[a-1] >= low:
        a -= 1
    while b < len(time) and volts[b] >= low:
        b += 1
    if not a or b >= len(time):
        raise ValueError("pulse outside the recorded low interval")

    def at(k):
        f = (low-volts[k-1])/(volts[k]-volts[k-1])
        return time[k-1]+f*(time[k]-time[k-1])
    return at(a), at(b)


def classify(time, signals, traces, pins, centers, roots, index, level, kind, tag, truth):
    """Keep one slot per word. A missing crossing must not retag the next pulse."""
    trains = events(pins, traces)
    slots = [[] for _ in roots]
    for t, pulse, bit in trains:
        candidates = [j for j, center in enumerate(centers) if abs(t-center) < PERIOD/2]
        if len(candidates) != 1:
            raise ValueError(f"{pins} rise at {t} ps outside a unique slot")
        slots[candidates[0]].append((t, pulse, bit))
    if any(max(signals[n][0], signals[n][-1]) > .1*VDD for n in pins):
        raise ValueError(f"{pins} incomplete reset at trace boundary")
    last = 0
    for j, group in enumerate(slots):
        want = truth[j][index]
        center = centers[j]
        if len(group) > 1:
            raise ValueError(f"extra event at {pins} launch {j}")
        row = dict(case=tag, level=level, kind=kind, gate=index, launch=j, bit=want,
                   actual=None, arrival_ps=None, width_ps=None, peak_v=None,
                   tap_ps=fmt(center-roots[j]), status="missing", rise10_ps=None,
                   fall10_ps=None)
        if group:
            t, duration, bit = group[0]
            a, b = bisect_left(time, t), bisect_right(time, t+duration)
            active, quiet = signals[pins[1-bit]], signals[pins[bit]]
            reset = any(max(active[k], quiet[k]) < .1*VDD for k in range(last, a))
            last = b
            peak = max(active[a:b])
            if bit != want:
                status = "polarity"
            elif not reset or max(quiet[a:b]) >= .5*VDD:
                status = "reset"
            elif peak < .9*VDD:
                status = "runt"
            else:
                status = "pass"
            rise, fall = low_edges(time, active, a, b)
            row.update(actual=bit, arrival_ps=fmt(t-roots[j]), width_ps=duration,
                       rise10_ps=fmt(rise-roots[j]), fall10_ps=fmt(fall-roots[j]),
                       peak_v=round(peak, 5), status=status)
        else:
            a = bisect_left(time, center-PERIOD/2)
            b = bisect_left(time, center+PERIOD/2)
            row.update(peak_v=round(max(signals[pins[1-want]][a:b]), 5))
        yield row


def screen_cut(case, time, signals, traces, rows, truth):
    limits = json.loads((PHYS/"surfing/sync/limits.json").read_bytes())["tt"]
    checks = budgets(PERIOD, limits)
    clocks = [t+CAPTURE for t in case.roots]
    if traces["mid"]["rise_ps"] != clocks or traces["restart"]["rise_ps"] != [t+LEAD for t in clocks]:
        raise ValueError("wrong register phase")
    if (signals["clear"][0] < .9*VDD or traces["clear"]["rise_ps"]
            or traces["clear"]["fall_ps"] != [115.]):
        raise ValueError("unexpected SR clear")
    metrics = defaultdict(list)
    metrics["clock_high"] = widths(traces["mid"])
    metrics["clock_low"] = [b-a for a,b in zip(traces["mid"]["fall_ps"][:-1], clocks[1:], strict=True)]
    metrics["clock_slew"] = slews(time, signals["mid"], VDD)
    problems = []
    reads = [t+320 for t in clocks]
    mid = {(r["gate"], r["launch"]): r["arrival_ps"] for r in rows if r["kind"] == "gate" and r["gate"] in case.bank}
    for i in case.bank:
        din, q, cmd = f"md{i}", f"mq{i}", f"cmd{i}"
        values = [bits[i] for bits in truth]
        if signals[din][0] > .1*VDD:
            problems.append(f"{din} started high")
        metrics["data_slew"].extend(slews(time, signals[din], VDD))
        launch = edges(time, signals[cmd], .1*VDD)
        if (signals[cmd][0] >= .1*VDD or len(widths(launch)) != len(clocks)
                or any(w <= 0 for w in widths(launch))):
            raise ValueError(f"invalid TX command count or width on {cmd}")
        for j, t in enumerate(clocks):
            bit, left, right = band(time, signals[din], t, VDD)
            out, start, end = band(time, signals[q], reads[j], VDD)
            if bit != values[j] or out != values[j]:
                problems.append(f"{din} launch {j} expected {values[j]}, D={bit} Q={out}")
            metrics["setup"].append(t-left)
            metrics["hold"].append(right-t)
            metrics["tx_lead"].append(launch["rise_ps"][j]-start)
            metrics["tx_trail"].append(end-launch["fall_ps"][j])
        try:
            metrics["cq"].extend(check_changes(q, traces[q], values, clocks, reads))
            arrivals = [mid[i, j] for j in range(len(clocks))]
            if None in arrivals:
                problems.append(f"missing input to {din}")
            else:
                starts = [t+a for t, a in zip(case.roots, arrivals, strict=True)]
                metrics["rx"].extend(check_changes(din, traces[din], [0]+values, [0]+starts, [0]+clocks))
        except ValueError as err:
            problems.append(str(err))
    for key in ("data", "clock"):
        lo, hi = interval(metrics[key+"_slew"])
        if lo < limits["min_slew_ps"] or hi > limits[f"max_{key}_slew_ps"]:
            problems.append(f"{key} slew {lo} to {hi} ps")
    slack = {key:fmt(min(vals)-checks[key]) for key,vals in metrics.items() if key in checks}
    if min(slack.values()) < 0:
        problems.append("negative margin")
    return dict(observed_ps={key:interval(values) for key, values in metrics.items() if values},
                slack_ps=slack, errors=problems)


def extract(case, dest):
    d = design(case)
    truth = [expected(GRAPH, word) for word in case.words]
    answers = [run.graph.reference("dot4", w) for w in case.words]
    if (dest/"run.sp").read_text() != d["deck"]:
        raise ValueError(f"deck mismatch in {dest}")
    log = (dest/"run.log").read_text()
    if any(key in log.lower() for key in ("error", "warning", "aborted")):
        raise ValueError(f"diagnostic in {dest}")
    time, signals = read_raw(dest/"trace.raw", d["source"]["stop_ps"])
    traces = {n:edges(time, v, VDD/2) for n, v in signals.items()}
    roots = case.roots
    if traces["clk"]["rise_ps"] != roots or widths(traces["clk"]) != [PERIOD/2]*len(roots):
        raise ValueError("wrong input schedule")
    tap_names = list(d["pins"]["taps"]) + [n for group in d["pins"]["leaves"] for n in group]
    if case.shift is not None:
        if traces["inputclk"]["rise_ps"] != [t+case.shift for t in roots]:
            raise ValueError("incorrect phase offset")
        tap_names.append("launch_0")
    if case.cut:
        tap_names.extend(["ret_0", *(f"cmd{i}" for i in case.bank)])
    for tap in tap_names:
        e = traces[tap]
        if (len(widths(e)) != len(roots) or min(e["peak_v"]) < .9*VDD or
                max(signals[tap][0], signals[tap][-1]) > .1*VDD):
            raise ValueError(f"missing or malformed timing pulses at {tap}")
    rows = []
    for j, names in enumerate(d["pins"]["leaves"]):
        for n in names:
            i = int(n[1:])
            pins = run.rail(i)
            rows.extend(classify(time, signals, traces, pins, traces[n]["rise_ps"], roots,
                                 i, j, "gate" if j else "input", case.tag, truth))
        if case.cut and j == case.cut_level:
            for i in case.bank:
                pins = (f"rt{i}", f"rn{i}")
                rows.extend(classify(time, signals, traces, pins, traces[f"cmd{i}"]["rise_ps"],
                                     roots, i, j, "relaunch", case.tag, truth))
    include_hashes = inputs(dest)
    result = dict(deck_sha256=include_hashes.pop("run.sp"), includes_sha256=include_hashes,
        samples_sha256=payload_sha256(dest/"trace.raw"), samples=len(time),
        ngspice=re.search(r"(ngspice-\S+) done", log)[1], step_ps=case.step,
        assisted=sum(case.active(g) for g in NODES.values()), read_ps=case.read)
    if case.cut:
        result["register"] = screen_cut(case, time, signals, traces, rows, truth)
    stored = []
    reads = [r+case.read for r in roots]
    if any(signals[q][0] > .1*VDD for q in d["pins"]["q"]):
        raise ValueError("terminal SR did not start low")
    for t in reads:
        bits = [band(time, signals[q], t, VDD)[0] for q in d["pins"]["q"]]
        stored.append(None if None in bits else sum(v<<i for i,v in enumerate(bits)))
    result["stored"] = stored
    result["read_errors"] = [j for j,(a,b) in enumerate(zip(stored, answers, strict=True)) if a != b]
    failures = [r for r in rows if r["status"] != "pass"]
    result["failures"] = dict(Counter(r["status"] for r in failures))
    result["first_bad_level"] = failures[0]["level"] if failures else None
    if not failures:
        try:
            apertures = check_q(time, signals, traces, d["pins"], answers, reads, VDD)
        except Reject as err:
            result["storage_error"] = err.failure["reason"]
    if not failures and "storage_error" not in result:
        # Only words with a successor can constrain the next transition.
        left, right = zip(*[(a["stable_ps"][0]-root, a["stable_ps"][1]-root)
                            for root, a in zip(roots, apertures, strict=True)])
        result["read_window_ps"] = [fmt(max(left)), fmt(min(right[:-1]))]
        result["last_observed_until_ps"] = fmt(right[-1])
    if not case.cut:
        try:
            measure(d, dest)
            consistent = not failures and stored == answers and "storage_error" not in result
        except Reject as err:
            result["tile_check"] = err.failure["reason"]
            consistent = failures or stored != answers or "storage_error" in result
        if not consistent:
            raise ValueError("pulse checks disagree with the tile checker")
    result["passed"] = (not failures and not result["read_errors"] and "storage_error" not in result and
                        not result.get("register", {}).get("errors"))
    samples = []
    if case.tag in ("original", "full"):
        for j in (2, 6):
            root = roots[j]
            for k in range(bisect_left(time, root+1150), bisect_right(time, root+1810)):
                samples.append(dict(case=case.tag, launch=j, t_ps=round(time[k]-root, 6),
                                    **{n:round(signals[n][k], 6) for n in ("n464","n466","n474","f474","q8")}))
    return rows, result, samples


def profiles(rows, invalid_banks=()):
    by_level = defaultdict(list)
    for row in rows:
        by_level[row["case"], row["level"], row["kind"]].append(row)
    failed = set()
    for (name, depth, kind), group in by_level.items():
        counts = Counter(r["status"] for r in group)
        if counts["pass"] != len(group) or (kind == "relaunch" and name in invalid_banks):
            failed.add(name)
        record = dict(case=name, level=depth, kind=kind, pins=len({r["gate"] for r in group}),
                      events=len(group), valid=counts["pass"], missing=counts["missing"],
                      runt=counts["runt"], polarity=counts["polarity"], reset=counts["reset"],
                      complete=name not in failed, early_ps=None,
                      late_ps=None, span_ps=None, max_word_ps=None, max_gate_ps=None,
                      local_span_ps=None, min_width_ps=None)
        if name not in failed:
            times = [r["arrival_ps"] for r in group]
            gate, word = defaultdict(list), defaultdict(list)
            for r in group:
                gate[r["gate"]].append(r["arrival_ps"])
                word[r["launch"]].append(r["arrival_ps"])
            record.update(early_ps=min(times), late_ps=max(times), span_ps=width(times),
                          max_word_ps=max(map(width, word.values())), max_gate_ps=max(map(width, gate.values())),
                          local_span_ps=width([r["arrival_ps"]-r["tap_ps"] for r in group]),
                          min_width_ps=min(r["width_ps"] for r in group))
        yield record


def joins(rows):
    lookup = {(r["case"],r["kind"],r["gate"],r["launch"]):r for r in rows}
    cuts = {r["case"]:r["level"] for r in rows if r["kind"] == "relaunch"}
    for r in rows:
        if r["kind"] != "gate" or NODES[r["gate"]]["op"] == "sbuf":
            continue
        name, j = r["case"], r["launch"]
        node = NODES[r["gate"]]
        kind = "input" if node["level"] == 1 else "gate"
        if node["level"] == cuts.get(name,-2)+1:
            kind = "relaunch"
        args = [lookup[name,kind,i,j] for i in node["args"]]
        agrees = [a for a in args if a["bit"] == r["bit"]] if node["op"] == "smaj" else args
        record = dict(case=name, launch=j, level=node["level"], gate=node["id"],
                      op=node["op"], inputs_ok=all(a["status"] == "pass" for a in args),
                      output=r["status"], skew_ps=None, overlap_ps=None,
                      enable_minus_tap_ps=None, delay_ps=None, peak_v=r["peak_v"])
        if record["inputs_ok"]:
            starts = [a["arrival_ps"] for a in agrees]
            enable = sorted(starts)[1]
            # A majority can fire on any pair of agreeing inputs.
            overlap = max(min(r["arrival_ps"]+r["width_ps"] for r in pair) -
                          max(r["arrival_ps"] for r in pair) for pair in combinations(agrees, 2))
            record.update(skew_ps=width(starts), overlap_ps=fmt(overlap),
                          enable_minus_tap_ps=fmt(enable-r["tap_ps"]))
            if r["arrival_ps"] is not None:
                record["delay_ps"] = fmt(r["arrival_ps"]-enable)
        yield record


def table(rows):
    f = io.StringIO()
    out = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
    out.writeheader()
    out.writerows(rows)
    return f.getvalue().encode()


def archive(folder, dest, cases):
    dest.mkdir(parents=True, exist_ok=True)
    words = cases[0].words
    if any(c.words != words for c in cases):
        raise ValueError("split the archives by input sequence")
    results = dict(period_ps=PERIOD, supply_v=VDD, corner="tt", inputs=list(words),
                   answers=[run.graph.reference("dot4", w) for w in words], runs={})
    pulses, waveforms = [], []
    for case in cases:
        data = folder/case.tag
        original = {"original":"dot4_tt", "full":"dot4_tt_repair"}
        if not data.exists() and case.tag in original:
            data = run.BUILD/"witness"/original[case.tag]
        rows, result, traces = extract(case, data)
        pulses.extend(rows)
        waveforms.extend(traces)
        results["runs"][case.tag] = result
        print(case.tag, result["passed"], result["failures"], result["stored"],
              result.get("register",{}).get("errors",[]), flush=True)
    invalid_banks = {k for k, r in results["runs"].items() if r.get("register", {}).get("errors")}
    level_rows = list(profiles(pulses, invalid_banks))
    meet = list(joins(pulses))
    for fn, data in (("levels.csv",level_rows), ("waveforms.csv", waveforms),
                     ("xor.csv",[r for r in meet if r["gate"] == 474])):
        if data:
            (dest/fn).write_bytes(table(data))
    raw = table(pulses)
    results["pulse_table_sha256"] = sha256(raw).hexdigest()
    (dest/"pulses.csv.gz").write_bytes(gzip.compress(raw, mtime=0))
    (dest/"results.json").write_text(json.dumps(results,indent=2, allow_nan=False)+"\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("raw", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cases", nargs="+", choices=CASES+EXTRA, default=CASES)
    p.add_argument("--step", type=float, default=5)
    p.add_argument("--shift", type=int, choices=(-35,0,35), nargs="+")
    p.add_argument("--warm", action="store_true")
    args = p.parse_args()
    archive(args.raw, args.out, [Case(n,args.step,s,args.warm) for n in args.cases for s in args.shift or [None]])
