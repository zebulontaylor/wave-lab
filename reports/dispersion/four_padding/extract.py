"""Match each receiver transition to the corresponding VCS driver probe."""

import argparse
from collections import defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import struct

from analyze import CONFIG, HERE, PHYS, as_csv, delays, require


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def receiver(text, probes, row, period_fs):
    """Return a fingerprint of actual, same-polarity probe times on changed bits."""
    count = len(probes)
    last_time = -1
    current = previous = None
    events = captures = stable_pulses = d_count = 0
    edges = []
    lines = text.splitlines()
    for line in lines[:-1]:
        kind, time, *fields = line.split()
        time = int(time)
        require(time > last_time, f"out of order at {time}")
        last_time = time
        if kind == "D":
            value, = fields
            require(value in ("0", "1") and value != current, f"invalid D at {time}")
            current = value
            driver_time = time - row["rise_fs" if value == "1" else "fall_fs"]
            require(probes.pop(driver_time, None) == value,
                    f"{row['driver']} missing transition to {value} at {driver_time}")
            events += 1
            d_count += 1
            continue
        require(kind == "C" and fields == [str(captures), current], f"wrong D at {captures}")
        if captures == 0:
            require(current == "0" and events == 1, "unexpected initial value")
            start = time
        else:
            require(time == start + captures * period_fs, "unexpected capture time")
            # A value that toggles and returns before capture has no changed-bit arrival.
            if current != previous:
                require(events % 2 == 1, "missing final transition")
                edges.append(driver_time if current == "1" else -driver_time)
            else:
                stable_pulses += events > 0
                edges.append(0)
        previous = current
        events = 0
        captures += 1
    end = start + (captures - 1) * period_fs + period_fs * 9 // 10
    require(captures == 10000 and not events and lines[-1] == f"E {end}", "incomplete run")
    return dict(probes=count, d_events=d_count, unmatched_probes=len(probes),
                rises=sum(e > 0 for e in edges), falls=sum(e < 0 for e in edges),
                unchanged_with_activity=stable_pulses,
                changed_probe_sha256=sha256(struct.pack("<9999q", *edges)).hexdigest())


def collect(record, files):
    style = record["style"]
    design, period = CONFIG[style]
    run = PHYS / "build/vcs" / record["run"]
    key = f"tt_{period}"
    check = json.loads((run / "pin_checks.json").read_text())[key]
    manifest = json.loads((run / "manifest.json").read_text())
    summary = (run / "summary.log").read_text().splitlines()
    passed = check["passed"]
    status = record["status"]
    require("VCS Y-2026.03_Full64  top gate_tb" in summary and "Regression exit code 0" in summary
            and f"Log transfer exit code 0, validation exit code {status}" in summary
            and re.search(rf"^PASS gate_tb period_ps={period} expect_cycles=4 checked=10000 ",
                          (run / f"{key}.log").read_text(), re.M)
            and status == int(not passed) and check["words"] == 10000, f"invalid run {run}")
    require(passed or all(": D changed to " in e for e in check["errors"]), "non-timing failure")
    require(manifest["depth"]["trial"] == design
            and manifest["depth"]["directed_sha256"] == record["stimulus"]
            and digest(run / "tt.sdf") == check["annotation"]["sdf_sha256"]
            and '/tt.sdf", dut, , , "MAXIMUM")' in (run / "gate_tb.sv").read_text(), run)
    for name, expected in (check["sha256"] | manifest["sha256"]).items():
        require(digest(run / name) == expected, f"changed {name}")
    payload = {name: (run / name).read_text() for name in ("cells.v", "tt.sdf")}
    require(files.setdefault(style, payload) == payload, "layout changed between streams")
    rows = list(delays(style, (run / "routed.v").read_text(), payload["tt.sdf"], payload["cells.v"]))
    probe = run / f"{key}_probe.log"
    pins = defaultdict(dict)
    for line in probe.read_text().splitlines():
        tag, t, pin, value = line.split()
        time = int(t)
        require(tag == "P" and time not in pins[pin] and value in ("0", "1"), line)
        pins[pin][time] = value
    require({row["driver"] for row in rows} == pins.keys() == set(manifest["depth"]["probes"]), run)
    hashes = {name: digest(run / name) for name in ("pin_checks.json", "manifest.json", "summary.log",
                                                   "routed.v", "tt.sdf", "cells.v", probe.name,
                                                   f"{key}.log", f"{key}_stimulus.log")}
    for field, name in (("trace_sha256", probe.name), ("report_sha256", "pin_checks.json"),
                        ("manifest_sha256", "manifest.json")):
        require(record.get(field, hashes[name]) == hashes[name], name)
    results = []
    for row in rows:
        bit = row["index"]
        require(check["pins"][row["pin"]]["bit"] == bit, f"wrong bit at {bit}")
        path = run / f"{key}_bit{bit}_events.log"
        hashes[path.name] = digest(path)
        stats = receiver(path.read_text(), pins[row["driver"]], row, period * 1000)
        results.append(dict(style=style, source=f"{record['source']:02b}", index=bit,
                            timing_pass=passed, **stats))
    source = dict(**record, files=hashes, errors=check.get("errors", []))
    print(run.name, style, record["source"], sum(r["rises"] + r["falls"] for r in results),
          "changed bits", source["errors"], flush=True)
    return results, source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    records = json.loads(args.results.read_text())
    require(len(records) == 12 and {(r["style"], r["source"]) for r in records} ==
            {(s, i) for s in CONFIG for i in range(4)}, "expected four streams on three layouts")
    files, matches, sources = {}, [], []
    for record in records:
        rows, info = collect(record, files)
        matches.extend(rows)
        sources.append(info)
    raw = gzip.compress(json.dumps(files).encode(), mtime=0)
    (HERE / "sdf.json.gz").write_bytes(raw)
    csv = as_csv(matches)
    (HERE / "matches.csv").write_text(csv)
    data = dict(archive_sha256=sha256(raw).hexdigest(), matches_sha256=sha256(csv.encode()).hexdigest(),
                runs=sources)
    (HERE / "sources.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
