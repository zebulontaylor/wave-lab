"""Trace the fit error on three complete eight-word dot4 bursts without refitting."""
import argparse
import csv
from dataclasses import replace
import gzip
import json
from math import isfinite
from pathlib import Path
from statistics import mean
import tempfile

import replay as r
import study

ARCHIVE = r.HERE.parent / "dot/pulses.csv.gz"
CASES = ("full", "logic", "cut")
WORDS = json.loads(study.WITNESS.read_bytes())["source"]["words"]
GATES = {g["id"]: g for g in r.NODES}


def load(path):
    """Use exact case names, preserving measured pulse identity and relaunches."""
    data = {name: {} for name in CASES}
    with gzip.open(path, "rt", newline="") as file:
        for row in csv.DictReader(file):
            name = row["case"]
            if name not in data:
                continue
            node, i = int(row["gate"]), int(row["launch"])
            kind = row["kind"]
            key = kind, node, i
            if key in data[name] or row["status"] != "pass" or row["actual"] != row["bit"]:
                raise ValueError(f"Invalid or duplicate pulse in {name} at {key}")
            level = GATES[node]["level"] if node in GATES else 0
            if int(row["level"]) != level:
                raise ValueError(f"Wrong level in {name} at {key}")
            pulse = r.model.Pulse(int(row["actual"]), float(row["arrival_ps"]), float(row["width_ps"]))
            tap = float(row["tap_ps"])
            if not all(map(isfinite, (pulse.rise_ps, pulse.width_ps, tap))) or pulse.width_ps <= 0:
                raise ValueError(f"Invalid timing in {name} at {key}")
            data[name][key] = pulse, tap
    for name, burst in data.items():
        keys = {("input" if n in r.INPUTS else "gate", n, i)
                for n in range(r.SIZE) for i in range(len(WORDS))}
        if name == "cut":
            keys |= {("relaunch", n, i) for n in r.LEVELS[r.CUT] for i in range(len(WORDS))}
        if set(burst) != keys:
            raise ValueError(f"Pulse coverage for {name} differs from the expected eight words")
        for i, word in enumerate(WORDS):
            if any(burst["input", n, i][0].bit != (word >> n) & 1 for n in r.INPUTS):
                raise ValueError(f"Wrong packed input on {name} launch {i}")
            if name == "cut" and any(burst["relaunch", n, i][0].bit != burst["gate", n, i][0].bit
                                     for n in r.LEVELS[r.CUT]):
                raise ValueError(f"Wrong relaunch on {name} launch {i}")
    return data


def lookup(op, load, args, tap, fast):
    """Evaluate the unchanged fitted row with the first enabling branch."""
    pattern = "".join(str(a.bit) for a in args)
    table = r.TABLE[op, pattern, load]
    bit, trigger, overlap, active = r.model.enable(op, args)
    phase = trigger - tap
    outside = fast and not table["phase_ps"][0] <= phase <= table["phase_ps"][-1]
    delay, width = r.model.response(table, phase, fast)
    skew = max(trigger - args[k].rise_ps for k in active)
    clipped = False
    if "skew_limit_ps" in table:
        clipped = skew > table["skew_limit_ps"]
        for k in active:
            lead = min(trigger - args[k].rise_ps, table["skew_limit_ps"])
            delay += lead * table["delay_per_ps"][k]
            width += lead * table["width_per_ps"][k]
    driver = max(active, key=lambda k: (args[k].rise_ps, k))
    return r.model.Pulse(bit, trigger + delay, width), driver, skew, overlap, clipped, outside


def design(name):
    mask = "arithmetic" if name == "logic" else "full"
    d = next(d for d in r.cases() if d.name == mask)
    return replace(d, cut=r.CUT, relaunch_shift=170) if name == "cut" else d


