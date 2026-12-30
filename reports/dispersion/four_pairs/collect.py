"""Pack first and last D transitions and toggle counts from saved CAE logs."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from analyze import (FIRST_FS, HERE, LAYOUTS, PERIOD_FS, SHAPE, SIMULATION, STREAMS,
                     WORDS, require, sums)

CASE = "tt_1500"
VCS = HERE.parents[3] / "wave-physical/build/vcs"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def stimulus(path, pin):
    """Check the drive schedule and logical word independently of the C records."""
    rows = path.read_text().splitlines()
    require(len(rows) == WORDS, f"{path} word count")
    inputs = np.empty(WORDS, dtype="<u8")
    answers = np.empty(WORDS, dtype=np.uint64)
    for i, line in enumerate(rows):
        kind, time, index, word, answer = line.split()
        drive = 1000 if i == 0 else FIRST_FS + pin["insertion_fs"] + i * PERIOD_FS - PERIOD_FS // 2
        require(kind == "W" and int(time) == drive and int(index) == i and
                len(word) == 16 and len(answer) == 10, f"{path} launch {i}")
        inputs[i], answers[i] = int(word, 16), int(answer, 16)
    expected = (sums(inputs).astype(np.uint64) << np.arange(0, 40, 10, dtype=np.uint64)).sum(axis=1)
    require(np.array_equal(answers, expected), f"{path} incorrect dot products")
    return inputs, answers


def receiver(path, pin, answers):
    """Check every D edge and C value before reducing each local capture interval."""
    bit = pin["bit"]
    edge = FIRST_FS + 4 * PERIOD_FS + pin["insertion_fs"]
    require(pin["first_capture_fs"] == edge and pin["captures"] == WORDS, path)
    rows = path.read_text().splitlines()
    require(rows[-1] == f"E {edge + (WORDS - 1) * PERIOD_FS + 9 * PERIOD_FS // 10}", path)
    index, previous, value = 0, -1, None
    events = []
    times = np.zeros((WORDS - 1, 3), dtype="<i4")
    for line in rows[:-1]:
        kind, time, *fields = line.split()
        time = int(time)
        require(time > previous, f"{path} out of order at {time}")
        previous = time
        if kind == "D":
            require(fields in (["0"], ["1"]) and fields[0] != value, f"{path} bad D at {time}")
            value = fields[0]
            events.append(time)
            continue
        require(kind == "C" and index < WORDS and time == edge + index * PERIOD_FS and
                fields == [str(index), str(int(answers[index]) >> bit & 1)] and fields[1] == value,
                f"{path} capture {index}")
        if index and events:
            origin = FIRST_FS + index * PERIOD_FS
            times[index - 1] = events[0] - origin, events[-1] - origin, len(events)
        events.clear()
        index += 1
    require(index == WORDS and not events and times[:, 2].max() < 256, f"{path} coverage")
    return times


def collect(run, record):
    case = record[CASE]
    check = json.loads((run / "pin_checks.json").read_text())[CASE]
    summary = (run / "summary.log").read_text().splitlines()
    require("VCS Y-2026.03_Full64  top gate_tb" in summary and "Regression exit code 0" in summary
            and "Log transfer exit code 0, validation exit code 0" in summary, run)
    require(check["passed"] and check["expected_latency"] == 4 and check["words"] == WORDS
            and check["midpoints"] == case["midpoint"] and not record["offset_ps"], run)
    require(check["sha256"] == case["hashes"] and all(digest(run / f) == h for f, h in case["hashes"].items())
            and check["annotation"]["sdf_sha256"] == case["sdf"] == digest(run / "tt.sdf"), run)
    pins = sorted(check["pins"].values(), key=lambda pin: pin["bit"])
    require([pin["bit"] for pin in pins] == list(range(40)), run)
    path = run / f"{CASE}_stimulus.log"
    require(digest(path) == check["stimulus_sha256"], path)
    inputs, answers = stimulus(path, pins[0])
    hashes = {path.name: digest(path)}
    times = np.empty((WORDS - 1, 40, 3), dtype="<i4")
    for bit, pin in enumerate(pins):
        path = run / f"{CASE}_bit{bit}_events.log"
        times[:, bit] = receiver(path, pin, answers)
        hashes[path.name] = digest(path)
    trace = dict(first_fs=times[:, :, 0].reshape(SHAPE), last_fs=times[:, :, 1].reshape(SHAPE),
                 count=times[:, :, 2].reshape(SHAPE).astype(np.uint8))
    source = dict(run=run.name, sdf=case["sdf"], inputs_sha256=sha256(inputs.tobytes()).hexdigest(),
                  insertion_fs=[pin["insertion_fs"] for pin in pins], log_sha256=hashes,
                  sha256={name: sha256(array.tobytes()).hexdigest() for name, array in trace.items()})
    return inputs, trace, source


def pack(vcs, out):
    records = json.loads(SIMULATION.read_text())
    archive, sources = {}, {}
    for stream, label in STREAMS.items():
        for layout in LAYOUTS:
            key = f"{layout}_{label}"
            record = records[key]
            inputs, trace, sources[key] = collect(vcs / record["run"], record)
            require(np.array_equal(archive.setdefault(stream + "_inputs", inputs), inputs),
                    f"{stream} inputs differ")
            archive.update({f"{key}_{name}": array for name, array in trace.items()})
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "traces.npz", **archive)
    (out / "sources.json").write_text(json.dumps(sources, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vcs", type=Path, default=VCS)
    parser.add_argument("--out", type=Path, default=HERE)
    args = parser.parse_args()
    pack(args.vcs, args.out)
