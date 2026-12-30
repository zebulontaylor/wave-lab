"""Check the preset calculation and archived pulse trains without ngspice."""

import csv
from dataclasses import asdict
import json
import unittest

import tracking
from tracking import chain, HERE


class Tracking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((HERE / "manifest.json").read_text())
        with (HERE / "events.csv").open() as f:
            cls.rows = list(csv.DictReader(f))

    def test_predictions(self):
        self.assertEqual(tracking.calibrate(), {"tt": 57.0, "ff": 42.5, "ss": 80.4})
        self.assertEqual(set(self.manifest["runs"]), {c.name for c in tracking.cases()})
        for case in tracking.cases():
            saved = self.manifest["runs"][case.name]
            self.assertEqual(saved["case"], json.loads(json.dumps(asdict(case))))
            self.assertEqual(saved["reset_failures"], 0)
        self.assertEqual(self.manifest["events_sha256"], chain.digest(HERE / "events.csv"))
        for name, digest in self.manifest["source_sha256"].items():
            self.assertEqual(chain.digest(chain.LAB.parent / name), digest)

    def test_event_ids(self):
        self.assertEqual(len(self.rows), 8 * 12 * 25)
        cases = {c.name: c for c in tracking.cases()}
        seen = {}
        for r in self.rows:
            c = cases[r["run"]]
            n, i = int(r["depth"]), int(r["launch"])
            self.assertIn(i, range(len(c.launches())))
            self.assertIn(n, range(25))
            self.assertNotIn((c.name, n, i), seen)
            rise, fall = float(r["rise_ps"]), float(r["fall_ps"])
            self.assertEqual(r["role"] == "trial", 2 <= i < 11)
            self.assertAlmostEqual(rise - c.grid(i, 0) - c.center, float(r["latency_ps"]))
            self.assertAlmostEqual(rise - c.grid(i, n), float(r["phase_ps"]))
            self.assertGreaterEqual(float(r["peak_v"]), .9 * chain.VDD)
            self.assertLessEqual(float(r["low_v"]), .1 * chain.VDD)
            self.assertAlmostEqual(fall - rise, float(r["width_ps"]))
            self.assertGreater(fall, rise)
            if n:
                self.assertAlmostEqual(c.grid(i, n-1), float(r["fast_ps"]))
                self.assertGreater(float(r["reset_margin_ps"]), 0)
                self.assertTrue(0 < rise - seen[c.name, n-1, i] < chain.sweep.DATA)
            else:
                self.assertAlmostEqual(rise, c.grid(i, 0) + c.center + c.launches()[i])
            seen[c.name, n, i] = rise

    def test_timestep(self):
        for corner in ("ff", "ss"):
            def span(suffix):
                values = [float(r["latency_ps"]) for r in self.rows
                          if r["run"] == corner + "_tracked" + suffix and
                          r["depth"] == "24" and r["role"] == "trial"]
                return max(values) - min(values)
            self.assertLess(span(""), .15)
            self.assertAlmostEqual(span(""), span("_1ps"), delta=.01)
            self.assertLess(span("_late"), span(""))
            self.assertGreater(span("_early"), span(""))


if __name__ == "__main__":
    unittest.main()