def rows(name, burst):
    variant = design(name)
    nominal = r.Replay(WORDS, variant, 0)
    for i, word in enumerate(WORDS):
        actual = {n: burst["input", n, i][0] for n in r.INPUTS}
        projected = actual.copy()
        for gate in r.NODES:
            n, op, level, pins = gate["id"], gate["op"], gate["level"], gate["args"]
            relaunch = variant.cut and level == variant.cut+1
            if relaunch and n == r.LEVELS[level][0]:
                # The second segment starts with the measured TX pulses, not the
                # pre-cut gate pulses. Replace only the actual cut outputs.
                for pin in r.LEVELS[variant.cut]:
                    actual[pin] = projected[pin] = burst["relaunch", pin, i][0]
            pulse, tap = burst["gate", n, i]
            fast = n in variant.fast
            load = max(1, r.LOADS[n])
            args = [actual[p] for p in pins]
            local, driver, skew, overlap, clipped, outside = lookup(op, load, args, tap, fast)
            predicted_inputs = [projected[p] for p in pins]
            pred, branch, projected_skew, _, clip_pred, outside_pred = lookup(
                op, load, predicted_inputs, tap, fast)
            projected[n], actual[n] = pred, pulse
            if pulse.bit != local.bit or pulse.bit != nominal.bit[n, i] or pred.bit != pulse.bit:
                raise ValueError(f"Wrong pulse on {name} launch {i} gate {n}")
            trigger = args[driver].rise_ps
            pattern = "".join(str(p.bit) for p in args)
            third = max(p.rise_ps for p in args) - trigger if op == "smaj" and len(set(pattern)) == 1 else ""
            terminal = n in r.OUTPUTS or variant.cut == level
            measured = pulse.rise_ps
            yield dict(case=name, launch=i, word=f"{word:08x}", level=level, gate=n, op=op,
                       pattern=pattern, active_rail=pulse.bit, assisted=int(fast),
                       fanout_row=load, receiver=int(terminal), relaunch_input=int(relaunch),
                       input_fanout2=sum(r.LOADS[p] == 2 for p in pins),
                       input_driver=pins[driver], projected_driver=pins[branch],
                       trigger_ps=trigger, tap_ps=tap if fast else "", phase_ps=trigger-tap if fast else "",
                       skew_ps=skew, third_lag_ps=third, overlap_ps=overlap,
                       projected_phase_ps=predicted_inputs[branch].rise_ps-tap if fast else "",
                       projected_skew_ps=projected_skew,
                       clipped=int(clipped), outside=int(outside),
                       projected_clipped=int(clip_pred), projected_outside=int(outside_pred),
                       measured_ps=measured, nominal_ps=float(nominal.rise[n, i]),
                       projected_ps=pred.rise_ps, local_ps=local.rise_ps,
                       measured_delay_ps=measured-trigger, local_delay_ps=local.rise_ps-trigger,
                       local_error_ps=local.rise_ps-measured,
                       inherited_ps=pred.rise_ps-local.rise_ps,
                       projected_error_ps=pred.rise_ps-measured,
                       nominal_error_ps=float(nominal.rise[n, i])-measured,
                       measured_width_ps=pulse.width_ps,
                       local_width_error_ps=local.width_ps-pulse.width_ps,
                       projected_width_error_ps=pred.width_ps-pulse.width_ps)


def span(values):
    return max(values)-min(values)


def bit_rows(events):
    for name in CASES:
        for bit, gate in enumerate(r.OUTPUTS):
            group = [row for row in events if row["case"] == name and row["gate"] == gate]
            row = dict(case=name, bit=bit, gate=gate)
            for key in ("measured", "nominal", "projected", "local"):
                values = [v[f"{key}_ps"] for v in group]
                row.update({f"{key}_mean_ps": mean(values), f"{key}_span_ps": span(values),
                            f"{key}_early_launch": values.index(min(values)),
                            f"{key}_late_launch": values.index(max(values))})
            for key in ("nominal_error", "projected_error", "inherited", "local_error"):
                row[f"{key}_mean_ps"] = mean(v[f"{key}_ps"] for v in group)
            yield row


def rounded(events):
    return [{k: study.round_ps(v) if isinstance(v, float) else v for k, v in row.items()}
            for row in events]


def analyze(path):
    bursts = load(path)
    events = [row for name in CASES for row in rows(name, bursts[name])]
    return {"residuals.csv": rounded(events), "bits.csv": rounded(bit_rows(events))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ARCHIVE)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    build = r.HERE.parents[2] / "build"
    build.mkdir(exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="dispersion-tree-replay-residuals-", dir=build))
    print(dest, flush=True)
    for fn, data in analyze(args.input).items():
        study.write_csv(dest / fn, data)
        if args.check and (r.HERE / fn).read_bytes() != (dest / fn).read_bytes():
            raise ValueError(f"Rebuilt {fn} differs from the saved report")
    if args.check:
        print("PASS")


if __name__ == "__main__":
    main()
