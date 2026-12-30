"""Check every routed launch and capture clock, D aperture and delayed Q transition."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from oscillator import stage
from oscillator.stage import check, digest, read
from gate.check import clock_insertions, reference
from gate.launch import EDGES, TRIPLET, requirements
from verify_trace import inspect
import vcs


def delays(sdf, pins):
    # clock_insertions follows the first MAXIMUM triplet through the buffer tree.
    # Swap the two triplets to follow a fall through the same non-inverting tree.
    falling = re.sub(f"({TRIPLET})({TRIPLET})", r"\3\1", sdf)
    pattern = r"\(INSTANCE (\w+)\)\s+\(DELAY\s+\(ABSOLUTE\s+\(IOPATH \(posedge CLK\) Q"
    paths = re.findall(pattern + TRIPLET * 2, sdf)
    q = {p: {"1": int(r.replace(".", "")), "0": int(f.replace(".", ""))} for p, r, f in paths}
    check(len(paths) == len(pins) and set(q) == set(pins), "incomplete clock-to-Q arcs")
    return clock_insertions(sdf, pins), clock_insertions(falling, pins), q


def events(path, pairs):
    rows = defaultdict(list)
    previous = 0
    lines = path.read_text().splitlines()
    end = pairs[-1][1] + 100_000_000
    check(lines and lines[-1] == f"E {end}", "incomplete trace")
    for line in lines[:-1]:
        kind, stamp, pin, bit = line.split()
        t, i = int(stamp), int(pin)
        check(kind in ("K", "D", "Q") and bit in ("0", "1", "x", "z")
              and 0 <= i < 104 + (kind == "K") and previous <= t <= end,
              f"bad event {line}")
        rows[kind, i].append((t, bit))
        previous = t
    root = [(t, b) for r, f in pairs for t, b in ((r, "1"), (f, "0"))]
    check(rows["K", 104] == root, "root clock differs from measured edges")
    return rows, end


def pin_trace(clocks, d, q, expected, margins, delay, end):
    # Reconstruct the D value at each real leaf edge from all its changes.
    check(len(clocks) == len(expected), "wrong clock count")
    samples = [(t, f"C {t} {i} {b}") for i, (t, b) in enumerate(zip(clocks, expected))]
    changes = [(t, f"D {t} {b}") for t, b in d]
    lines = [line for _, line in sorted(changes + samples, key=lambda p: p[0])]
    inspect(lines + [f"E {end}"], margins, None, len(expected), expected_edges_fs=clocks)

    # Ignore unknown startup captures. Thereafter require every Q change at its
    # exact annotated time, including transitions produced by the drain.
    previous = next((b for t, b in reversed(q) if t < clocks[0]), "x")
    predicted = []
    for index, (t, b, limit) in enumerate(zip(clocks, expected, clocks[1:] + [end])):
        if b != previous:
            check(t < t + delay[b] < limit, f"clock-to-Q outside cycle {index}")
            predicted.append((t + delay[b], b))
        previous = b
    observed = [(t, b) for t, b in q if t >= clocks[0]]
    for i, (actual, wanted) in enumerate(zip(observed, predicted)):
        check(actual == wanted, f"Q change {i}: got {actual}, expected {wanted}")
    check(len(observed) == len(predicted), f"expected {len(predicted)} Q changes, got {len(observed)}")
    return len(observed)


def verify_case(trial, logs, tag, entry, gate, mode):
    simulation = logs / f"{tag}.log"
    check(simulation.read_text().splitlines().count("PASS oscillator_tb") == 1, "missing simulation pass")
    vcs.check_annotation((logs / f"compile_{tag}.log").read_text(),
                         {f"../oscillator/{trial.name}/{tag}.sdf": "oscillator_tb.dut"})
    path = trial / f"{tag}.raw.sdf"
    check(digest(path) == gate["annotation"][tag]["raw_sdf_sha256"], "changed raw SDF")
    inputs = requirements(path.read_text(), gate["launches"])
    timing = read(trial / "timing.json")
    corner, = [c for c in timing["corners"] if c["name"].startswith(tag + "_")]
    rows = {r["name"]: r for r in corner["endpoints"]}
    uncertainty = 1000 * timing["uncertainty_ps"]

    pins = gate["launches"] + gate["captures"]
    rise, fall, delay = delays((trial / f"{tag}.sdf").read_text(), pins)
    pairs = read(stage.CLOCK / f"{tag}.json")["gated_fs"]
    stream = stage.words(int(gate["seed"], 16), len(pairs))
    answers = [reference(gate["top"], word) for word in stream[:-2]]
    mismatches = sum(a != b for a, b in zip(answers[1:-2], answers[2:-1]))
    check(mismatches > 0, "one-cycle and two-cycle predictions indistinguishable")
    trace = logs / f"{tag}_events.log"
    changes, end = events(trace, pairs)
    counts = {bank: dict(d_changes=0, q_changes=0) for bank in ("launch", "capture")}
    if mode != "fixed":
        original = read(stage.TILE / "ocv/measured.json")["cases"][tag]["pins"]
        shifts = [rise[p] - original[p + "/D"]["insertion_fs"] for p in gate["captures"]]
        counts["capture"]["rise_shift_vs_100ps_fs"] = [min(shifts), max(shifts)]
    for j, pin in enumerate(pins):
        launch = j < 64
        bank = "launch" if launch else "capture"
        clocks = [(t, b) for r, f in pairs for t, b in ((r + rise[pin], "1"), (f + fall[pin], "0"))]
        check(changes["K", j] == clocks, f"{pin}: clock disagrees with routed SDF")
        sample = [t for t, b in clocks if b == "1"][0 if launch else 2:]
        data = stream if launch else answers
        expected = [str((v >> (j if launch else j - 64)) & 1) for v in data]
        margins = {}
        for level, edge, direction in zip(("1", "0"), EDGES, ("rise", "fall")):
            if launch:
                limits = [inputs[pin][k, edge] for k in ("SETUP", "HOLD")]
            else:
                row = rows[f"{pin}/D:{direction}"]
                limits = [1000 * row[k] for k in ("setup_ps", "hold_ps")]
            margins[level] = [max(0, x + uncertainty) for x in limits]
        try:
            counts[bank]["d_changes"] += len(changes["D", j])
            counts[bank]["q_changes"] += pin_trace(sample, changes["D", j], changes["Q", j],
                                                   expected, margins, delay[pin], end)
        except ValueError as exc:
            raise ValueError(f"{pin} (index 0 is prime): {exc}") from exc
    return dict(pulses=len(pairs), useful_words=entry["launches"], other_index_mismatches=mismatches,
                clock_pins=len(pins), useful_capture_bits=40 * entry["launches"],
                trace_sha256=digest(trace), compile_sha256=digest(logs / f"compile_{tag}.log"),
                simulation_sha256=digest(simulation), **counts)


def verify(trial, logs):
    version = re.findall(r"Compiler version\s*=\s*VCS\s+(\S+)", (logs / "version.log").read_text())
    check(version == [vcs.BASELINE], "wrong VCS compiler")
    saved = read(trial / "manifest.json")
    mode = saved.get("mode", "fixed")
    _, manifest = stage.expected(trial.name, mode)
    check(saved == manifest, "stale trial")
    for file, value in manifest["sha256"].items():
        check(digest(trial / file) == digest(logs / file) == value, f"changed {file}")
    check(digest(trial / "manifest.json") == digest(logs / "manifest.json"), "changed snapshot")
    gate = read(stage.TILE / "manifest.json")
    if mode != "fixed":
        gate["annotation"] = read(stage.PROFILES[mode])["annotation"]
    result = dict(compiler=vcs.BASELINE, manifest=manifest, cases={})
    for tag, entry in manifest["cases"].items():
        try:
            case = verify_case(trial, logs, tag, entry, gate, mode)
            result["cases"][tag] = case
            print(f"PASS {tag}: {case['useful_words']} words, 64 launch pins, 40 receiver pins, n+2")
        except (OSError, ValueError) as exc:
            print(f"FAIL {tag}: {exc}")
            result["cases"][tag] = dict(error=str(exc))
    (logs / "pin_checks.json").write_text(json.dumps(result, indent=2) + "\n")
    return int(any("error" in c for c in result["cases"].values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("logs", type=Path)
    args = parser.parse_args()
    sys.exit(verify(args.trial, args.logs))
