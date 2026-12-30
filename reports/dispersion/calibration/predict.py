"""Fit local pulse residuals on the directed bursts and freeze open-loop dot4 predictions."""
import argparse
from collections import defaultdict
import csv
import gzip
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
DOT = HERE.parent / "dot"
sys.path.insert(0, str(HERE.parent / "tree_replay"))
import replay as r

MASKS = {name: next(d for d in r.cases() if d.name == variant)
         for name, variant in (("full", "full"), ("logic", "arithmetic"), ("fanout2", "fanout2"))}
FROZEN = HERE / "predictions.json"
MODELS = ("fitted", "local", "mean")
DIRECTED = [0xfb01ca5c, 0xb05edec8, 0x95bad175, 0x45255997,
            0xf3c41b19, 0xae98756f, 0x17fffe45, 0x7a1530f9]


def training(folder):
    meta = json.loads((folder / "results.json").read_bytes())
    if (meta["inputs"], meta["corner"], meta["supply_v"], meta["period_ps"]) != (
            DIRECTED, "tt", 1.8, r.PERIOD):
        raise ValueError("Expected the nominal eight-word TT burst")
    data = {}
    for name, design in MASKS.items():
        run = meta["runs"][name]
        if run["step_ps"] != 5 or not run["passed"] or run["assisted"] != len(design.fast):
            raise ValueError(f"Invalid training run for {name}")
        data[name] = np.full((4, r.SIZE, len(DIRECTED)), np.nan)
    levels = [0]*len(r.INPUTS) + [g["level"] for g in r.NODES]
    with gzip.open(folder / "pulses.csv.gz", "rt", newline="") as f:
        for row in csv.DictReader(f):
            name = row["case"]
            if name not in data:
                continue
            n, j = int(row["gate"]), int(row["launch"])
            if not 0 <= n < r.SIZE or not 0 <= j < len(DIRECTED):
                raise ValueError(f"Invalid index in {name}")
            dst = data[name][:, n, j]
            if (row["kind"] != ("input" if n in r.INPUTS else "gate")
                    or int(row["level"]) != levels[n] or row["status"] != "pass"
                    or row["actual"] != row["bit"] or not np.isnan(dst[0])):
                raise ValueError(f"Invalid or duplicate {name} node {n} launch {j}")
            dst[:] = [int(row["bit"]), float(row["arrival_ps"]),
                      float(row["width_ps"]), float(row["tap_ps"])]
    for name, pulses in data.items():
        if not np.isfinite(pulses).all() or np.any(pulses[2] <= 0):
            raise ValueError(f"Missing or invalid training pulse in {name}")
        if not np.array_equal(pulses[0], r.Replay(DIRECTED, MASKS[name], 0).bit):
            raise ValueError(f"Wrong training rail in {name}")
    return data


def lookup(g, design, bits, rises, widths, tap):
    """Use the same features with measured parents in training and predicted parents in replay."""
    n, op, pins = g["id"], g["op"], g["args"]
    curve = r.CURVES[op, max(1, r.LOADS[n])]
    code = (1 << np.arange(len(pins)-1, -1, -1)) @ bits
    value, active = r.enable(op, bits, rises)
    trigger = np.max(np.where(active, rises, -np.inf), axis=0)
    leads = np.where(active, trigger - rises, 0)
    fast = n in design.fast
    delay, width, outside = r.response(curve, code, trigger - tap, fast, leads)
    # AND and majority inputs always have two loads on this graph.
    x = dict(bias=1, fast=int(fast), two_loads=int(r.LOADS[n] == 2),
             first=np.arange(len(trigger)) == 0,
             parent_fast=np.mean([p in design.fast for p in pins]))
    if op in ("sbuf", "sxor"):
        x["parent_two_loads"] = np.mean([r.LOADS[p] == 2 for p in pins])
    if op == "sbuf":
        x.update(receiver=int(n in r.OUTPUTS), from_tx=int(g["level"] == 1))
    if op == "smaj":
        lag = np.where((code == 0) | (code == 7), rises.max(axis=0) - trigger, 0)
        x["third_ps"] = np.minimum(lag, 40)
    x["parent_width_minus_150_ps"] = widths.mean(axis=0) - 150
    features = np.column_stack(np.broadcast_arrays(*x.values()))
    return (value, curve, code, active, trigger, leads, delay, width, outside,
            tuple(x), features)


def fit(data):
    samples = defaultdict(list)
    schedules = {}
    for name, (bit, rise, width, tap) in data.items():
        schedules[name] = dict(
            tx_ps=[round(float(a[r.INPUTS].mean()), 9) for a in (rise, width)],
            taps_ps=[round(float(tap[ids].mean()), 9) for ids in r.LEVELS],
            mean_ps=[a[r.OUTPUTS].mean(axis=1).round(9).tolist() for a in (rise, width)],
            source_sha256=r.digest(data[name].tolist()))
        for g in r.NODES:
            n, pins = g["id"], g["args"]
            (_, _, _, _, t, _, d, w, _, keys, x) = lookup(
                g, MASKS[name], bit[pins].astype(int), rise[pins], width[pins], tap[n])
            samples[g["op"]].append((keys, x, rise[n] - t - d, width[n] - w))
    coefficients = {}
    for op, rows in samples.items():
        keys = rows[0][0]
        x = np.vstack([row[1] for row in rows])
        result = {"events": len(x)}
        for k, target in enumerate(("delay", "width"), 2):
            # Pulse width is a predictor only for the falling edge.
            a = x[:, :-1] if target == "delay" else x
            b = np.concatenate([row[k] for row in rows])
            weights, _, rank, _ = np.linalg.lstsq(a, b, rcond=None)
            if rank != a.shape[1]:
                raise ValueError(f"Dependent features for {op}/{target}")
            result[target] = dict(zip(keys[:rank], weights.round(9).tolist(), strict=True))
        coefficients[op] = result
    return dict(schedule=schedules, coefficients=coefficients)


