"""Compare arrival and phase bounds for repeated isolated gate responses."""

import csv
from hashlib import sha256
from io import StringIO
import json
from math import ceil, floor
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "wave-eda"))
from variation.surfing import Pulse, SOURCE, STAGES


RECEIVER = SOURCE.parent / "io/results.json"
ERRORS_PCT = (0, 1, 2, 5, 8, 9, 10)


def certify(pulse, launch, error):
    """Check the full launch-to-lock interval, including partial segments."""
    lock = pulse.lock(error)
    if lock is None:
        return {"status": "no_lock", "hop_open_ps": pulse.hop_range(error)}
    left, right = lock["invariant_ps"]
    lo, hi = min(launch[0], left), max(launch[1], right)
    if not pulse.phase[0] <= lo < hi <= pulse.phase[-1]:
        raise ValueError("phase interval extends beyond the interpolated response")
    slopes = [
        1 + scale * (v - u) / (b - a)
        for a, b, u, v in zip(pulse.phase, pulse.phase[1:], pulse.delay, pulse.delay[1:])
        if a < hi and lo < b
        for scale in (1 - error, 1 + error)
    ]
    if not 0 <= min(slopes) <= max(slopes) <= 1:
        raise ValueError(f"arrival map fails monotonicity on [{lo}, {hi}] ps")
    if (pulse.delay_at(lo) * (1 - error) < pulse.hop * (1 + error) - 1e-10 or
            pulse.delay_at(hi) * (1 + error) > pulse.hop * (1 - error) + 1e-10):
        raise ValueError("phase interval is not invariant")
    return {"status": "certified", "invariant_ps": [lo, hi],
            "lock_ps": [left, right], "arrival_slope": [min(slopes), max(slopes)]}


def series(pulse, launch, error, model):
    """Use aligned errors for arrival extrema and opposing errors for phase."""
    hop = pulse.hop
    flat = {"surf": None, "flat_s": pulse.slow, "flat_f": hop}[model]
    aligned = list(launch)
    phase = list(launch)
    for stage in range(STAGES + 1):
        pulse_lo = stage * hop * (1 - error)
        pulse_hi = stage * hop * (1 + error)
        arrival_lo, arrival_hi = pulse_lo + aligned[0], pulse_hi + aligned[1]
        yield dict(stage=stage, model=model,
                   arrival_lo_ps=arrival_lo, arrival_hi_ps=arrival_hi,
                   arrival_span_ps=arrival_hi - arrival_lo,
                   phase_lo_ps=phase[0], phase_hi_ps=phase[1],
                   phase_span_ps=phase[1] - phase[0],
                   pulse_lo_ps=pulse_lo, pulse_hi_ps=pulse_hi)
        for i, scale in enumerate((1 - error, 1 + error)):
            aligned_delay = pulse.delay_at(aligned[i]) if flat is None else flat
            phase_delay = pulse.delay_at(phase[i]) if flat is None else flat
            aligned[i] += scale * (aligned_delay - hop)
            phase[i] += scale * phase_delay - (2 - scale) * hop


def capture(row, period, offset, receiver, setup, hold):
    """Require setup for this wave and hold against an independent next wave."""
    settle = receiver["max_settle_ps"] + setup
    change = receiver["min_contamination_ps"] - hold
    earliest_next = period + row["arrival_lo_ps"] + change
    root = [offset + row["arrival_hi_ps"] + settle, offset + earliest_next]
    forwarded = [row["phase_hi_ps"] + settle, earliest_next - row["pulse_hi_ps"]]
    return {"root_window_ps": root,
            "root_edges": list(range(ceil(root[0] / period), floor(root[1] / period) + 1)),
            "forwarded_offset_ps": forwarded}


def generate():
    sources = {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
               for p in (SOURCE, RECEIVER)}
    sweep = json.loads(SOURCE.read_bytes())
    receiver = json.loads(RECEIVER.read_bytes())["envelope"]["tt"]
    checks = {"source_sha256": sources, "corners": {}}
    rows = []
    for corner in ("tt", "ff", "ss"):
        pulse = Pulse.from_sweep(sweep, corner)
        stable, _ = pulse.crossings(pulse.hop)
        launch = (stable - pulse.hop / 2, stable + pulse.hop / 2)
        cases = {}
        checks["corners"][corner] = dict(hop_ps=pulse.hop, period_ps=pulse.period,
                                         stable_ps=stable, launch_ps=launch,
                                         ground_delay_ps=pulse.slow, error_pct=cases)
        for pct in ERRORS_PCT:
            error = pct / 100
            cases[pct] = certify(pulse, launch, error)
            if cases[pct]["status"] == "no_lock":
                continue
            for model in ("surf", "flat_s", "flat_f"):
                for row in series(pulse, launch, error, model):
                    rows.append(dict(corner=corner, error_pct=pct, **row))
    tt = checks["corners"]["tt"]
    offset = 1.5 * tt["hop_ps"]
    examples = {r["stage"]: capture(r, tt["period_ps"], offset, receiver, 5, 5)
                for r in rows if r["corner"] == "tt" and r["error_pct"] == 2
                and r["model"] == "surf" and r["stage"] in (20, 36)}
    checks["receiver_example"] = dict(corner="tt", error_pct=2, first_pulse_ps=offset,
                                      setup_ps=5, hold_ps=5, receiver=receiver, stages=examples)
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return {"series.csv": output.getvalue(),
            "checks.json": json.dumps(checks, indent=2, allow_nan=False) + "\n"}


if __name__ == "__main__":
    for filename, content in generate().items():
        (HERE / filename).write_text(content)
