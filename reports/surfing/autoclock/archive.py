"""Archive CAE decisions and replay the checks without a simulator or build tree."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

if __package__:
    from . import check, measure, stage, transient
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from autoclock import check, measure, stage, transient

HERE = Path(__file__).resolve().parent


def save(logs, dest):
    report = transient.from_cae(logs)
    dest.mkdir(parents=True)
    for tag in stage.TAGS:
        trace = (logs / f"{tag}_clock.log").read_bytes()
        (dest / f"{tag}.events").write_bytes(trace)
    report["compiler"] = check.vcs.BASELINE
    (dest/"cae.json").write_text(json.dumps(report, indent=2)+"\n")


def verify(dest):
    report = json.loads((dest/"cae.json").read_text())
    manifest = report["manifest"]
    _, current = stage.expected(manifest["name"])
    if manifest != current or report["compiler"] != check.vcs.BASELINE:
        raise ValueError("controller, clock table, sensor or tool version changed")
    sensor = json.loads(stage.SENSOR.read_text())
    if set(report["cases"]) != set(stage.TAGS):
        raise ValueError("missing or extra clock settings")
    for tag, saved in report["cases"].items():
        path = dest / f"{tag}.events"
        trace = check.routed.events(path)
        measured = check.observation(tag, path, trace, current, sensor, saved["insertions_fs"])
        if measured != saved:
            raise ValueError(f"changed {tag} trace or measurements")
        for i, b in enumerate(measured["bursts"]):
            first, last = measured["taps"][2*i:2*i+2]
            if stage.screen.preset(first["taps"], last["taps"]) != b["clk_code"]:
                raise ValueError("wrong preset")
            if b["bridge_changes"][-1] != [b["drain_fs"], 0, 1]:
                raise ValueError("clock released with work in flight")
    return report


def verify_cone(tag, case, report):
    """Rebuild the deck and verify every launch against the stored crossings."""
    d = transient.design(tag, case["bursts"])
    plan = d["source"]
    if (report["tag"] != tag or report["launches"] != plan["useful"]
            or report["step_ps"] != d["step_ps"]
            or report["sha256"]["run.sp"] != sha256(d["deck"].encode()).hexdigest()
            or any(report[k] != plan[k] for k in ("replay_gap_ps", "source_gap_ps"))):
        raise ValueError("different clock trace, inputs or circuit")
    if report["errors"]:
        raise ValueError(f"{tag} measurement failed: {report['errors'][0]}")
    if report["sha256"]["gate.spice"] != measure.GATE_SHA:
        raise ValueError("different clock gate")
    for lib in d["libs"]:
        if report["sha256"][Path(lib).name] != stage.digest(transient.run.SURF/lib):
            raise ValueError(f"different pulse circuit {lib}")
    period, raw = plan["period_ps"], plan["launch_ps"]
    for tail, b in zip(report["tail_ps"], case["bursts"], strict=True):
        if not 0 < tail <= min(3*period, (b["stop_fs"]-b["drain_fs"])/1000):
            raise ValueError("tail did not settle before release")
    stats = report["measured_ps"]
    if any(not math.isfinite(a+b) or a > b for a,b in stats.values()):
        raise ValueError("bad measured range")
    slack = measure.margins(tag, plan, stats)
    _, required = measure.budgets(tag, plan)
    if (set(slack) != {*required, "clock_slew", "data_slew"}
            or report["slack_ps"] != slack or min(slack.values()) < 0):
        raise ValueError("inconsistent timing guard")
    expected = measure.results(plan)
    rail = [measure.graph.reference("tile", w) & 1 for w in plan["words"]]
    if report["rail"] != rail or report["receiver"] != expected or report["captured"] != expected:
        raise ValueError("wrong rail, receiver level or capture index")
    previous, gaps = [], []
    for i, (start, capture, read, first, tx, pulse, last) in enumerate(zip(
            raw, report["leaf_ps"], report["read_ps"], report["first_tx_ps"],
            report["last_tx_ps"], report["output_ps"], report["last_fall_ps"], strict=True)):
        if (not start < capture < read <= start+period-20
                or not start < first <= tx < pulse < last < start+3*period):
            raise ValueError(f"incorrect edge placement at clock {i}")
        if i >= 2 and report["output_ps"][i-2] >= capture:
            raise ValueError(f"result arrived late at clock {i}")
        if i and raw[i]-raw[i-1] == period:
            previous.append(report["output_ps"][i-1]-tx)
            gaps.append(first-report["last_fall_ps"][i-1])
    if (measure.span(previous) != stats["tx_before_prior_output"]
            or measure.span(gaps) != stats["between_words"]):
        raise ValueError("incorrect overlap measurement")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, help="fresh CAE run directory to archive")
    parser.add_argument("--cone", nargs=2, metavar=("TAG", "WORK"),
                        help="add a completed transient to a local archive")
    parser.add_argument("--evidence", type=Path, default=HERE/"evidence")
    args = parser.parse_args()
    if args.capture:
        save(args.capture, args.evidence)
    report = verify(args.evidence)
    if args.cone:
        tag, work = args.cone
        d = transient.design(tag, report["cases"][tag]["bursts"])
        row = measure.measure(d, Path(work))
        if row != json.loads((Path(work)/"results.json").read_text()):
            raise ValueError("measured samples differ from saved results")
        verify_cone(tag, report["cases"][tag], row)
        with (args.evidence / f"{tag}.json").open("x") as dest:
            json.dump(row, dest, indent=2, allow_nan=False)
            dest.write("\n")
    if args.evidence.resolve() == (HERE / "evidence").resolve():
        measured = {tag for tag in stage.TAGS if (args.evidence/f"{tag}.json").is_file()}
        if measured != {"ss"}:
            raise ValueError("the reference archive requires one SS transient")
    for tag, case in report["cases"].items():
        b = case["bursts"][0]
        path = args.evidence / f"{tag}.json"
        if path.exists():
            verify_cone(tag, case, json.loads(path.read_text()))
        print(f"{tag} preset {b['clk_code']}, {b['period_ps']} ps period, {b['high_ps']} ps high,"
              f" two bursts of {b['launches']} launches each,"
              f" {'sums[0] passed' if path.exists() else 'source only'}")
