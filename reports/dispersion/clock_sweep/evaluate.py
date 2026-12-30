"""Compare three clocked receiver layouts at fixed periods in each corner."""

import argparse
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from run_sweep import HERE, MIXED, periods, predictions
import analyze as matched

sys.path[:0] = [str(HERE.parent / folder) for folder in ("latch_model","settling")]
import predict
import study as settling


def record(folder, cases):
    for case in cases:
        matched.require(case["status"] == 0 and case["report"].get("passed"),
                        f"failed case {case['design']} {case['period_ps']}")
    events = [case["transitions"] for case in cases]
    metadata = [{k: v for k, v in case.items() if k != "transitions"} for case in cases]
    raw = gzip.compress(json.dumps(events, separators=(",", ":")).encode(), mtime=0)
    (folder / "traces.json.gz").write_bytes(raw)
    manifest = dict(traces_sha256=sha256(raw).hexdigest(), predictions=predictions(), cases=metadata)
    (folder / "sources.json").write_text(json.dumps(manifest, indent=2) + "\n")


def population(cases):
    wanted = {(trial, tag, period) for trial in MIXED for tag, period, _ in periods(trial)}
    actual = [(r["design"], r["corner"], r["period_ps"]) for r in cases]
    matched.require(len(actual) == len(wanted) and set(actual) == wanted, "missing or duplicate period")


def comparisons(cases):
    population(cases)
    with (HERE.parent / "latch_model" / "bits.csv").open() as f:
        expected = {(r["design"], int(r["period_ps"]), int(r["bit"])): r for r in csv.DictReader(f)}
    model = predict.load()
    vectors = matched.stream()
    sums = [v[1] for v in vectors]
    main, bits, pairs = [], [], []
    per_word = {}
    for case in cases:
        out = matched.tables([case])
        row, = out["cases"]
        name, corner, period = case["design"], case["corner"], case["period_ps"]
        matched.require(row["passed"] and row["changed"] == 44392, "receiver verification failed")
        subjects = [settling.word(case, i, vectors) for i in range(1, matched.WORDS)]
        selected = settling.subsets(subjects)["all"]
        per_word[name,corner,period] = selected
        matched.require(len(selected) == 9719 and
                        matched.quantiles([w["changed"] for w in selected])["p50_ps"] == row["word_p50_ps"],
                        "activity and word populations differ")
        row.update(matched.quantiles([w["activity"] for w in selected], "activity_"))
        row["activity_max_ps"] = max(w["activity"] for w in selected) / 1000
        for pin in out["bits"]:
            bit = pin["bit"]
            actual = case["transitions"][bit]
            pin.update(events_sha256=predict.digest(actual), prediction_exact=None,
                       bin_mismatches=None, final_mismatches=None, max_error_ps=None)
            if corner == "tt":
                matched.require(case["report"]["annotation"]["sdf_sha256"] == model[name]["sdf_sha256"],
                                f"{name} delay annotation changed")
                pred, _, _ = predict.replay(model[name]["pins"][bit], bit, period*1000, sums)
                matched.require(predict.digest(pred) == expected[name,period,bit]["events_sha256"],
                                "model differs from the frozen prediction")
                samples = list(zip(actual[1:matched.WORDS], pred[1:matched.WORDS], strict=True))
                errors = [abs(a[-1]-b[-1]) for a,b in samples if len(a)%2]
                pin.update(prediction_exact=predict.digest(actual) == predict.digest(pred),
                           bin_mismatches=sum(a != b for a,b in samples),
                           final_mismatches=sum(e > 0 for e in errors), max_error_ps=max(errors)/1000)
            bits.append(pin)
        main.append(row)
    for name, corner, period in per_word:
        if name == "csax_fallpad":
            continue
        left = per_word["csax_fallpad",corner,period]
        right = per_word[name,corner,period]
        for key in ("changed", "activity"):
            for subset in ("all","mixed","one_bank"):
                a = settling.subsets(left)[subset]
                b = settling.subsets(right)[subset]
                delta = [y[key]-x[key] for x,y in zip(a,b,strict=True)]
                pairs.append(dict(design=name, corner=corner, period_ps=period, metric=key,
                                  subset=subset, words=len(delta), narrower=sum(d<0 for d in delta),
                                  tied=delta.count(0), wider=sum(d>0 for d in delta),
                                  **matched.quantiles(delta, "delta_")))
    return {"cases": main, "bits": bits, "pairs": pairs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, help="read new cases.json from run_sweep.py")
    parser.add_argument("--out", type=Path, default=HERE)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    if args.runs:
        from collect import collect
        from storage import verify
        frozen = json.loads((args.runs.parent / "predictions.json").read_text())
        matched.require(frozen == predictions(), "predictions changed after the run started")
        cases = list(collect(json.loads(args.runs.read_text()), False, verify))
    else:
        manifest = json.loads((HERE / "sources.json").read_text())
        matched.require(manifest["predictions"] == predictions(), "predictions changed")
        cases = matched.load(HERE)
    tables = comparisons(cases)
    with TemporaryDirectory(dir=args.out) as temp:
        dest = Path(temp)
        if args.runs:
            record(dest, cases)
        for name, data in tables.items():
            matched.write_csv(dest / (name + ".csv"), data)
        for path in dest.iterdir():
            path.replace(args.out / path.name)
    tt = [r for r in tables["bits"] if r["corner"] == "tt"]
    print(len(cases), "cases,", sum(r["prediction_exact"] for r in tt), "of", len(tt),
          "TT pin traces match the model exactly")


if __name__ == "__main__":
    main()