class Calibrated(r.Replay):
    """Use the fitted response plus a shared additive correction before checking pulse guards."""

    def __init__(self, words, name, offset, fit):
        self.profile = fit["schedule"][name]
        self.coefficients = fit["coefficients"]
        self.third_clips = np.zeros(len(words), dtype=int)
        super().__init__(words, MASKS[name], offset)

    def gate(self, g):
        n, pins, level = g["id"], g["args"], g["level"]
        if n == r.NODES[0]["id"]:
            tx, width = self.profile["tx_ps"]
            self.rise[r.INPUTS] = tx + self.offset
            self.width[r.INPUTS] = width
        tap = self.profile["taps_ps"][level]
        rises, widths = self.rise[pins], self.width[pins]
        (self.bit[n], curve, code, active, t, leads, delay, width, self.outside[n], keys, x) = (
            lookup(g, self.design, self.bit[pins], rises, widths, tap))
        weights = self.coefficients[g["op"]]
        for y, key in ((delay, "delay"), (width, "width")):
            y += x @ [weights[key].get(k, 0) for k in keys]
        if np.any(delay <= 0) or np.any(width <= 0):
            raise ValueError(f"Nonpositive response at {n}")
        self.rise[n], self.width[n] = t + delay, width
        self.clipped[n] = (leads > 40).any(axis=0)
        if g["op"] == "smaj":
            self.third_clips += ((code == 0) | (code == 7)) & (rises.max(axis=0) - t > 40)
        falls = rises + widths
        self.margin[n] = np.min(np.where(active, falls, np.inf), axis=0) - t - curve["min_overlap_ps"][code]
        self.check("overlap", n, self.margin[n])
        if n in self.design.fast:
            self.phase[n] = t - tap
            self.check("phase", n, r.PERIOD/2 - abs(t - tap), strict=True)
        lo, hi = curve["width_range"][code].T
        self.check("input_width", n, np.minimum(widths.min(axis=0)-lo, hi-widths.max(axis=0)))
        self.check("separation", n, r.PERIOD + rises[:, 1:].min(axis=0) - falls[:, :-1].max(axis=0), 1)
        self.check("recovery", n, r.PERIOD + np.diff(t) - curve["recovery_ps"][code[:-1]], 1)
        self.check("output_gap", n, r.PERIOD + np.diff(self.rise[n]) - width[:-1], 1, strict=True)


def cases():
    stimulus = json.loads((DOT / "stimulus.json").read_bytes())
    stream = [int(w, 16) for w in stimulus["words"]]
    if (stimulus["previous"], stimulus["count"], len(stream)) != (2, 64, 66):
        raise ValueError("Expected two conditioning words and 64 test words")
    for name in MASKS:
        yield name + "_stream", name, stream, 0, 2
        for offset in r.OFFSETS:
            yield f"{name}_tx{offset:+d}", name, DIRECTED, offset, 0


def forecast(model, words, name, offset, fit):
    if model == "mean":
        fixed = np.asarray(fit["schedule"][name]["mean_ps"])
        return np.repeat(fixed[:, :, None], len(words), axis=2), None
    if model == "fitted":
        run = r.Replay(words, MASKS[name], offset)
    elif model == "local":
        run = Calibrated(words, name, offset, fit)
    else:
        raise ValueError(model)
    return np.stack([run.rise[r.OUTPUTS], run.width[r.OUTPUTS]]), run


def summarize(pulses, run, start):
    result = dict(outputs_sha256=r.digest(pulses.round(6).tolist()),
                  span_ps=round(float(np.ptp(pulses[0, :, start:])), 6))
    if run is None:
        return result
    s = slice(start, None)
    failed = run.bad[:, s].any(axis=0)
    result.update(rejected=int(failed.sum()), skew_clips=int(run.clipped[:, s].sum()),
                  third_clips=int(run.third_clips[s].sum()) if isinstance(run, Calibrated) else 0,
                  outside=int(run.outside[:, s].sum()),
                  min_overlap_slack_ps=round(float(np.nanmin(run.margin[:, s])), 6),
                  failed_checks={k: int(a[s].sum()) for k, a in run.guard_words.items() if a[s].any()})
    return result


def predictions(folder):
    fit_data = fit(training(folder))
    report = dict(graph_sha256=r.digest(r.GRAPH), tables_sha256=r.digest(r.CELLS),
                  words_sha256=r.digest(list(cases())), fit=fit_data, runs={})
    outputs = {}
    for tag, name, words, offset, start in cases():
        row = report["runs"][tag] = dict(words=len(words), skip=start)
        for model in MODELS:
            pulses, run = forecast(model, words, name, offset, fit_data)
            row[model] = summarize(pulses, run, start)
            outputs[tag, model] = pulses
    return report, outputs


def frozen(folder, write=False):
    report, outputs = predictions(folder)
    if write:
        with FROZEN.open("x") as f:
            json.dump(report, f, indent=2, sort_keys=True, allow_nan=False)
            f.write("\n")
    if report != json.loads(FROZEN.read_bytes()):
        raise ValueError("Predictions differ from the frozen record")
    print(f"Prediction SHA-256 {r.digest(report)}")
    return outputs


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--training", type=Path, default=DOT)
    p.add_argument("--freeze", action="store_true")
    args = p.parse_args()
    frozen(args.training, args.freeze)
