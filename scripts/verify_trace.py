#!/usr/bin/env python3
"""Cross-check continuous VCS destination transitions against the routed capture margins."""

import argparse
from bisect import bisect_left
import json
from pathlib import Path

from compare import BUILD, read, validate
from vcs import GATE_CASES


def inspect(lines, margins, period_ps, words, *, expected_edges_fs=None):
    """Check periodic captures or an independently predicted list of absolute receiver edges."""
    if (period_ps is None) == (expected_edges_fs is None):
        raise ValueError("provide either a period or explicit receiver edges")
    if expected_edges_fs is not None:
        if (len(expected_edges_fs) != words or any(type(t) is not int or t < 0 for t in expected_edges_fs)
                or any(a >= b for a, b in zip(expected_edges_fs, expected_edges_fs[1:]))):
            raise ValueError("expected one increasing integer-fs receiver edge per word")
    times, bits, samples = [], [], []
    end = None
    previous = -1
    for number, line in enumerate(lines, 1):
        row = line.split()
        if len(row) < 2 or end is not None:
            raise ValueError(f"line {number}: malformed or past E")
        t = int(row[1])
        if t < max(0, previous):
            raise ValueError(f"line {number}: timestamps are out of order")
        previous = t
        if row[0] == "D" and len(row) == 3 and row[2] in ("0", "1", "x", "z"):
            times.append(t)
            bits.append(row[2])
        elif row[0] == "C" and len(row) == 4 and row[3] in ("0", "1"):
            if int(row[2]) != len(samples):
                raise ValueError(f"line {number}: missing or repeated launch")
            if expected_edges_fs is not None:
                if len(samples) >= words or t != expected_edges_fs[len(samples)]:
                    raise ValueError(f"line {number}: unexpected capture time")
            elif samples and t != samples[-1][0] + 1000 * period_ps:
                raise ValueError(f"line {number}: unexpected capture spacing")
            samples.append((t, row[3]))
        elif row[0] == "E" and len(row) == 2:
            end = t
        else:
            raise ValueError(f"line {number}: bad event")
    if not times or len(samples) != words or end is None:
        raise ValueError(f"incomplete trace with {len(times)} changes and {len(samples)} captures")

    # Search through the larger of the two polarity-specific apertures.
    # An earlier transition can have a larger setup requirement than a later one.
    pre = max(m[0] for m in margins.values())
    post = max(m[1] for m in margins.values())
    if samples[0][0] < pre or end < samples[-1][0] + post:
        raise ValueError("incomplete observation interval")
    for i, (capture, expected) in enumerate(samples):
        position = bisect_left(times, capture)
        if not position or bits[position - 1] != expected:
            raise ValueError(f"launch {i} at {capture} fs: D did not hold expected bit {expected}")
        j = bisect_left(times, capture - pre)
        while j < len(times) and times[j] <= capture + post:
            before, after = margins.get(bits[j], (pre, post))
            dt = times[j] - capture
            if dt == 0 or -before < dt < after:
                raise ValueError(f"launch {i}: D changed to {bits[j]} at capture {dt:+d} fs")
            j += 1
    return dict(captures=len(samples), changes=len(times), first_capture_fs=samples[0][0],
                last_capture_fs=samples[-1][0], margins_fs=margins)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path)
    args = parser.parse_args()
    results = {}
    data = read(BUILD / "route/parity_wave/timing.json")
    validate(data)
    u = data["uncertainty_ps"]
    for tag, period, latency in GATE_CASES:
        case = f"{tag}_{period}"
        corner, = [c for c in data["corners"] if c["name"].startswith(tag + "_")]
        margins = {}
        for bit, direction in (("0", "fall"), ("1", "rise")):
            row, = [r for r in corner["endpoints"] if r["name"] == "_126_/D:" + direction]
            margins[bit] = [1000 * max(0, row[k] + u) for k in ("setup_ps", "hold_ps")]
        try:
            with (args.logs / (case + "_events.log")).open() as f:
                result = inspect(f, margins, period, 10000)
        except (OSError, ValueError) as error:
            raise SystemExit(f"{case}: {error}") from error
        results[case] = dict(**result, expected_latency=latency)
        print(f"{case}: {result['captures']} correct captures, {result['changes']} D transitions")
    (args.logs / "pin_checks.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
