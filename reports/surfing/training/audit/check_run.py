"""Replay an automatic surf_block clock search from its local evidence."""

import argparse
from hashlib import sha256
from pathlib import Path
import sys

LAB = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(LAB),str(LAB.parent/"wave-physical")]

from reports.surfing.training import operating, predict
from reports.surfing.training.extract import read
from reports.surfing.training.replay import require
from surfing.compile import duty
from surfing.compile.emit import vectors


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check(folder, training_only=False):
    run = read(folder/"run.json")
    stages = run["stages"]
    policy = read(folder/"policy.json")
    args = policy["settings"]
    require(args["auto"] and digest(folder/"policy.json")==run["policy_sha256"],
            "expected original automatic-search policy")
    for name in ("add8_wave","small_hd_wave"):
        key = f'wave-physical/surfing/compile/evidence/{name}_{args["corner"]}.json'
        require(digest(LAB.parent/key)==policy["sha256"][key], "projection inputs changed")
    path = folder/"logic"/Path(stages["graph"]["graph"]).name
    require(digest(path)==stages["graph"]["file_sha256"], "logic changed")
    graph = read(path)
    rows = vectors(folder/"training.hex")
    require(digest(folder/"training.hex")==stages["vectors"]["vectors_sha256"],
            "changed training input")

    def measure(root):
        record = predict.capture(root)
        report = predict.certificate(root/"results.json")
        hardware = record["hardware"]
        require(hardware["graph_sha256"]==run["graph_sha256"], "different logic")
        annotation = hardware["annotation"]
        require(annotation.get("spef_sha256")==run.get("spef_sha256") and
                annotation.get("coupled" if run.get("spef_sha256") else "ideal") is True,
                "changed wiring")
        require(report["includes_sha256"] == {p.name:digest(p) for p in root.glob("*.spice")},
                "changed SPICE model")
        require((report["verdict"]=="pass" and not report["errors"]) or
                (report["verdict"]=="fail" and report["errors"]), "conflicting solver verdict")
        return record,report

    def candidate(period,high,offset,tail):
        return measure(folder/f"training_{period}_{high}_{offset}")

    ledger,plan,first = operating.search(
        args["corner"], graph, rows, candidate, args["periods"],
        duties=args["duties"] or [500], offsets=args["offsets"] or [70], screen=duty.screen,
        recovery=0 if args["duties"] or args["offsets"] else 2)
    require(ledger==read(folder/"selection.json") and
            digest(folder/"selection.json")==stages["evaluate"]["selection_sha256"],
            "changed trial order, results or policy")
    require(plan is not None, ledger.get("reason","search did not select a point"))
    require(plan==read(folder/"plan.json") and
            digest(folder/"plan.json")==stages["train"]["plan_sha256"], "changed proposal")
    if training_only:
        return dict(verified="training",period_ps=ledger["period_ps"],code=ledger["code"],
                    attempts=len(ledger["attempts"]))
    require(run["status"]=="pass" and run["completed"]=="holdout","no accepted holdout")
    other,second = measure(folder/"holdout")
    require(list(zip(other["words"],other["expected"],strict=True))==vectors(folder/"holdout.hex")
            and digest(folder/"holdout.hex")==stages["holdout"]["vectors_sha256"],
            "changed challenge input")
    outcome = predict.audit(plan,other,[first,second])
    require(outcome["release_code"]==ledger["code"] and
            read(folder/"audit.json")==dict(challenge=other,reports=[first,second],outcome=outcome)
            and digest(folder/"audit.json")==stages["holdout"]["audit_sha256"],
            "holdout no longer confirms this phase")
    summary = read(folder/"summary.json")
    require(all(summary[k]==ledger[k] for k in ("period_ps","high_ps","offset_ps"))
            and summary["release_code"]==ledger["code"] and summary["read_ps"]==ledger["delay_ps"]
            and summary["reserve_ps"]==[r["reserve_ps"] for r in outcome["checks"]],
            "changed timing summary")
    return dict(verified="holdout",period_ps=ledger["period_ps"],code=outcome["release_code"],
                attempts=len(ledger["attempts"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("--training-only",action="store_true")
    args = parser.parse_args()
    try:
        print(check(args.run,args.training_only))
    except (ValueError,KeyError,TypeError,OSError,RuntimeError) as err:
        raise SystemExit(f"verification failed: {err}")
