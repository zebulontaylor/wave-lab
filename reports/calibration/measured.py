"""Recheck the compact closed-loop evidence without a simulator or the raw traces."""

from hashlib import sha256
import sys

from replay import BUILD, CORNERS, WORKSPACE, check, digest, read
import gate_run

sys.path.insert(0, str(BUILD.parent))
from closedloop.prepare import bench
from gate import trial
from gate.check import WIDTHS

CLOCK = WORKSPACE / "wave-array/calibration"
TAGS = tuple(c[:2] for c in CORNERS)


def check_pin(pin, first, count, period_fs, rows, name):
    check(pin["captures"] == count and pin["changes"] > 0 and pin["first_capture_fs"] == first
          and pin["last_capture_fs"] == first + (count - 1) * period_fs,
          f"{name}: wrong capture index or count")
    for bit, edge in (("0", ":fall"), ("1", ":rise")):
        row = rows[name + edge]
        margins = [1000 * max(0, row[k] + 20) for k in ("setup_ps", "hold_ps")]
        check(pin["margins_fs"][bit] == margins, f"{name}: wrong aperture")


def check_probe(cal, taps, table, characterization, latency=2):
    ref = table["reference_ps"] * 1000
    times = [cal[k + "_fs"] for k in ("reset_release", "request", "lock", "run", "first_source",
             "recalibrate", "drained", "stop", "unlock", "next_request", "next_lock", "next_run", "restart")]
    check(all(a < b for a, b in zip(times, times[1:])) and cal["drain_cycles"] == latency + 1 and
          cal["restart_words"] == 4 and cal["reference_ps"] * 1000 == ref, "invalid clock handoff")
    for prefix in ("", "next_"):
        req = cal[prefix + "request_fs"]
        check(cal[prefix + "lock_fs"] == req + 4 * ref + 137000 and cal[prefix + "run_fs"] == req + 8 * ref,
              "changed clock lock or synchronization")
    check((cal["drained_fs"] - cal["first_source_fs"]) % (cal["period_ps"] * 1000) == 0,
          "partial drain pulse")
    samples = cal["samples"]
    check([p["level"] for p in samples] == [1, 0, 1, 0], "missing sensor polarity or restart")
    for i, sample in enumerate(samples):
        start, end = ("reset_release_fs", "request_fs") if i < 2 else ("unlock_fs", "next_request_fs")
        launched, observed = sample["launch_fs"], sample["observation_fs"]
        check(cal[start] < launched < min(sample["edge_fs"]) <= max(sample["edge_fs"]) < observed < cal[end]
              and observed == cal[end] - (5 if i % 2 else 13) * ref
              and launched - observed == samples[0]["launch_fs"] - samples[0]["observation_fs"]
              and ref < observed - launched < 2 * ref, "probe outside measurement interval")
        # The controller receives the registered taps, one reference edge after capture.
        normalized = sample["taps"] if sample["level"] else sample["taps"] ^ 3
        entry, = [r for r in table["entries"] if r["lo"] <= normalized <= r["hi"]]
        check(normalized == sample["normalized"] == characterization["code"] and
              entry["clk_code"] == cal["clk_code"] and entry["period_ps"] == cal["period_ps"],
              "observed taps disagree with requested clock")
    rows = {r["name"]: r for r in characterization["endpoints"]}
    check(set(taps) == {"sample0", "sample1"}, "missing sensor tap")
    for b, name in enumerate(("sample0", "sample1")):
        pin = taps[name]
        first = samples[0]["edge_fs"][b] - 2 * ref
        for p in samples:
            check(len(p["edge_fs"]) == 2 and p["edge_fs"][b] - first ==
                  p["observation_fs"] - samples[0]["observation_fs"] + 2 * ref, "wrong sensor clock edge")
        check(pin["last_capture_fs"] >= cal["restart_fs"] - 2 * ref and pin["changes"] == 5,
              "incomplete sensor check")
        check_pin(pin, first, pin["captures"], ref, rows, name + "/D")


