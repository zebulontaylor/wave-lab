"""Phase spread with one assisted AND at the end of each group of m gates.

Each timing segment has an unknown delay shared by all launches. Data errors
can vary between launches. Reported phase extremes can use different chains.
"""

from dataclasses import dataclass
from hashlib import sha256
import json
from math import ceil, floor, sqrt
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "wave-eda"))
from variation.surfing import Pulse, SOURCE


@dataclass(frozen=True)
class Block:
    gate: Pulse
    m: int

    @property
    def off(self):
        return (self.m - 1) * self.gate.slow

    @property
    def fast(self):
        return self.off + min(self.gate.delay)

    @property
    def slow(self):
        return self.m * self.gate.slow

    @property
    def hop(self):
        """Nominal delay between active taps that maximizes equal error tolerance."""
        return sqrt(self.fast * self.slow)

    def window(self, error):
        q = (1 + error) / (1 - error)
        return self.fast * q, self.slow / q

    def lock(self, error, hop):
        """Return the two-crossing bound, or None outside the speed window.

        Pulse.crossings raises ValueError for multiple acceleration intervals.
        A wider invariant can still exist in that case.
        """
        low, high = self.window(error)
        if not low < hop < high:
            return None
        q = (1 + error) / (1 - error)
        early, previous = self.gate.crossings(hop * q - self.off)
        late, following = self.gate.crossings(hop / q - self.off)
        growth = 2 * error * (self.m - 1) * (self.gate.slow + hop / self.m)
        return {
            "basin_open_ps": [previous - self.gate.period, following],
            "invariant_ps": [early, late],
            "peak_ps": late - early,
            "post_ps": late - early - growth,
        }

    def phases(self, error):
        """Yield phase limits after n gates, before gate n + 1."""
        gate = self.gate
        # A decreasing arrival segment could put an extremum inside the interval.
        arrival = [x + (1 + error) * d for x, d in zip(gate.phase, gate.delay)]
        if any(b <= a for a, b in zip(arrival, arrival[1:])):
            raise ValueError("endpoint propagation requires increasing arrival")

        pitch = self.hop / self.m
        stable, _ = gate.crossings(self.hop - self.off)
        origin = self.off - stable - (self.m - 1) * pitch
        lo, hi = -origin - gate.hop / 2, -origin + gate.hop / 2
        n = 0
        while True:
            yield n, lo, hi
            n += 1
            if n % self.m == 0:
                early, late = gate.delay_at(lo), gate.delay_at(hi)
            else:
                early = late = gate.slow
            lo += (1 - error) * early - (1 + error) * pitch
            hi += (1 + error) * late - (1 - error) * pitch
            if hi < lo:
                if lo - hi > 1e-9:
                    raise ArithmeticError("phase endpoints crossed")
                hi = lo


def hop_grid(block, error):
    """Separate confinement from a single connected acceleration interval."""
    gate = block.gate
    low, high = block.window(error)
    codes = range(floor(1000 * low) + 1, ceil(1000 * high))
    gap = gate.phase[1]  # first measured phase
    dip = gate.phase[gate.delay.index(min(gate.delay))]
    multiple = []
    for fs in codes:
        hop = fs / 1000
        # Even with extra roots, both endpoints of this larger interval
        # move inward. Verify that it contains the full first input range.
        early = (1 - error) * (block.off + gate.delay_at(gap)) - (1 + error) * hop
        late = (1 + error) * (block.off + gate.delay_at(dip)) - (1 - error) * hop
        center, _ = gate.crossings(hop - block.off)
        radius = gate.hop / 2 + error * (block.m - 1) * (gate.slow + hop / block.m)
        if not (early > 0 > late and gap < center - radius <= center + radius < dip):
            raise ValueError("coarse trapping interval failed")
        try:
            block.lock(error, hop)
        except ValueError as exc:
            if str(exc) != "expected one connected acceleration interval":
                raise
            multiple.append(fs)
    return {
        "speed_codes": len(codes), "two_crossing_codes": len(codes) - len(multiple),
        "extra_crossing_fs": multiple, "coarse_invariant_ps": [gap, dip],
    }


