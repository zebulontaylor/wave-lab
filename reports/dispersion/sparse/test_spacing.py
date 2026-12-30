"""Check the lock criterion, phase indexing and sparse trajectories independently."""

from dataclasses import replace
from itertools import islice, product
import json
from math import ceil, floor
from pathlib import Path
import unittest

from spacing import Block, Pulse, SOURCE, experiment, hop_grid, rounded, trial


RAW = SOURCE.read_bytes()
GATES = {c: Pulse.from_sweep(json.loads(RAW), c) for c in ("tt", "ff", "ss")}


class SparseTests(unittest.TestCase):
    def test_grid_search(self):
        # Search integer fs hops. The two adversaries choose opposite signs on
        # every data and timing segment, evaluated in the gap and at the dip.
        for corner, gate in GATES.items():
            for m in range(1, 6):
                block = Block(gate, m)
                low, high = block.window(.02)
                gap = sum([.98 * gate.slow] * m)
                dip = sum([1.02 * gate.slow] * (m - 1)) + 1.02 * min(gate.delay)
                passing = []
                for fs in range(floor(1000 * block.fast), ceil(1000 * block.slow) + 1):
                    if gap > 1.02 * fs / 1000 and dip < .98 * fs / 1000:
                        passing.append(fs)
                self.assertEqual(passing, list(range(floor(1000 * low) + 1, ceil(1000 * high))))
                self.assertEqual(bool(passing), m <= 4)
                if corner == "tt" and m == 4:
                    self.assertEqual(passing, list(range(248796, 248882)))

    def test_extra_crossings_still_trapped(self):
        gate = GATES["tt"]
        b = Block(gate, 4)
        grid = hop_grid(b, .02)
        self.assertEqual(grid["speed_codes"], 86)
        self.assertEqual(grid["two_crossing_codes"], 66)
        extra = [248797, *range(248809, 248822), *range(248856, 248862)]
        self.assertEqual(grid["extra_crossing_fs"], extra)
        self.assertEqual(grid["coarse_invariant_ps"], [-250, 110])
        for fs in range(248796, 248882):
            # Check both maps at every knot, including the two endpoints.
            # Linear interpolation then bounds the entire interval.
            for factor in (.98, 1.02):
                values = [x + factor * (b.off + d) - (2 - factor) * fs / 1000
                          for x, d in zip(gate.phase, gate.delay) if -250 <= x <= 110]
                self.assertGreater(min(values), -250)
                self.assertLess(max(values), 110)

    def test_sign_enumeration(self):
        # Enumerate launch edges and all delay error signs. Advance the two
        # physical times separately, including the prefix before the first tap.
        gate = GATES["tt"]
        for m, depth in [(2, 4), (3, 6), (4, 8), (5, 6)]:
            block = Block(gate, m)
            center, _ = gate.crossings(block.hop - block.off)
            pitch = block.hop / m
            t0 = block.off - center - (m - 1) * pitch
            limits = islice(block.phases(.02), depth + 1)
            low, high = [float("inf")] * (depth + 1), [float("-inf")] * (depth + 1)
            for signs in product((-1, 1), repeat=1 + 2 * depth):
                data, tap = signs[0] * gate.hop / 2, t0
                for n in range(depth + 1):
                    x = data - tap
                    low[n], high[n] = min(low[n], x), max(high[n], x)
                    if n == depth:
                        break
                    delay = gate.delay_at(x) if (n + 1) % m == 0 else gate.slow
                    data += delay * (1 + .02 * signs[2 * n + 1])
                    tap += pitch * (1 + .02 * signs[2 * n + 2])
            for n, lo, hi in limits:
                self.assertAlmostEqual(low[n], lo, places=9)
                self.assertAlmostEqual(high[n], hi, places=9)

    def test_dense_matches_original(self):
        for gate in GATES.values():
            stable, _ = gate.crossings(gate.hop)
            launch = stable - gate.hop / 2, stable + gate.hop / 2
            dense = gate.propagate(launch, .02, .02)
            block = Block(gate, 1)
            sparse = trial(block, .02, True)
            self.assertEqual(sparse["steady"]["invariant_ps"], gate.lock(.02)["invariant_ps"])
            for n, expected in dense["phase_span_ps"].items():
                self.assertAlmostEqual(sparse["trace"][int(n)][3], expected)

    def test_invariant_and_peak(self):
        for gate in GATES.values():
            for m in range(1, 5):
                block = Block(gate, m)
                lock = block.lock(.02, block.hop)
                l, u = lock["invariant_ps"]
                self.assertAlmostEqual(.98 * (gate.delay_at(l) + block.off), 1.02 * block.hop)
                self.assertAlmostEqual(1.02 * (gate.delay_at(u) + block.off), .98 * block.hop)
                # Follow each endpoint from the first input for many complete
                # cycles. This uses whole hops instead of interpolated taps.
                a, b = trial(block, .02, False)["first_input_ps"]
                for _ in range(16000):
                    a += .98 * (gate.delay_at(a) + block.off) - 1.02 * block.hop
                    b += 1.02 * (gate.delay_at(b) + block.off) - .98 * block.hop
                self.assertAlmostEqual(a, l, places=6)
                self.assertAlmostEqual(b, u, places=6)
                post = (b + 1.02 * gate.delay_at(b)) - (a + .98 * gate.delay_at(a))
                post += .04 * block.hop / m
                self.assertAlmostEqual(post, lock["post_ps"], places=6)
                self.assertLessEqual(lock["post_ps"], lock["peak_ps"])

    def test_no_five_stage_lock(self):
        for gate in GATES.values():
            b = Block(gate, 5)
            # Even the largest tiny overshoot above the measured off value
            # cannot give the fast-data trajectory a fixed point.
            self.assertLess(.98 * (b.off + max(gate.delay)), 1.02 * b.hop)
            self.assertGreater(1.02 * (b.off + min(gate.delay)), .98 * b.hop)
            failed = trial(b, .02, False)
            self.assertIsNone(failed["steady"])
            self.assertLess(failed["nominal_exit_stage"], failed["first_guard_stage"])
            self.assertLess(failed["first_guard_stage"], failed["slip_stage"])
            self.assertLess(failed["slip_stage"], failed["second_exit_stage"])

    def test_nonmonotone_rejected(self):
        bad = replace(GATES["tt"], phase=(0, 10, 20), delay=(65, 40, 65))
        with self.assertRaisesRegex(ValueError, "increasing arrival"):
            next(Block(bad, 2).phases(.02))

    def test_archive(self):
        saved = json.loads(Path(__file__).with_name("results.json").read_bytes())
        self.assertEqual(saved, rounded(experiment(RAW)))


if __name__ == "__main__":
    unittest.main()
