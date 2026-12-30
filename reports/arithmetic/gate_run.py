"""Collect a CAE gate run without retaining the raw traces."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from replay import BUILD, HERE, audit, check, digest, read
from vcs import BASELINE, gate_cases


def collect(trial, logs):
    # The launcher saves the static timing inputs beside the traces. Early
    # runs retained only cases.json and the digests of the other two files.
    source = logs if (logs / "manifest.json").exists() else BUILD / "gate" / trial
    manifest = read(source / "manifest.json")
    checks = read(logs / "pin_checks.json")
    summary = (logs / "summary.log").read_text()
    check(f"VCS {BASELINE}  top gate_tb" in summary, "wrong gate binary")
    inputs = {Path(file).name: h for h, file in
              (line.split() for line in (logs / "inputs.sha256").read_text().splitlines())}
    for filename in ("routed.v", "cells.v", "gate_tb.sv"):
        check(inputs[filename] == manifest["sha256"][filename], f"stale {filename}")
    for filename in ("manifest.json", "timing.json"):
        inputs[filename] = digest(source / filename)
    check(inputs["cases.json"] == digest(logs / "cases.json"), "stale gate cases")
    evidence = {f: digest(logs / f) for f in ("summary.log", "pin_checks.json", "version.log")}
    cases, skipped = {}, []
    for tag, period, latency in gate_cases(logs / "cases.json"):
        key = f"{tag}_{period}"
        pin = checks[key]
        check(pin["annotation"] == manifest["annotation"][tag], f"{key}: wrong SDF")
        check(pin["expected_latency"] == latency and pin["seed"] == manifest["seed"],
              f"{key}: changed latency or seed")
        sim = logs / (key + ".log")
        if not sim.exists() and pin.get("errors") == [f"missing or nonzero SDF warnings in compile_{tag}.log"]:
            log = logs / f"compile_{tag}.log"
            check("Warning-[SDF" in log.read_text(), f"{key}: missing SDF warning")
            evidence[log.name] = digest(log)
            cases[key] = dict(launch=None, **pin)
            continue
        if not sim.exists():
            check(any(c["first_bad_launch"] for c in cases.values()) and not pin["passed"],
                  f"{key}: missing simulator log")
            skipped.append([tag, period, latency])
            continue
        check(not skipped, f"{key}: gap in simulator logs")
        marker = re.search(rf"^PASS gate_tb period_ps={period} expect_cycles={latency} "
                           r"checked=(\d+) other_epoch_mismatches=(\d+)$",
                           sim.read_text(), re.MULTILINE)
        launch = None
        if marker:
            launch = dict(checked=int(marker[1]), other_epoch_mismatches=int(marker[2]))
            check(marker[0] in summary, f"{key}: missing pass marker")
        cases[key] = dict(launch=launch, **pin)
        evidence[sim.name] = digest(sim)
        for trace in sorted(logs.glob(f"{key}_*.log")):
            evidence[trace.name] = digest(trace)
        evidence[f"compile_{tag}.log"] = digest(logs / f"compile_{tag}.log")
    check(len(cases) + len(skipped) == len(checks), "incomplete gate run")
    if skipped:
        # The checker writes a missing-file diagnostic for each unstarted case.
        evidence["completed_checks"] = json_digest({k: checks[k] for k in cases})
    return dict(compiler=BASELINE, inputs=inputs, evidence=evidence, cases=cases, skipped=skipped)


def json_digest(data):
    # Recreate the exact case list and checker output written by the gate tools.
    return sha256((json.dumps(data, indent=2) + "\n").encode()).hexdigest()


def verify(run, layout, timing):
    hashes = run["inputs"]
    check(run["compiler"] == BASELINE and run["cases"], "invalid gate run")
    for name in ("timing.json", "routed.v"):
        check(hashes[name] == layout["sha256"][name], f"gate run used different {name}")
    points, pins_by_case = [], {}
    for key, case in run["cases"].items():
        tag, period = key.split("_")
        points.append([tag, int(period), case["expected_latency"]])
        pins_by_case[key] = {k: v for k, v in case.items() if k != "launch"}
        check(case["top"] == layout["top"] and case["words"] == 10000, f"{key}: wrong test")
        check(all(hashes[k] == case["sha256"][k] for k in ("timing.json", "manifest.json", "cases.json")),
              f"{key}: stale pin check")
        ann = case["annotation"]
        check(ann["sdf_sha256"] == hashes[tag + ".sdf"] and ann["flops"] == layout["flops"],
              f"{key}: wrong annotation")
        if not case["passed"]:
            blocked = (not case["pins"] and case["launch"] is None and
                       case.get("errors") == [f"missing or nonzero SDF warnings in compile_{tag}.log"])
            check(blocked or case["first_bad_launch"] is not None, f"{key}: unexplained failure")
            continue
        launch = case["launch"]
        check(launch and launch["checked"] == case["words"] and launch["other_epoch_mismatches"] > 0
              and case["first_bad_launch"] is None, f"{key}: unverified launch index")
        corner, = (c for c in timing["corners"] if c["name"].startswith(tag + "_"))
        requirements = {p["name"]: p for p in corner["endpoints"]}
        pins = case["pins"]
        check(set(pins) == {p["name"].split(":")[0] for p in corner["endpoints"]} and
              {p["bit"] for p in pins.values()} == set(range(layout["endpoints"])),
              f"{key}: missing capture pins")
        for name, pin in pins.items():
            first = 50_001_000 + pin["insertion_fs"] + case["expected_latency"] * int(period) * 1000
            check(first == pin["first_capture_fs"], f"{key}: capture index at {name}")
            for bit, edge in (("0", ":fall"), ("1", ":rise")):
                endpoint = requirements[name + edge]
                margins = [1000 * max(0, endpoint[k] + timing["uncertainty_ps"])
                           for k in ("setup_ps", "hold_ps")]
                check(pin["margins_fs"][bit] == margins, f"{key}: wrong margins at {name}")
            check(pin["captures"] == case["words"] and pin["last_capture_fs"] - pin["first_capture_fs"]
                  == (case["words"] - 1) * int(period) * 1000, f"{key}: incomplete captures at {name}")
    skipped = run.get("skipped", [])
    check(json_digest(points + skipped) == hashes["cases.json"], "stale trial settings")
    report = "completed_checks" if skipped else "pin_checks.json"
    check(json_digest(pins_by_case) == run["evidence"][report], "stale pin summary")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout")
    parser.add_argument("trial")
    parser.add_argument("logs", type=Path)
    args = parser.parse_args()
    results, data = audit(HERE)
    run = collect(args.trial, args.logs)
    verify(run, results["layouts"][args.layout], data[args.layout])
    path = HERE / "gates" / (args.trial + ".json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(dict(layout=args.layout, **run), allow_nan=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
