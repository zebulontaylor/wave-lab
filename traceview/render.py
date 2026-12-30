#!/usr/bin/env python3
"""Build an offline receiver waveform viewer from checked VCS runs."""

import argparse
from bisect import bisect_right
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from verify_trace import inspect


def read_pin(path, info, period):
    lines = path.read_text().splitlines()
    result = inspect(lines, info["margins_fs"], period, info["captures"])
    if any(info[k] != value for k, value in result.items()):
        raise ValueError(f"{path}: trace differs from pin_checks.json")
    # inspect verifies consecutive IDs and exact spacing, so first + i*T
    # recovers every local clock edge, including skew between receivers.
    rows = [line.split() for line in lines]
    end = int(rows[-1][1])
    if end >= 2**53:
        raise ValueError(f"{path}: timestamp exceeds the browser's exact integer range")
    return dict(first=result["first_capture_fs"], end=end, margins=info["margins_fs"],
                expected="".join(r[3] for r in rows if r[0] == "C"),
                times=[int(r[1]) for r in rows if r[0] == "D"],
                values="".join(r[2] for r in rows if r[0] == "D"))


def read_q(path, pins, period):
    """Check the bench's 0.9-period Q observation, retaining changes through each pin's E."""
    times = [[] for _ in pins]
    values = [[] for _ in pins]
    with path.open() as stream:
        for line in stream:
            kind, time, index, level = line.split()
            t, bit = int(time), int(index)
            if (kind != "Q" or not 0 <= bit < len(pins) or level not in ("0", "1", "x", "z")
                    or t < 0 or (times[bit] and t < times[bit][-1])):
                raise ValueError(f"{path}: invalid Q event {line.strip()}")
            if t <= pins[bit]["end"]:
                times[bit].append(t)
                values[bit].append(level)
    for bit, pin in enumerate(pins):
        for i, expected in enumerate(pin["expected"]):
            sample = pin["first"] + (1000 * i + 900) * period
            j = bisect_right(times[bit], sample)
            if not j or values[bit][j-1] != expected or times[bit][j-1] == sample:
                raise ValueError(f"{path}: bit {bit} Q mismatch or race at launch {i}")
        pin["q"] = dict(times=times[bit], values="".join(values[bit]))


def verify_calibration(folder, checks):
    if set(checks) != {"tt", "ff", "ss"}:
        raise ValueError(f"{folder}: incomplete calibrated run")
    # Reuse the controller and sensor checks, including the staged SDF hashes.
    sys.path.insert(0, str(HERE.parents[1] / "wave-physical/closedloop"))
    import check_run
    if check_run.check(folder, folder) != checks:
        raise ValueError(f"{folder}: stale calibration or pin checks")


def load_run(folder):
    checks = json.loads((folder / "pin_checks.json").read_text())
    calibrated = any(case in ("tt", "ff", "ss") for case in checks)
    if calibrated:
        verify_calibration(folder, checks)
    trial = ""
    if (folder / "inputs.sha256").exists():
        for line in (folder / "inputs.sha256").read_text().splitlines():
            source = Path(line.split()[1])
            if source.name == "gate_tb.sv":
                trial = source.parent.name
    for case, report in checks.items():
        if calibrated:
            calibration = report["calibration"]
            corner, period = case, calibration["period_ps"]
        else:
            calibration = None
            if not re.fullmatch(r"(tt|ff|ss)_[1-9]\d*", case):
                raise ValueError(f"{folder}: invalid case {case}")
            corner, period = case.split("_")
        if not report.get("passed", True):
            raise ValueError(f"{folder}: cannot display unchecked case {case}")
        latency = report["expected_latency"]
        if latency not in (1, 2):
            raise ValueError(f"{case}: unsupported latency")
        pins = []
        words = []
        if "pins" in report:
            if not report["passed"] or not report["pins"]:
                raise ValueError(f"{case}: missing pin checks")
            top = report["top"]
            stimulus = (folder / f"{case}_stimulus.log").read_text().splitlines()
            for i, line in enumerate(stimulus):
                event, _, index, data, answer = line.split()
                if event != "W" or int(index) != i:
                    raise ValueError(f"{case}: invalid stimulus at launch {i}")
                words.append([data, answer])
            if len(words) != report["words"]:
                raise ValueError(f"{case}: incomplete stimulus")
            for name, info in sorted(report["pins"].items(), key=lambda item: item[1]["bit"]):
                bit = info["bit"]
                pin = read_pin(folder / f"{case}_bit{bit}_events.log", info, int(period))
                expected = "".join(str((int(w[1], 16) >> bit) & 1) for w in words)
                if bit != len(pins) or pin["expected"] != expected:
                    raise ValueError(f"{case}: stimulus and capture disagree on bit {bit}")
                pins.append(dict(name=name, **pin))
        else:
            top = "parity_wave"
            pin = read_pin(folder / f"{case}_events.log", report, int(period))
            pins.append(dict(name="_126_/D", **pin))
        # A matching D bit alone cannot tell which word the bench assigned to an edge.
        bench = "gate_tb" if "pins" in report else "parity_gate_tb"
        count = len(pins[0]["expected"])
        marker = f"PASS {bench} period_ps={period} expect_cycles={latency} checked={count} "
        simulation = (folder / f"{case}.log").read_text()
        if marker not in simulation:
            raise ValueError(f"{case}: missing VCS pass marker for latency {latency}")
        if calibrated:
            read_q(folder / f"{case}_q.log", pins, period)
            # Each LAUNCH monitor reports the first and last edge of a checked periodic train.
            first = [int(line.split()[2]) for line in simulation.splitlines() if line.startswith("LAUNCH ")]
            calibration = dict(calibration, launch_range=[min(first), max(first)])
        yield dict(run=folder.name, trial=trial, top=top, corner=corner.upper(), period=int(period) * 1000,
                   latency=latency, pins=pins, words=words, calibration=calibration)


def render(runs, output):
    cases = [case for folder in runs for case in load_run(folder)]
    if not cases:
        raise ValueError("no checked traces")
    payload = json.dumps(cases, separators=(",", ":")).replace("<", r"\u003c")
    page = (HERE / "viewer.html").read_text().replace("/* DATA */", payload)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(page)
    print(f"{output}: {len(cases)} cases, {sum(len(c['pins']) for c in cases)} receiver traces")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path, help="VCS log directories with pin_checks.json")
    parser.add_argument("-o", "--output", type=Path, default=HERE.parent / "build/traceview.html")
    args = parser.parse_args()
    try:
        render(args.runs, args.output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
