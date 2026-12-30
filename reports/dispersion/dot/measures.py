"""Compare complete pulse cohorts from the saved word-by-net tables."""

import argparse
from collections import defaultdict
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
from statistics import fmean

from analyze import NODES, fmt, joins, profiles, table, width
from bench import GRAPH, HERE, PERIOD


def read(folder):
    info = json.loads((folder / "results.json").read_bytes())
    csv_bytes = gzip.decompress((folder / "pulses.csv.gz").read_bytes())
    if sha256(csv_bytes).hexdigest() != info["pulse_table_sha256"]:
        raise ValueError(f"pulse table mismatch in {folder}")
    records = defaultdict(dict)
    for row in csv.DictReader(io.StringIO(csv_bytes.decode())):
        for key, value in row.items():
            if key in ("gate", "level", "launch", "bit", "actual"):
                row[key] = int(value) if value else None
            elif key.endswith(("_ps", "_v")):
                row[key] = float(value) if value else None
        sample = (row["kind"], row["gate"], row["launch"])
        group = records[row["case"]]
        if sample in group:
            raise ValueError(f"duplicate pulse {sample}")
        group[sample] = row
    if records.keys() != info["runs"].keys():
        raise ValueError("missing case")
    return info, records


def rectangle(by_word):
    """Describe a finite set of launches, giving each bit and word equal weight."""
    by_pin = list(zip(*by_word, strict=True))
    group = [t for word in by_word for t in word]
    pin_mean = [fmean(col) for col in by_pin]
    word_mean = [fmean(row) for row in by_word]
    grand = fmean(group)
    var = fmean((t-grand)**2 for t in group)
    bit = fmean((t-grand)**2 for t in pin_mean)
    word = fmean((t-grand)**2 for t in word_mean)
    residual = fmean((t - word_mean[i] - pin_mean[j] + grand)**2
                     for i,row in enumerate(by_word) for j,t in enumerate(row))
    if abs(var - bit - word - residual) > 1e-7:
        raise ArithmeticError("variance components disagree")
    return dict(span_ps=width(group), max_word_ps=max(map(width, by_word)),
                max_pin_ps=max(map(width, by_pin)), pin_means_ps=width(pin_mean),
                word_means_ps=width(word_mean), variance_ps2=fmt(var),
                pin_pct=fmt(100*bit/var) if var else None,
                word_pct=fmt(100*word/var) if var else None,
                residual_pct=fmt(100*residual/var) if var else None)


def matrix(group, indices):
    return [[group["gate", g, j]["arrival_ps"] for g in GRAPH["outputs"]] for j in indices]


def clearances(group, indices):
    """Pair successive waves at each gate, substituting the new TX at every cut."""
    reset, separate, quiet = [], [], []
    for j, successor in zip(indices, indices[1:]):
        if successor != j+1:
            raise ValueError("need consecutive launches")
        for g, node in NODES.items():
            row, new = group["gate", g, j], group["gate", g, successor]
            reset.append((PERIOD + new["rise10_ps"] - row["fall10_ps"], g, j))
            for pin in node["args"]:
                kind = "input" if pin < len(GRAPH["inputs"]) else "gate"
                if ("relaunch", pin, successor) in group:
                    kind = "relaunch"
                following = group[kind, pin, successor]
                separate.append((PERIOD + following["arrival_ps"] - row["arrival_ps"], g, j, pin))
                quiet.append((PERIOD + following["rise10_ps"] - row["fall10_ps"], g, j, pin))
    out = {}
    for key, values in (("reset", reset), ("separation", separate), ("quiet", quiet)):
        t, g, j, *pin = min(values)
        out[key+"_ps"] = fmt(t)
        out[key+"_gate"] = g
        out[key+"_word"] = j
        if pin:
            out[key+"_input"] = pin[0]
    return out


def summaries(info, records, omit=0, keep=None):
    count = len(info["inputs"])
    ids = range(omit, count if keep is None else omit+keep)
    if len(ids) < 2 or min(ids) < 0 or max(ids) >= count:
        raise ValueError("need at least two recorded launches")
    for name, group in records.items():
        run = info["runs"][name]
        if not run["passed"]:
            continue
        row = dict(case=name, first=min(ids), words=len(ids))
        row.update(rectangle(matrix(group, ids)))
        row.update(clearances(group, ids))
        best = min((r["overlap_ps"], r["gate"], r["launch"]) for r in joins(list(group.values()))
                   if r["launch"] in ids)
        row.update(min_overlap_ps=best[0], overlap_gate=best[1], overlap_word=best[2])
        yield row


