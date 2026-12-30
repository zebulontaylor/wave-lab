"""Verify the CAE sensor apertures and both complete source/bridge handshakes."""

import argparse
import json
import sys
from pathlib import Path

if __package__:
    from . import stage
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from autoclock import stage

# The standalone gate checker loads scripts/compare.py as "compare".
# Preserve the layout tools' module and the lab's check package.
original_paths = sys.path[:]
previous_compare = sys.modules.pop("compare", None)
try:
    from closedloop import check_run as routed
    from gate import check as pins
    import vcs
finally:
    sys.path[:] = original_paths
    sys.modules.pop("compare", None)
    if previous_compare is not None:
        sys.modules["compare"] = previous_compare

EVENTS = ("REQUEST", "LOCK", "RUN", "RETUNE", "PAUSE", "DRAIN", "STOP", "UNLOCK")


def handshake(trace, table):
    """Keep all digital source edges, including pulses blocked by the latch."""
    if set(trace) != {*EVENTS, "RESET", "RAW", "BRIDGE", "LOW", "R", "L", "C", "D"}:
        raise ValueError("unexpected trace records")
    (end,), = trace["RESET"]
    if any(len(trace[k]) != 2 for k in EVENTS) or end != 30_000_000:
        raise ValueError("expected reset followed by two complete training cycles")
    bursts = []
    edges = 0
    ref = table["reference_ps"] * 1000
    for epoch in range(2):
        marks = [trace[k][epoch][0] for k in EVENTS]
        req, lock, run, tune, pause, drain, stop, unlock = marks
        if marks != sorted(set(marks)) or req <= end:
            raise ValueError("clock-change events out of order")
        _, code, period, high = map(int, trace["REQUEST"][epoch])
        entry, = [e for e in table["entries"] if e["clk_code"] == code]
        if (period, high) != (entry["period_ps"], entry["high_ps"]):
            raise ValueError("period or duty does not match the requested preset")
        t, width = 1000 * period, 1000 * high
        # Reference edge 26 completes the probe after reset or unlock.
        first_ref = (end + ref // 2) // ref * ref + ref // 2
        if (lock != req + 4 * ref + 137000 or run != req + 8 * ref or tune != run + ref // 2
                or req != first_ref + 25*ref):
            raise ValueError("bad lock delay, synchronization or probe duration")
        raw = range(lock + t - width, stop, t)
        if not raw or len(raw) > len(trace["RAW"])-edges:
            raise ValueError("invalid burst duration")
        start, finish = edges, edges + len(raw)
        low = trace["LOW"][start:finish]
        if low != [(r + width,) for r in raw]:
            raise ValueError("source low edge missed or off schedule")
        if unlock != (raw[-1] + (width if raw[-1] + width >= stop else t)) + 1000:
            raise ValueError("unexpected unlock edge")
        cmd, busy = [0, 0], 0
        launches, changes = [], []
        for i, rise in enumerate(raw, start):
            active = int(run < rise < pause)
            enable, idle = cmd[0], int(busy == 0)
            if trace["RAW"][i] != (rise, str(active), str(enable), str(idle)):
                raise ValueError(f"source edge or enable mismatch at {rise} fs")
            if enable:
                launches.append(rise)
            busy = 3 if enable else max(0, busy-1)
            cmd = [cmd[1], active]
            after = [cmd[0], int(busy == 0)]
            if trace["BRIDGE"][i] != (rise+1, *map(str, after)):
                raise ValueError(f"incorrect bridge response at {rise} fs")
            if after != [enable, idle]:
                changes.append([rise, *after])
        if (len(launches) < 4 or launches != list(range(launches[0], drain - 2*t, t))
                or launches[-1] + 3*t != drain or raw[-1] <= drain or busy):
            raise ValueError("incomplete launch stream or missing drain")
        for event, ack in ((launches[0], pause), (drain, stop)):
            if not 2*ref < ack - event < 3*ref:
                raise ValueError("unexpected bridge acknowledgment delay")
        bursts.append(dict(zip((k.lower()+"_fs" for k in EVENTS), marks),
                           clk_code=code, period_ps=period, high_ps=high,
                           first_raw_fs=raw[0], raw_count=len(raw), bridge_changes=changes,
                           first_launch_fs=launches[0], launches=len(launches)))
        end, edges = unlock, finish
    if any(len(trace[k]) != edges for k in ("RAW", "LOW", "BRIDGE")):
        raise ValueError("unexpected raw edges")
    if bursts[0]["clk_code"] != bursts[1]["clk_code"]:
        raise ValueError("inconsistent readings at a fixed corner")
    return bursts


def observation(tag, path, trace, manifest, sensor, clocks):
    """Recheck both decoded sensor samples and their physical D-pin histories."""
    bursts = handshake(trace, manifest)
    first, second = bursts
    cal = dict(first, next_request_fs=second["request_fs"], reset_release_fs=trace["RESET"][0][0])
    measured = sensor["corners"][tag]
    endpoints = {row["name"]: row for row in measured["endpoints"]}
    samples, checks = routed.sensor_trace(trace, clocks, endpoints, sensor["uncertainty_ps"], cal, manifest)
    if any(s["normalized"] != measured["code"] for s in samples):
        raise ValueError(f"{tag} readings differ from characterization")
    return dict(bursts=bursts, taps=samples, sensor_pins=checks, insertions_fs=clocks,
                log_sha256=stage.digest(path), annotation=sensor["annotation"][tag])


def check(trial, logs):
    manifest = json.loads((trial / "manifest.json").read_text())
    if manifest != stage.expected(trial.name)[1]:
        raise ValueError("trial manifest differs from generated inputs")
    files = {**manifest["sha256"], "manifest.json": stage.digest(trial / "manifest.json")}
    for name, digest in files.items():
        if stage.digest(trial / name) != digest or stage.digest(logs / name) != digest:
            raise ValueError(f"stale source or snapshot {name}")
    sensor = json.loads(stage.SENSOR.read_text())
    result = {}
    for tag in stage.TAGS:
        sdf = tag + ".sdf"
        vcs.check_annotation((logs / f"compile_{tag}.log").read_text(),
                             {f"../autoclock/{trial.name}/{sdf}": "autoclock_tb.sensor"})
        if (logs / f"{tag}.log").read_text().splitlines().count("PASS autoclock_tb") != 1:
            raise ValueError(f"missing or repeated PASS for {tag}")
        path = logs / f"{tag}_clock.log"
        trace = routed.events(path)
        clocks = pins.clock_insertions((trial / sdf).read_text(), ["launch", "sample0", "sample1"])
        result[tag] = observation(tag, path, trace, manifest, sensor, clocks)
    return dict(manifest=manifest, cases=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("logs", type=Path)
    args = parser.parse_args()
    report = check(args.trial, args.logs)
    (args.logs / "autoclock.json").write_text(json.dumps(report, indent=2)+"\n")
    for tag, row in report["cases"].items():
        b = row["bursts"][0]
        print(f"PASS {tag} code={b['clk_code']} T={b['period_ps']} ps high={b['high_ps']} ps"
              f" launches={[e['launches'] for e in row['bursts']]} plus three drain edges per burst")
