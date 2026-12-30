"""Predict TT receiver events by replaying the 3444 ps midpoint data."""

import argparse
from bisect import bisect_right
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from matched import analyze

BASE = analyze.MATCHED_PS
PERIODS = (3250, BASE, 3600, 3800, 4050)
DESIGNS = ("csax_latchleanfix", "csax_latchpad", "csax_fallpad")
METRICS = ("word_p50_ps", "word_p95_ps", "worst_word_ps")
WORDS = analyze.WORDS
require = analyze.require


def references():
    source = json.loads((analyze.HERE / "sources.json").read_text())
    return {case["design"]: case for case in source["cases"]
            if case["corner"] == "tt" and case["period_ps"] == BASE and case["design"] in DESIGNS}


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode()


def digest(groups):
    """Hash every receiver transition after warmup, excluding the drain."""
    return sha256(encode(groups[1:WORDS])).hexdigest()


def load():
    manifest = json.loads((HERE / "sources.json").read_text())
    raw = (HERE / "middle_d.json.gz").read_bytes()
    require(sha256(raw).hexdigest() == manifest["middle_d_sha256"], "midpoint archive changed")
    data = json.loads(gzip.decompress(raw))
    cases = references()
    designs = manifest["designs"]
    require(set(designs) == set(data) == set(DESIGNS), "incomplete layouts")
    for name, config in designs.items():
        ref = cases[name]
        require(config["sdf_sha256"] == ref["report"]["annotation"]["sdf_sha256"] and
                config["probe_sha256"] == ref["log_sha256"][f"tt_{BASE}_probe.log"] and
                config["run"] == ref["run"], f"{name}: unexpected source")
        require(len(config["pins"]) == 10, f"{name}: missing pins")
        for bit, pin in enumerate(config["pins"]):
            if pin["clock"] == "GATE":
                pin["d"] = data[name][str(bit)]
                require(len(pin["d"]) == WORDS, f"{name}: missing latch intervals")
    return designs


def latch(pin, period, old, changes):
    """Return receiver D offsets, final trigger and the unfiltered last-trigger estimate."""
    opening = period + pin["rise_fs"]
    closing = period * 3 // 2 + pin["fall_fs"]
    if changes:
        require(closing - period < changes[0] and changes[-1] < closing,
                "D crosses a closing edge under the fixed-offset assumption")
        require(opening not in changes, "D exactly at opening has no specified edge order")
    # Collapse all changes while opaque into the one value presented at opening.
    before = bisect_right(changes, opening)
    triggers = [(opening, "GATE")] if before % 2 else []
    triggers.extend((time, "D") for time in changes[before:])

    # Each trigger reverses the ideal latch state. An opposite trigger while
    # Q is pending cancels the pulse, so neither edge reaches the receiver.
    q, pending = old, None
    result = []
    cause = last = None
    for time, source in triggers:
        if pending is not None:
            due, trigger = pending
            require(due != time, "D exactly at scheduled Q has no specified edge order")
            if due > time:
                pending = None
                continue
            q ^= 1
            cause = trigger
            result.append(due + pin["wire_fs"][q])
        pending = time + pin["arcs_fs"][source][1 - q], source
    if pending is not None:
        q ^= 1
        due, cause = pending
        result.append(due + pin["wire_fs"][q])
    if q != old:
        time, source = triggers[-1]
        last = time + pin["arcs_fs"][source][q] + pin["wire_fs"][q]
    return result, cause, last


def flop(pin, period, old, value):
    if old == value:
        return [], None, None
    source = pin["clock"]
    edge = (period + pin["rise_fs"] if source == "CLK"
            else period * 3 // 2 + pin["fall_fs"])
    arrival = edge + pin["arcs_fs"][source][value] + pin["wire_fs"][value]
    return [arrival], source, arrival


def replay(pin, bit, period, sums):
    groups, simple = [[]], [[]]
    counts = Counter()
    capture = 2 * period + pin["capture_rise_fs"]
    for i in range(1, WORDS):
        old, value = (sums[i - 1] >> bit) & 1, (sums[i] >> bit) & 1
        if pin["clock"] == "GATE":
            events, cause, last = latch(pin, period, old, pin["d"][i])
        else:
            events, cause, last = flop(pin, period, old, value)
        require(len(events) % 2 == old ^ value, f"bit {bit} launch {i}: wrong receiver D")
        if events:
            require(capture - period < events[0] and events[-1] < capture,
                    f"bit {bit} launch {i}: outside the capture interval")
        groups.append(events)
        simple.append([last] if old != value else [])
        if old != value:
            counts[cause] += 1
            counts["errors"] += last != events[-1]
    return groups, simple, counts


def words(case, vectors, sums):
    rows = analyze.word_rows(case, vectors, sums)
    return analyze.word_stats([row for row in rows if row["changed_bits"] >= 2])


def predict(name, config, period_ps, vectors):
    """Use the matched study's changed-bit and word populations for both predictors."""
    sums = [total for _, total in vectors]
    key = dict(design=name, corner="tt", period_ps=period_ps)
    case = dict(**key, transitions=[])
    simple = dict(**key, transitions=[])
    bits = []
    model = "latch" if config["pins"][4]["clock"] == "GATE" else "flop"
    for bit, pin in enumerate(config["pins"]):
        groups, unfiltered, counts = replay(pin, bit, period_ps * 1000, sums)
        case["transitions"].append(groups)
        simple["transitions"].append(unfiltered)
        row, _ = analyze.by_bit(case, bit)
        row.update(model=model, gate_changes=counts["GATE"], data_changes=counts["D"],
                   last_d_errors=counts["errors"], events_sha256=digest(groups))
        bits.append(row)
    widest = max(bits, key=lambda row: row["span_ps"])
    early = min(row["early_ps"] for row in bits)
    late = max(row["late_ps"] for row in bits)
    totals = {k: sum(row[k] for row in bits) for k in
              ("changed", "multi_intervals", "gate_changes", "data_changes", "last_d_errors")}
    row = dict(**key, model=model, **totals, **words(case, vectors, sums),
               early_ps=early, late_ps=late, span_ps=round(late - early, 3),
               max_pin_span_ps=widest["span_ps"], widest_bit=widest["bit"])
    return row, bits, words(simple, vectors, sums) if model == "latch" else None


def tables(designs):
    result = {"cases": [], "bits": [], "controls": []}
    vectors = analyze.stream()
    for name in DESIGNS:
        trials = {ps: predict(name, designs[name], ps, vectors) for ps in PERIODS}
        ref, ref_bits, _ = trials[BASE]
        for row, bits, simple in trials.values():
            for metric in METRICS:
                row[f"delta_{metric}"] = round(row[metric] - ref[metric], 5)
            for bit, old in zip(bits, ref_bits, strict=True):
                bit["delta_span_ps"] = round(bit["span_ps"] - old["span_ps"], 3)
            result["cases"].append(row)
            result["bits"].extend(bits)
            for model, control in (("fixed_spread", ref), ("last_d", simple)):
                if control is None:
                    continue
                result["controls"].append(dict(**analyze.case_key(row), model=model,
                                               **{key: control[key] for key in METRICS}))
    return result


def save(out, designs):
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in tables(designs).items():
        analyze.write_csv(out / f"{name}.csv", rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE)
    save(parser.parse_args().out, load())