def shift_profiles(shifted, direct):
    """Use all three controls for the span, matching word, net and bank for differences."""
    info, groups = shifted
    reference, nominal = direct
    if info["inputs"] != reference["inputs"]:
        raise ValueError("different words in shift controls")
    for name in dict.fromkeys(k.split("_tx")[0] for k in groups):
        keys = [f"{name}_tx{s:+d}" for s in (-35, 0, 35)]
        triple = [groups[k] for k in keys]
        levels = defaultdict(list)
        for key, row in nominal[name].items():
            levels[row["level"],row["kind"]].append(key)
        complete = True
        for (depth, kind), events in levels.items():
            if any(g[k]["status"] != "pass" for g in [nominal[name], *triple] for k in events):
                complete = False
            if kind == "relaunch" and (not reference["runs"][name]["passed"] or
                       any(info["runs"][s]["register"]["errors"] for s in keys)):
                complete = False
            if not complete:
                break
            early, control, late = triple
            deltas = [(late[k]["arrival_ps"]-early[k]["arrival_ps"], k[1], k[2]) for k in events]
            worst, gate, launch = max(deltas, key=lambda v: abs(v[0]))
            all_times = [[g[k]["arrival_ps"] for k in events] for g in triple]
            def largest(g1, g2, key):
                return fmt(max(abs(g2[k][key] - g1[k][key]) for k in events))
            yield dict(case=name, level=depth, kind=kind, events=len(events),
                       early_span_ps=width(all_times[0]), nominal_span_ps=width(all_times[1]),
                       late_span_ps=width(all_times[2]), pooled_ps=width(sum(all_times, [])),
                       shift_ps=fmt(abs(worst)), signed_mean_ps=fmt(fmean(d[0] for d in deltas)),
                       shifted_gate=gate, shifted_launch=launch,
                       tap_shift_ps=largest(early, late, "tap_ps"),
                       zero_difference_ps=largest(nominal[name], control, "arrival_ps"),
                       tap_zero_ps=largest(nominal[name], control, "tap_ps"))


def compare_step(fine, direct):
    small, groups = fine
    reference, nominal = direct
    if small["inputs"] != reference["inputs"]:
        raise ValueError("unmatched timestep controls")
    for tag, check in groups.items():
        name = tag.rsplit("_",1)[0]
        group = nominal[name]
        if check.keys() != group.keys():
            raise ValueError("different pulse sets")
        changes = sum(group[k]["status"] != r["status"] for k,r in check.items())
        common = [k for k in group if group[k]["arrival_ps"] is not None and check[k]["arrival_ps"] is not None]
        early, late = reference["runs"][name], small["runs"][tag]
        yield dict(case=name, step_ps=late["step_ps"], events=len(check), status_changes=changes,
                   same_reads=early["stored"] == late["stored"], same_pass=early["passed"] == late["passed"],
                   common=len(common),
                   max_delta_ps=fmt(max(abs(group[k]["arrival_ps"]-check[k]["arrival_ps"]) for k in common)),
                   max_peak_mv=fmt(max(1000*abs(group[k]["peak_v"]-check[k]["peak_v"]) for k in group)),
                   output_span_ps=rectangle(matrix(check, range(len(small["inputs"]))))["span_ps"]
                   if late["passed"] else None)


def build(folder):
    info, records = read(folder)
    raw = [row for group in records.values() for row in group.values()]
    invalid = {k for k,r in info["runs"].items() if r.get("register",{}).get("errors")}
    rows = list(profiles(raw, invalid))
    if table(rows) != (folder/"levels.csv").read_bytes():
        raise ValueError("arrival levels disagree with the pulse table")
    if table([r for r in joins(raw) if r["gate"] == 474]) != (folder/"xor.csv").read_bytes():
        raise ValueError("bit 8 does not match the pulse table")
    if all(k.endswith("_warm") for k in records):
        yield "summary.csv", list(summaries(info, records, 2, len(info["inputs"])-3))
    elif all(k.endswith("_stream") for k in records):
        yield "summary.csv", list(summaries(info, records, 2))
    else:
        yield "summary.csv", list(summaries(info, records))
    if all("_tx" in k for k in records):
        yield "offsets.csv", list(shift_profiles((info, records),read(folder.parent)))
    if all(k.endswith("ps") for k in records):
        nominal = folder.parent/"swap" if all(k.startswith("swap_") for k in records) else folder.parent
        yield "step.csv", list(compare_step((info, records),read(nominal)))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folders", nargs="*", type=Path, default=[HERE])
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    for path in args.folders:
        for filename, data in build(path):
            if not data:
                continue
            output = path / filename
            if args.check:
                if table(data) != output.read_bytes():
                    raise SystemExit(f"Changed measurements in {output}")
            else:
                output.write_bytes(table(data))
