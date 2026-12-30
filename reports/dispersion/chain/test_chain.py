"""Check the saved pulse identities, timing arithmetic and source hashes offline."""

import csv
from dataclasses import asdict
import json
import math
import unittest

import chain


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((chain.HERE / "manifest.json").read_text())
        cls.cases = {case.name: case for case in chain.cases()}
        with (chain.HERE / "events.csv").open() as file:
            reader = csv.DictReader(file)
            cls.fields = tuple(reader.fieldnames)
            cls.rows = {}
            for row in reader:
                key = row["run"], int(row["depth"]), int(row["launch"])
                if key in cls.rows:
                    raise ValueError(f"duplicate {key}")
                cls.rows[key] = {
                    field: float(value) if value and field not in ("run", "corner", "role") else value
                    for field, value in row.items()
                }

    def test_provenance(self):
        manifest = self.manifest
        self.assertEqual(manifest["revision"], chain.sweep.REV)
        self.assertEqual(manifest["events_sha256"], chain.digest(chain.HERE / "events.csv"))
        for name, expected in manifest["source_sha256"].items():
            self.assertEqual(expected, chain.digest(chain.LAB.parent / name), name)
        self.assertEqual(set(manifest["runs"]), set(self.cases))
        for name, case in self.cases.items():
            run = manifest["runs"][name]
            self.assertEqual(run["case"], json.loads(json.dumps(asdict(case))))
            self.assertGreater(run["samples"], 0)
            self.assertEqual(set(run["sha256"]), {"sp", "dat", "log"})

    def test_coverage_and_identity(self):
        self.assertEqual(self.fields, chain.FIELDS)
        keys = {(name, depth, i) for name, case in self.cases.items()
                for depth in range(chain.DEPTH + 1) for i in range(len(case.launches()))}
        self.assertEqual(set(self.rows), keys)
        for name, case in self.cases.items():
            launches = case.launches()
            for depth in range(chain.DEPTH + 1):
                center = self.rows[name, depth, 2 + case.offsets.index(0)]
                last_fall = 0
                for i, offset in enumerate(launches):
                    row = self.rows[name, depth, i]
                    self.assertTrue(all(math.isfinite(x) for x in row.values() if isinstance(x, float)))
                    self.assertEqual(row["corner"], case.corner)
                    self.assertEqual(row["stride"], case.stride)
                    self.assertEqual(row["step_ps"], case.step)
                    self.assertAlmostEqual(row["hop_ps"], case.hop, places=7)
                    self.assertAlmostEqual(row["offset_ps"], offset, places=7)
                    role = "warmup" if i < 2 else "tail" if i == len(launches) - 1 else "trial"
                    self.assertEqual(row["role"], role)
                    self.assertAlmostEqual(row["reference_ps"], case.grid(i, depth), places=7)
                    if case.active(depth):
                        self.assertAlmostEqual(row["fast_ps"], case.grid(i, depth - 1), places=7)
                    else:
                        self.assertEqual(row["fast_ps"], "")
                    rise, fall = row["rise_ps"], row["fall_ps"]
                    self.assertLess(last_fall, rise)
                    self.assertLess(rise, fall)
                    self.assertGreaterEqual(row["peak_v"], 0.9 * chain.VDD)
                    self.assertLessEqual(row["low_v"], 0.1 * chain.VDD)
                    self.assertAlmostEqual(row["width_ps"], fall - rise, places=7)
                    self.assertAlmostEqual(row["phase_ps"], rise - case.grid(i, depth), places=7)
                    self.assertAlmostEqual(row["latency_ps"], rise - case.grid(i, 0) - case.center, places=7)
                    self.assertAlmostEqual(row["residual_ps"], row["latency_ps"] - center["latency_ps"], places=7)
                    source = self.rows[name, 0, i]["rise_ps"]
                    self.assertAlmostEqual(row["propagation_ps"], rise - source, places=7)
                    if depth:
                        delay = rise - self.rows[name, depth - 1, i]["rise_ps"]
                        self.assertTrue(0 < delay < chain.sweep.DATA)
                        self.assertGreaterEqual(row["reset_margin_ps"], 0)
                    else:
                        self.assertAlmostEqual(rise, case.grid(i, 0) + case.center + offset, places=3)
                        self.assertEqual(row["reset_margin_ps"], "")
                    last_fall = fall

    def test_reset_failures(self):
        for name in self.cases:
            failed = [(depth, launch) for (run, depth, launch), row in self.rows.items()
                      if run == name and row["reset_margin_ps"] == 0]
            self.assertEqual(len(failed), self.manifest["runs"][name]["reset_failures"])
            if name == "ss_every":
                self.assertEqual(len(failed), 48)
                self.assertEqual(min(failed), (17, 5))
            else:
                self.assertEqual(failed, [])

    def test_convergence(self):
        for name in ("tt_ground", "tt_every", "tt_every2", "tt_every4", "tt_stale"):
            for depth in range(chain.DEPTH + 1):
                for i in range(2, 11):
                    row = self.rows[name, depth, i]
                    fine = self.rows[name + "_1ps", depth, i]
                    self.assertAlmostEqual(row["rise_ps"], fine["rise_ps"], delta=1)
                    self.assertAlmostEqual(row["width_ps"], fine["width_ps"], delta=1)


class Detector(unittest.TestCase):
    def test_interpolation(self):
        pulses = chain.edges([0, 3, 8, 11, 15], [0, 1.8, 0, 1.8, 0])
        self.assertEqual(pulses, [(1.5, 5.5, 1, 2), (9.5, 13, 3, 4)])

    def test_incomplete_pulse(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            chain.edges([0, 2], [0, 1.8])

    def test_identity_and_swing(self):
        case = chain.Case("probe", 0, 57, offsets=(0,))
        time = [0]
        volts = [0]
        for i in range(len(case.launches())):
            t = case.grid(i, 0) + case.center
            time.extend([t - 15, t + 15, t + 135, t + 165])
            volts.extend([0, 1.8, 1.8, 0])
        with self.assertRaisesRegex(ValueError, "3 of 4 pulses"):
            chain.measure(case, time, [[*volts[:-4], 0, 0, 0, 0]], [], [])
        with self.assertRaisesRegex(ValueError, "5 of 4 pulses"):
            chain.measure(case, [*time, time[-1]+5, time[-1]+10], [[*volts, 1.8, 0]], [], [])
        volts[2:4] = [1.2, 1.2]
        with self.assertRaisesRegex(ValueError, "invalid swing"):
            chain.measure(case, time, [volts], [], [])


if __name__ == "__main__":
    unittest.main()
