"""Compare periodic placements of four assisted gates among six ordinary gates."""

from itertools import product
import json
from math import sqrt
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "wave-eda"))
from variation.surfing import Pulse, SOURCE


ERROR = 0.02
BAND = (-60, 0)  # ps relative to the intended pulse
ASSISTED = 4
ORDINARY = 6
EXAMPLES = {
    (1, 2, 1, 2): 28.159,
    (1, 1, 2, 2): 29.583,
    (0, 0, 3, 3): 36.146,
    (0, 0, 0, 6): 43.300,
}


def check_slopes(curve):
    """Check the strict slope bounds for uniqueness up to rotation."""
    left, right = BAND
    if not curve.phase[0] <= left < right <= curve.phase[-1]:
        raise ValueError("phase band outside the gate sweep")
    for x, y, d0, d1 in zip(curve.phase, curve.phase[1:], curve.delay, curve.delay[1:]):
        if x >= right or y <= left:
            continue
        for scale in (1 - ERROR, 1 + ERROR):
            slope = 1 + scale * (d1 - d0) / (y - x)
            if not 0 < slope < 1:
                raise ValueError(f"arrival slope {slope} on [{x}, {y}] ps")


def peak(curve, hop, gaps):
    """Return the largest pre-assist phase width in a converged spatial period."""
    lo = hi = curve.crossings(hop)[0]
    for _ in range(200):
        start = lo, hi
        widest = 0
        for count in gaps:
            if not BAND[0] <= lo <= hi <= BAND[1]:
                raise ValueError(f"{gaps} left the contraction band at [{lo}, {hi}] ps")
            widest = max(widest, hi - lo)
            plain = count * curve.slow
            timing = hop + plain
            lo += (1 - ERROR) * (curve.delay_at(lo) + plain) - (1 + ERROR) * timing
            hi += (1 + ERROR) * (curve.delay_at(hi) + plain) - (1 - ERROR) * timing
        if max(abs(lo - start[0]), abs(hi - start[1])) < 1e-11:
            return widest
    raise ValueError(f"{gaps} did not converge")


def spacing():
    """Map ordered plain-gate counts to peak widths in ps at fixed mean delay."""
    curve = Pulse.from_sweep(json.loads(SOURCE.read_bytes()), "tt")
    check_slopes(curve)
    plain = (ORDINARY / ASSISTED) * curve.slow
    hop = sqrt((min(curve.delay) + plain) * (curve.slow + plain)) - plain
    placements = product(range(ORDINARY + 1), repeat=ASSISTED)
    return {gaps: peak(curve, hop, gaps) for gaps in placements if sum(gaps) == ORDINARY}


if __name__ == "__main__":
    widths = spacing()
    best = min(widths.values())
    winners = {g for g, value in widths.items() if abs(value - best) < 1e-8}
    if len(widths) != 84 or winners != {(1, 2, 1, 2), (2, 1, 2, 1)}:
        raise ValueError(f"unexpected minima among {len(widths)} spacings: {winners}")
    print(f"{len(widths)} spacings, {len(winners)} tied minima")
    for gaps, expected in EXAMPLES.items():
        if round(widths[gaps], 3) != expected:
            raise ValueError(f"{gaps} gave {widths[gaps]} ps, expected {expected} ps")
        print(f"{gaps}  {widths[gaps]:.3f} ps")
