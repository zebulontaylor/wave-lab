"""Compare frozen predictions to separately measured terminal pulses."""
import argparse
import csv
import gzip
import io
import json
from pathlib import Path

import numpy as np

from predict import DIRECTED, DOT, HERE, MASKS, MODELS, cases, frozen, r


def read_outputs(folder, tests):
    """Require a complete output ledger. An explicit invalid pulse leaves a NaN."""
    meta = json.loads((folder / "results.json").read_bytes())
    if (meta["period_ps"], meta["supply_v"], meta["corner"]) != (r.PERIOD, 1.8, "tt"):
        raise ValueError("Expected TT, 1.8 V and the reference period")
    data = {}
    expected = {}
    for tag, name, words, _, _ in tests:
        run = meta["runs"][tag]
        if (meta["inputs"] != words or run["step_ps"] != 5
                or run["assisted"] != len(MASKS[name].fast)):
            raise ValueError(f"Wrong test conditions for {tag}")
        data[tag] = np.full((2, len(r.OUTPUTS), len(words)), np.nan)
        expected[tag] = [r.graph.reference("dot4", word) for word in words]
    seen = set()
    with gzip.open(folder / "pulses.csv.gz", "rt", newline="") as f:
        for row in csv.DictReader(f):
            tag = row["case"]
            if tag not in data or row["kind"] != "gate" or int(row["gate"]) not in r.OUTPUTS:
                continue
            bit, j = r.OUTPUTS.index(int(row["gate"])), int(row["launch"])
            key = tag, bit, j
            if key in seen or not 0 <= j < len(expected[tag]):
                raise ValueError(f"Invalid or duplicate output {key}")
            seen.add(key)
            if int(row["bit"]) != (expected[tag][j] >> bit) & 1:
                raise ValueError(f"Incorrect output reference for {key}")
            if row["status"] != "pass":
                continue
            rise, width = float(row["arrival_ps"]), float(row["width_ps"])
            if (row["actual"] != row["bit"] or width <= 0
                    or not np.isfinite([rise, width]).all()):
                raise ValueError(f"Malformed passing pulse {key}")
            data[tag][:, bit, j] = rise, width
    if len(seen) != sum(a[0].size for a in data.values()):
        raise ValueError(f"Incomplete output ledger under {folder}")
    return data


def metrics(pred, obs):
    invalid = int(np.isnan(obs).sum())
    error = pred - obs
    max_obs, max_pred = abs(obs).max(), abs(pred).max()
    stats = dict(bias_ps=error.mean(), mae_ps=abs(error).mean(), max_error_ps=abs(error).max(),
                 measured_span_ps=np.ptp(obs), predicted_span_ps=np.ptp(pred),
                 span_error_ps=np.ptp(pred)-np.ptp(obs),
                 measured_max_abs_ps=max_obs, predicted_max_abs_ps=max_pred,
                 max_abs_diff_ps=max_pred-max_obs)
    return dict(count=obs.size, invalid=invalid,
                **{k: None if invalid else round(float(v), 6) for k, v in stats.items()})


def matched(outputs, observed):
    for name in MASKS:
        early, late = name + "_tx-35", name + "_tx+35"
        if early in observed and late in observed:
            paired = {m: outputs[late, m] - outputs[early, m] for m in MODELS}
            yield name, paired, observed[late] - observed[early]


def paired_events(outputs, observed):
    for mask, pred, obs in matched(outputs, observed):
        for bit, node in enumerate(r.OUTPUTS):
            for j, word in enumerate(DIRECTED):
                row = dict(mask=mask, bit=bit, node=node, launch=j, word=f"{word:08x}")
                for k, quantity in enumerate(("rise", "width")):
                    for source, values in dict(measured=obs, **pred).items():
                        value = float(values[k, bit, j])
                        row[f"{source}_{quantity}_ps"] = round(value, 6) if np.isfinite(value) else None
                yield row


def compare(outputs, observed, tests):
    groups = [(tag, {m: outputs[tag, m][:, :, start:] for m in MODELS},
               observed[tag][:, :, start:]) for tag, _, _, _, start in tests]
    groups.extend((name + "_matched", pred, obs) for name, pred, obs in matched(outputs, observed))
    for tag, pred, obs in groups:
        for model in MODELS:
            for k, quantity in enumerate(("rise", "width")):
                base = dict(case=tag, model=model, quantity=quantity)
                yield dict(**base, bit="all", **metrics(pred[model][k], obs[k]))
                for bit in range(len(r.OUTPUTS)):
                    yield dict(**base, bit=bit, **metrics(pred[model][k, bit], obs[k, bit]))


def table(rows):
    f = io.StringIO()
    writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return f.getvalue()


def score(outputs, root, group):
    tests = [case for case in cases() if case[0].endswith("_stream") == (group == "stream")]
    observed = read_outputs(root / group, tests)
    rows = list(compare(outputs, observed, tests))
    tables = {f"{group}_scores.csv": table([row for row in rows if row["bit"] == "all"]),
              f"{group}_bits.csv": table([row for row in rows if row["bit"] != "all"])}
    if group == "shift":
        tables["shift_events.csv"] = table(list(paired_events(outputs, observed)))
    return tables


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training", type=Path, default=DOT)
    parser.add_argument("--root", type=Path, default=DOT)
    parser.add_argument("--group", choices=["shift", "stream", "both"], default="shift")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args()
    predictions = frozen(args.training)
    groups = ["shift", "stream"] if args.group == "both" else [args.group]
    tables = {k: v for group in groups for k, v in score(predictions, args.root, group).items()}
    for filename, text in tables.items():
        if args.write:
            (HERE / filename).write_text(text)
        elif args.check and (HERE / filename).read_text() != text:
            raise ValueError(f"Rebuilt {filename} differs from the saved comparison")
        elif not args.check and filename.endswith("_scores.csv"):
            print(text, end="")
    if args.check:
        print("PASS")
