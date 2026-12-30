"""Test the two periods bracketing each predicted spread target and two reversals."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import mkdtemp, TemporaryDirectory

from run_sweep import HERE, LAB, PHYSICAL, expand, validate
from evaluate import matched, predict, record

GRID = HERE.parent / "latch_period"
OUT = HERE / "adjacent"
LEAN, PAD = "csax_latchleanfix", "csax_latchpad"
REVERSALS = {LEAN: "word_p95_ps", PAD: "word_p99_ps"}


def table(name):
    with (GRID / name).open() as f:
        return list(csv.DictReader(f))


def periods():
    # The gate harness expresses a half period in integer picoseconds.
    clocks = {design: set() for design in REVERSALS}
    for row in table("thresholds.csv"):
        boundary = 2 * ((int(row["period_ps"]) + 1) // 2)
        clocks[row["design"]].update((boundary-2, boundary))
    for row in table("steps.csv"):
        design = row["design"]
        if row["metric"] == REVERSALS[design]:
            before = int(row["from_period_ps"]) // 2 * 2
            clocks[design].update((before, before+2))
    matched.require(all(len(p) == 10 for p in clocks.values()), "unexpected threshold population")
    return {name: sorted(settings) for name, settings in clocks.items()}


def freeze():
    hashes = {name: sha256((GRID / name).read_bytes()).hexdigest()
              for name in ("thresholds.csv", "steps.csv", "cases.csv")}
    hashes["model"] = sha256((HERE.parent / "latch_model/predict.py").read_bytes()).hexdigest()
    return dict(hashes=hashes, clocks=periods())


def relocate(old, gate):
    """The exported testbench names the staged gate directory in each SDF path."""
    shutil.copytree(old, gate)
    bench = gate / "gate_tb.sv"
    text = bench.read_text()
    for corner in ("tt", "ff", "ss"):
        path = f'"../gate/{old.name}/{corner}.sdf"'
        matched.require(text.count(path) == 1, f"missing annotation for {corner}")
        text = text.replace(path, path.replace(old.name, gate.name))
    bench.write_text(text)
    path = gate / "manifest.json"
    info = json.loads(path.read_text())
    info["sha256"][bench.name] = sha256(bench.read_bytes()).hexdigest()
    path.write_text(json.dumps(info, indent=2) + "\n")


def run(source):
    """Use a new directory for each export and leave the earlier benches intact."""
    original = json.loads((source / "gates.json").read_text())
    root = Path(mkdtemp(dir=LAB / "build", prefix="dispersion-adjacent-"))
    print(root, flush=True)
    saved = freeze()
    (root / "grid.json").write_text(json.dumps(saved, indent=2) + "\n")
    results = {}
    for design, settings in saved["clocks"].items():
        old = Path(original[design])
        original_cases, margins = expand(old, design)
        matched.require(json.loads((old / "cases.json").read_text()) == original_cases and
                        json.loads((source / (old.name + ".launch.json")).read_text()) == margins,
                        "source sweep changed")
        gate = PHYSICAL / "build/gate" / (design + "_edge_" + root.name.rsplit("-",1)[1])
        relocate(old, gate)
        entries, checks = expand(gate, design, {"tt": settings})
        (gate / "cases.json").write_text(json.dumps(entries, indent=2) + "\n")
        (root / (gate.name + ".launch.json")).write_text(json.dumps(checks, indent=2) + "\n")
        results[design] = validate(root, gate)
        tmp = root / "cases.tmp"
        tmp.write_text(json.dumps(results, indent=2) + "\n")
        tmp.replace(root / "cases.json")
    return next((r["status"] for r in results.values() if r["status"]), 0)


def compare(cases):
    settings = periods()
    expected = {(r["design"],int(r["period_ps"])): r for r in table("cases.csv")}
    want = [(k,t) for k, values in settings.items() for t in values]
    actual = [(c["design"], c["period_ps"]) for c in cases]
    matched.require(sorted(actual) == sorted(want), "period grid changed")
    models = predict.load()
    stimulus = matched.stream()
    sums = [s for _,s in stimulus]
    results, bits, example, paired = [], [], [], {}
    for case in cases:
        name, period = case["design"], case["period_ps"]
        matched.require(case["corner"]=="tt" and case["report"]["passed"] and case["status"]==0,
                        "failed gate simulation")
        forecast = expected[name,period]
        matched.require(forecast["status"]=="ok", "no forecast for this period")
        matched.require(case["report"]["annotation"]["sdf_sha256"] == models[name]["sdf_sha256"],
                        "annotated delays changed")
        observed = matched.tables([case])["cases"][0]
        if name == PAD and period in (3664,3666):
            paired[period] = {r["launch"]:r["span_ps"] for r in matched.word_rows(case,stimulus,sums)
                              if r["changed_bits"] >= 2}
        count = 0
        for bit, groups in enumerate(case["transitions"]):
            pred,_,_ = predict.replay(models[name]["pins"][bit], bit, period*1000, sums)
            intervals = zip(groups[1:matched.WORDS],pred[1:matched.WORDS],strict=True)
            differences = sum(a!=b for a,b in intervals)
            count += differences
            bits.append(dict(**matched.case_key(case), bit=bit, different_intervals=differences,
                             observed=predict.digest(groups),predicted=predict.digest(pred)))
            if name == PAD and period in (3664,3666):
                example.append(dict(period_ps=period, bit=bit, launch=1731,
                                    old=(sums[1730]>>bit)&1, new=(sums[1731]>>bit)&1,
                                    gate_D_fs=" ".join(map(str,groups[1731])),
                                    predicted_D_fs=" ".join(map(str,pred[1731]))))
        keys = ["word_p50_ps", "word_p95_ps", "word_p99_ps", "worst_word_ps"]
        results.append(dict(**matched.case_key(case),run=case["run"],different_intervals=count,
                            **{k:observed[k] for k in keys},
                            **{"pred_"+k:float(forecast[k]) for k in keys}))
    differences = [dict(launch=i, before_ps=a, after_ps=paired[3666][i],
                        delta_ps=round(paired[3666][i]-a,3)) for i,a in paired[3664].items()]
    return dict(cases=results, bits=bits, witness=example, differences=differences)


def probes(cases, ledgers):
    """Extract the receiver glitch from the verified gate logs at both periods."""
    result = []
    for case in cases:
        period = case["period_ps"]
        if case["design"] != PAD or period not in (3664,3666):
            continue
        path = Path(ledgers[PAD]["logs"]) / f"tt_{period}_probe.log"
        matched.require(sha256(path.read_bytes()).hexdigest()==case["log_sha256"][path.name],
                        "changed probe log")
        base = matched.FIRST_FS + 1731 * period * 1000
        with path.open() as stream:
            for _,time,pin,val in map(str.split,stream):
                offset = int(time)-base
                if offset > 5_200_000:
                    break
                if pin.startswith("store_8/") and offset > 3_400_000:
                    result.append(dict(period_ps=period,launch=1731,pin=pin,time_fs=offset,value=int(val)))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--run",type=Path,help="reuse the three-layout sweep exports and run on CAE")
    choice.add_argument("--runs",type=Path,help="archive the adjacent-period CAE ledger cases.json")
    parser.add_argument("--out",type=Path,default=OUT)
    args = parser.parse_args()
    if args.run:
        return run(args.run)
    if args.runs:
        from collect import collect
        from storage import verify
        matched.require(freeze()==json.loads((args.runs.parent/"grid.json").read_text()),
                        "forecast changed after simulation")
        ledgers = json.loads(args.runs.read_text())
        cases = list(collect(ledgers, False, verify))
    else:
        matched.require(json.loads((OUT/"grid.json").read_text())==freeze(), "forecast changed")
        cases = matched.load(OUT)
    rows = compare(cases)
    if args.runs:
        rows["probes"] = probes(cases, ledgers)
    else:
        with (OUT / "probes.csv").open() as stream:
            rows["probes"] = list(csv.DictReader(stream))
    args.out.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=args.out) as tmp:
        dest = Path(tmp)
        if args.runs:
            record(dest, cases)
            shutil.copyfile(args.runs.parent/"grid.json", dest/"grid.json")
        for key,data in rows.items():
            matched.write_csv(dest/(key+".csv"),data)
        for path in dest.iterdir():
            path.replace(args.out/path.name)
    print(len(cases), "period tests,", sum(r["different_intervals"] for r in rows["bits"]),
          "different intervals")
    return 0


if __name__=="__main__":
    sys.exit(main())