def trial(block, error, save_trace):
    """Stop after convergence or an isolated slip past the next trailing edge."""
    gate, m = block.gate, block.m
    stable, edge = gate.crossings(block.hop - block.off)
    lock = block.lock(error, block.hop)
    # A fixed train keeps successive pulses one period apart at every tap.
    # Launch-dependent tap drift needs an absolute spacing analysis.
    guard_limit = gate.period - (1 + error) * gate.recovery
    result = {"hop_open_ps": block.window(error), "steady": lock,
              "guard_limit_ps": guard_limit}
    trace = []
    for n, lo, hi in block.phases(error):
        width = hi - lo
        active = (n + 1) % m == 0
        if n == m - 1:
            result["first_input_ps"] = [lo, hi]
            if lock:
                lower, upper = lock["basin_open_ps"]
                if not lower < lo <= hi < upper:
                    raise ValueError("first assisted input outside intended basin")
        if n in (24, 96):
            result[f"width_{n}_ps"] = width
        if width >= guard_limit:
            result.setdefault("first_guard_stage", n)
        if active and lock:
            early, late = lock["invariant_ps"]
            if max(abs(lo - early), abs(hi - late)) <= 1:
                result.setdefault("within_1ps_stage", n)
        if active and not lock:
            if hi >= edge:
                result.setdefault("nominal_exit_stage", n)
            if hi >= stable + gate.period:
                result.setdefault("slip_stage", n)
            if hi >= edge + gate.period:
                result.setdefault("second_exit_stage", n)

        # Keep every stage through 96 and sample the slow tail at active inputs.
        done = "within_1ps_stage" in result or "second_exit_stage" in result
        thinning = 1 << max(0, n.bit_length() - 6) if lock else 1
        if save_trace and (n <= 96 or (n + 1) % (m * thinning) == 0 or done
                           or result.get("first_guard_stage") == n):
            trace.append([n, lo, hi, width])
        if n >= 96 and done:
            break
        if n > 100_000:
            raise RuntimeError("no convergence or slip within search horizon")
    if save_trace:
        result["trace"] = trace
    return result


def experiment(raw):
    sweep = json.loads(raw)
    tt = Pulse.from_sweep(sweep, "tt")
    corners = {}
    for name in ("tt", "ff", "ss"):
        gate = Pulse.from_sweep(sweep, name)
        strides = {}
        for m in range(1, 6):
            b = Block(gate, m)
            stable, edge = gate.crossings(b.hop - b.off)
            fixed = Block(tt, m).hop
            tracked = fixed * (gate.slow / tt.slow)
            strides[str(m)] = {
                "hop_ps": b.hop, "pitch_ps": b.hop / m,
                "first_fast_ps": b.off - stable,
                "stable_ps": stable, "unstable_ps": edge,
                "critical_pct": 100 * (b.slow - b.hop) / (b.slow + b.hop),
                "fixed_tt_lock_2pct": b.lock(.02, fixed) is not None,
                "tracked_hop_ps": tracked, "tracked_2pct": b.lock(.02, tracked),
                "e0": trial(b, 0, name == "tt"),
                "e2": trial(b, .02, name == "tt"),
            }
        loss = 1 - min(gate.delay) / gate.slow
        corners[name] = {
            "off_ps": gate.slow, "min_ps": min(gate.delay),
            "period_ps": gate.period, "launch_width_ps": gate.hop,
            "stride4_grid_2pct": hop_grid(Block(gate, 4), .02),
            "max_stride_by_pct": {
                str(p): ceil(loss * (1 + p / 100) ** 2 / (4 * p / 100)) - 1
                for p in (0.5, 1, 2, 3, 5, 10)
            },
            "strides": strides,
        }
    return {"source_sha256": sha256(raw).hexdigest(),
            "trace_columns": ["stage", "lo_ps", "hi_ps", "width_ps"],
            "corners": corners}


def rounded(obj):
    if isinstance(obj, dict):
        return {k: rounded(v) for k, v in obj.items()}
    if isinstance(obj, (tuple, list)):
        return [rounded(v) for v in obj]
    return round(obj, 9) if isinstance(obj, float) else obj


if __name__ == "__main__":
    print(json.dumps(rounded(experiment(SOURCE.read_bytes())), indent=1, allow_nan=False))
