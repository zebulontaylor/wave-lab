"""Verify CAE traces, then recover the exact rows used by the link inspector."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

from schedule import Design, HERE, ROWS, WORDS, exercise

FEC = HERE.parents[2] / "wave-array/surfing/fec"
sys.path.insert(0, str(FEC))
from decoder import decode
from gearbox import projected, vectors

ARCHIVE = HERE / "landmarks.json"
OVERLAP = HERE / "overlap.json"
MODES = {"banked": ("fec_link_tb", Design()), "striped": ("fec_striped_tb", Design(striped=True, slots=9))}


def require(test, message):
    if not test:
        raise ValueError(message)


def checked_trace(mode, directory):
    """Rebuild the byte-exact CAE records before parsing any events."""
    top, design = MODES[mode]
    text, trace = vectors.fixture(design.edges()["rx_first"] - ROWS + 1)
    return text, trace, record(directory, text, trace, top, vectors.GROUPS)


def record(directory, text, trace, top, frames):
    image = text.encode()
    log = ("\n".join(trace) + "\n").encode()
    marker = f"PASS {top} frames={frames}"
    if directory is not None:
        summary = (directory/"summary.log").read_text().splitlines()
        for line in (f"VCS Y-2026.03_Full64  top {top}", marker, "Regression exit code 0",
                     "Log transfer exit code 0, validation exit code 0"):
            require(summary.count(line) == 1, f"missing or duplicate marker {line}")
        require((directory/"link.hex").read_bytes() == image, "different link fixture")
        require((directory/"link.log").read_bytes() == log, "different link trace")
    return dict(marker=marker, link_hex_sha256=sha256(image).hexdigest(),
                link_log_sha256=sha256(log).hexdigest())


def unpack(rows, c):
    return tuple((row >> (320*c + i*10)) & 1023 for row in rows for i in range(32))


def landmarks(image, trace, design, frames=vectors.GROUPS):
    """Check every post-reset timestamp, including gaps inside partial groups."""
    inputs = [row.split() for row in image.splitlines()[1:]]
    reset = max(i for i, row in enumerate(inputs) if row[0] == "1")
    entries = [i for i, row in enumerate(inputs) if i > reset and row[1] == "1"]
    times = [entries[k:k+ROWS] for k in range(0, len(entries), ROWS)]
    require(len(times) == frames, "wrong group count")
    budget = exercise(design, times)
    events = {name: {} for name in "TCR"}
    for event in trace:
        name, tick, *fields = event.split()
        if int(tick) > reset:
            require(int(tick) not in events[name], "duplicate edge")
            events[name][int(tick)] = fields
    groups = []
    for accepted in times:
        edge = design.edges(accepted[-1])
        batch = {}
        for stream, start in (("T", "tx_first"), ("C", "channel_sample"), ("R", "rx_first")):
            records = [events[stream].pop(edge[start]+r) for r in range(ROWS)]
            if stream != "C":
                require([row[0] for row in records] == ["0"]*16 + ["1"], "last row misplaced")
            if stream == "R":
                require(all(row[1:3] == records[0][1:3] for row in records), "status changed")
                corrected, failed = (int(field, 16) for field in records[0][1:3])
            batch[stream] = [int(row[-1], 16) for row in records]
        batch["input"] = [int(inputs[i][2], 16) for i in accepted]
        groups.append(dict(input=accepted, edges=edge, data=batch, corrected=corrected, failed=failed))
    require(not any(events.values()), "unexpected post-reset transfer")
    return groups, budget


def inspect_words(group, counts, check_decoder):
    words = []
    for c in range(WORDS):
        original, tx, received, rx = (
            unpack(group["data"][key], c) for key in ("input", "T", "C", "R"))
        require(tx[:514] == original[:514], "message changed on TX")
        bad = bool(group["failed"] & (1 << c))
        repaired = (group["corrected"] >> (4*c)) & 15
        changes = [[i, b] for i, (a, b) in enumerate(zip(tx, received)) if a != b]
        require(rx == (received if bad else tx), "incorrect returned symbols")
        require(repaired == (0 if bad else len(changes)), "incorrect reported count")
        if check_decoder:
            answer = decode(received)
            require((answer.word, answer.failed, answer.corrected) == (rx, bad, repaired),
                    "decoder disagrees with the link")
        counts["failed" if bad else "corrected" if repaired else "clean"] += 1
        counts["changed_symbols"] += len(changes)
        counts["changed_parity"] += sum(i >= 514 for i, _ in changes)
        counts["at_limit"] += repaired == 15
        words.append(dict(tx="".join(f"{v:03x}" for v in tx), changes=changes,
                          failed=bad, corrected=repaired))
    return words


def inspect(groups, check_decoder=False):
    """Compact the two full traces only after checking data and timing agreement."""
    counts = Counter()
    rows = []
    for banked, striped in zip(groups["banked"], groups["striped"], strict=True):
        for field in ("input", "data", "corrected", "failed"):
            require(banked[field] == striped[field], f"designs disagree on {field}")
        words = inspect_words(banked, counts, check_decoder)
        rows.append(dict(input=banked["input"], banked=banked["edges"],
                         striped=striped["edges"], words=words))
    return rows, dict(counts)


def verify(capture=None, check_decoder=False):
    archive = {}
    groups = {}
    for mode, (_, design) in MODES.items():
        image, trace, entry = checked_trace(mode, capture[mode] if capture else None)
        groups[mode], stats = landmarks(image, trace, design)
        entry.update(first=groups[mode][0]["edges"]["rx_first"],
                     last=groups[mode][-1]["edges"]["rx_last"],
                     gaps=stats["output_gap_ticks"])
        archive[mode] = entry
    rows, archive["words"] = inspect(groups, check_decoder)
    archive["first_input"] = rows[0]["input"][0]
    archive["last_input"] = rows[-1]["input"][-1]
    archive["groups"] = len(rows)
    if capture:
        ARCHIVE.write_text(json.dumps(archive, indent=2, sort_keys=True) + "\n")
    else:
        require(archive == json.loads(ARCHIVE.read_text()), "changed trace or landmarks")
    return rows


def overlap(capture=None, check_decoder=False):
    """Keep the timed event run separate from the two settled-RTL traces."""
    text, trace = projected.fixture()
    archive = record(capture, text, trace, "fec_projected_tb", projected.GROUPS)
    probes, records = [], []
    for row in trace:
        if row.startswith("P "):
            _, tick, launches, partials = row.split()
            require(len(launches) == 320 and len(partials) == 1200, "truncated overlap record")
            probes.append(dict(tick=int(tick), launch=launches, partial=partials))
        else:
            records.append(row)
    require([p["tick"] for p in probes] == list(range(144, 296)), "missing overlap")
    groups, stats = landmarks(text, records, Design(pipe=True), projected.GROUPS)
    counts, rows = Counter(), []
    for group in groups:
        rows.append(dict(input=group["input"], projected=group["edges"],
                         words=inspect_words(group, counts, check_decoder)))
    archive.update(first_input=groups[0]["input"][0], last_input=groups[-1]["input"][-1],
                   first_result=groups[0]["edges"]["rx_first"], last_result=groups[-1]["edges"]["rx_last"],
                   groups=len(groups), gaps=stats["output_gap_ticks"], words=dict(counts),
                   edges=len(probes), simultaneous_engines=16, first_probe=probes[0]["tick"],
                   last_probe=probes[-1]["tick"], period_ps=950, sample_offset_ps=500)
    if capture:
        OVERLAP.write_text(json.dumps(archive, indent=2, sort_keys=True) + "\n")
    else:
        require(archive == json.loads(OVERLAP.read_text()), "changed event trace or landmarks")
    return rows, probes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("BANKED", "STRIPED"))
    parser.add_argument("--capture-projected", type=Path)
    args = parser.parse_args()
    capture = dict(zip(MODES, args.capture)) if args.capture else None
    rows = verify(capture, check_decoder=True)
    print(f"PASS {len(rows)} link groups, exact CAE traces and independent decoder")
    pulses, probes = overlap(args.capture_projected, check_decoder=True)
    print(f"PASS {len(pulses)} timed groups and {len(probes)} simultaneous samples of all 16 engines")
