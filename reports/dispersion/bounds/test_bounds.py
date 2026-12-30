from itertools import product
import json
import unittest

from bounds import HERE, RECEIVER, SOURCE, Pulse, capture, certify, generate, series


class BoundsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sweep = json.loads(SOURCE.read_bytes())
        cls.receiver = json.loads(RECEIVER.read_bytes())["envelope"]["tt"]

    def test_archive(self):
        for filename, content in generate().items():
            self.assertEqual((HERE / filename).read_text(), content)

    def test_exhaustive_signs(self):
        for corner, pct, model in product(("tt", "ff", "ss"), (2, 9),
                                          ("surf", "flat_s", "flat_f")):
            with self.subTest(corner=corner, pct=pct, model=model):
                p = Pulse.from_sweep(self.sweep, corner)
                stable = p.crossings(p.hop)[0]
                launch = (stable - p.hop / 2, stable + p.hop / 2)
                error = pct / 100
                self.assertEqual(certify(p, launch, error)["status"], "certified")
                states = [(x, 0) for x in launch]
                factors = (1 - error, 1 + error)
                for row in series(p, launch, error, model):
                    arrivals, pulses = zip(*states)
                    phases = [a - t for a, t in states]
                    for name, values in (("arrival", arrivals), ("pulse", pulses),
                                         ("phase", phases)):
                        self.assertAlmostEqual(row[name + "_lo_ps"], min(values))
                        self.assertAlmostEqual(row[name + "_hi_ps"], max(values))
                    if row["stage"] == 4:
                        break
                    states = [
                        (a + d * {"surf": p.delay_at(a - t), "flat_s": p.slow,
                                  "flat_f": p.hop}[model], t + f * p.hop)
                        for (a, t), d, f in product(states, factors, factors)
                    ]

    def test_certificate_rejects_wrong_slope(self):
        # A locally rising segment can preserve phase order while reversing
        # the dependence of absolute data arrival on the timing pulse.
        p = Pulse((-50, -20, 0, 20, 50), (30, 26, 27, 20, 30), 30, 80, 500)
        with self.assertRaisesRegex(ValueError, "monotonicity"):
            certify(p, (-10, 15), 0.02)
        p = Pulse.from_sweep(self.sweep, "tt")
        self.assertEqual(certify(p, (-50, 0), 0.10)["status"], "no_lock")

    def test_receiver(self):
        p = Pulse.from_sweep(self.sweep, "tt")
        stable = p.crossings(p.hop)[0]
        launch = (stable - p.hop / 2, stable + p.hop / 2)
        rows = list(series(p, launch, 0.02, "surf"))
        offset = 1.5 * p.hop
        self.assertGreater(offset + launch[0], 0)
        for stage, root_edges in ((20, []), (36, [2])):
            row = rows[stage]
            windows = capture(row, p.period, offset, self.receiver, 5, 5)
            self.assertEqual(windows["root_edges"], root_edges)
            lo, hi = windows["forwarded_offset_ps"]
            self.assertLess(lo, 220)
            self.assertGreater(hi, 220)
            # The independent next launch can arrive while the current
            # timing path is slow. Substituting the early phase misses it.
            self.assertLess(hi, p.period + row["phase_lo_ps"] + 95)
            self.assertAlmostEqual(hi, p.period + row["arrival_lo_ps"] + 95
                                   - row["pulse_hi_ps"])

    def test_reference_model(self):
        for corner in ("tt", "ff", "ss"):
            p = Pulse.from_sweep(self.sweep, corner)
            stable = p.crossings(p.hop)[0]
            launch = (stable - p.hop / 2, stable + p.hop / 2)
            rows = list(series(p, launch, 0.02, "surf"))
            reference = p.bounds(0.02, launch)
            self.assertAlmostEqual(rows[-1]["phase_span_ps"], reference["phase_span_ps"]["36"])
            self.assertLess(rows[-1]["arrival_span_ps"], reference["absolute_span_bound_ps"])
            self.assertEqual(min(rows, key=lambda r: r["arrival_span_ps"])["stage"], 5)
            self.assertAlmostEqual(rows[-1]["arrival_span_ps"], 2 * 36 * 0.02 * p.hop, places=6)


if __name__ == "__main__":
    unittest.main()