def verify(run, folder, timing, sensor, table, table_dir=None, *, generator=bench, timing_path=None,
           latency=2):
    manifest = run["manifest"]
    gate = read(folder / "manifest.json")
    h = manifest["sha256"]
    expected = WIDTHS.get(manifest["top"])
    if "custom" in manifest:
        n, m = trial.custom.widths(manifest["custom"])
        expected = n, 0, m
        vectors = trial.custom.FILE
        check(h[vectors] == gate["sha256"][vectors], "changed packed stimulus")
    counts = tuple(len(manifest[k]) for k in ("launches", "middles", "captures"))
    check(counts == expected and not manifest["middles"],
          "wrong closed-loop register counts")
    check(latency in (2, 3) and latency == table.get("capture_cycles", 2), "wrong capture depth")
    if latency == 3:
        check(h["capture_cycles.txt"] == sha256(b"3\n").hexdigest(), "wrong staged latency")
    receivers = counts[2]
    check(manifest == dict(gate, sha256=h, check_launch_clocks=True) and manifest["words"] == 10000,
          "different closed-loop tile")
    source = generator(run["trial"], manifest, table)
    check(sha256(source.encode()).hexdigest() == h["gate_tb.sv"] and
          digest(CLOCK / "wave_clock.sv") == h["controller.sv"], "controller or testbench changed")
    check(h["table.json"] == digest((table_dir or folder) / "table.json"), "wrong preset table")
    check(h["timing.json"] == digest(timing_path or folder / "timing.json")
          == table["sha256"]["timing.json"], "closed-loop timing.json changed")
    check(h["directional.json"] == digest(folder / "directional.json"), "closed-loop directional.json changed")
    check(h["routed.v"] == table["sha256"]["routed.v"] and
          h["sensor.v"] == sensor["sha256"]["routed.v"] and
          h["sensor_timing.json"] == sensor["sha256"]["timing.json"] and
          gate_run.json_digest(run["sensor_manifest"]) == h["sensor_manifest.json"] and
          run["sensor_manifest"]["annotation"] == sensor["annotation"], "sensor or tile mismatch")
    cases, logs = run["cases"], run["evidence"]
    check(run["compiler"] == gate_run.BASELINE and set(cases) == set(TAGS), "incomplete VCS run")
    inputs = dict(h, **{"manifest.json": gate_run.json_digest(manifest)})
    for tag, case in cases.items():
        check(case["sha256"] == inputs and case["annotation"] == manifest["annotation"][tag] and
              case["sensor_annotation"] == sensor["annotation"][tag] and
              h[tag + ".sdf"] == case["annotation"]["sdf_sha256"] == table["sha256"][tag + ".sdf"]
              and h["sensor_" + tag + ".sdf"] == sensor["sha256"][tag + ".sdf"], "SDF mismatch")
        check(case["top"] == manifest["top"] and case["passed"] and case["first_bad_launch"] is None and
              case["words"] == 10000 and case["expected_latency"] == latency and case["seed"] == manifest["seed"]
              and 0 < case["other_epoch_mismatches"] <= case["words"], "invalid arithmetic check")
        cal = case["calibration"]
        check_probe(cal, case["sensor_pins"], table, sensor["corners"][tag], latency)
        if latency == 3:
            check(cal["restart_bits"] == receivers * cal["restart_words"], "incomplete restart")
        p = cal["period_ps"] * 1000
        check(cal["recalibrate_fs"] > cal["first_source_fs"] + (case["words"] + latency - 1) * p,
              "recalibration interrupted the data stream")
        c, = [c for c in timing["corners"] if c["name"].startswith(tag + "_")]
        rows = {r["name"]: r for r in c["endpoints"]}
        check(len(case["pins"]) == receivers, "incomplete receivers")
        for bit, name in enumerate(manifest["captures"]):
            pin = case["pins"][name + "/D"]
            first = cal["first_source_fs"] + latency * p + pin["insertion_fs"]
            check(pin["bit"] == bit, "wrong output bit")
            check_pin(pin, first, case["words"], p, rows, name + "/D")
        traces = [f"{tag}_bit{bit}_events.log" for bit in range(receivers)]
        traces.extend([f"{tag}_{kind}.log" for kind in ("calibration", "q", "stimulus")])
        check(all(len(logs[f]) == 64 for f in traces + [tag + ".log", f"compile_{tag}.log"]),
              "missing CAE trace hashes")
    check(gate_run.json_digest(cases) == logs["pin_checks.json"], "stale CAE pin checks")
