"""Check the sweep calculations against archived TT pins without OpenSTA."""

import gzip
import json
import unittest

import sweep


class SweepTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(sweep.ARCHIVE / "pins.json.gz") as stream:
            cls.pins = json.load(stream)["csa"]
        report = sweep.LAB / "reports/arithmetic/csa.json"
        corner = json.loads(report.read_text())["corners"][0]
        cls.unchanged = {p["name"]: (p["early_ps"], p["late_ps"]) for p in corner["internal"]
                         if p["name"] not in sweep.GATES}
        cls.checks = {}
        for row in corner["endpoints"]:
            pin, edge = row["name"].split(":")
            for sense, margin in (("min", "hold_ps"), ("max", "setup_ps")):
                cls.checks[pin, sense, edge] = dict(capture_latency_ps=cls.pins[pin][5],
                                                     margin_ps=row[margin])

    def setUp(self):
        # The snapshot preserves full paths only for the earliest and latest D.
        self.raw = {}
        for pin in sweep.PINS:
            if pin in sweep.SINKS:
                times, = [t for gate in sweep.GATES for name, _, t in self.pins[gate][3]
                          if name == pin]
            else:
                times = self.pins[pin][4]
            for (sense, edge), time in zip(sweep.EDGES, times, strict=True):
                self.raw[pin, sense, edge] = dict(arrival_ps=time, edge=edge, path=pin,
                                                  slew_ps=100, via="other")
        for pin in sweep.RECEIVERS.values():
            for sense, route in zip(("min", "max"), self.pins[pin][6:8], strict=True):
                row = sweep.extreme(self.raw, pin, sense)
                row["path"] = " ".join(name for name, _ in route)
                if "_493_/Y" in row["path"]:
                    row["via"] = 493

    def test_grid(self):
        points = sweep.grid()
        self.assertEqual(len(points), len(set(points)))
        self.assertEqual(points[0], sweep.ZERO)
        self.assertTrue(sweep.PROBES <= set(points))
        for mode in ("fixed", "early"):
            self.assertTrue(all((mode, t, 0) in points for t in range(0, 501, 2)))
        self.assertTrue(all(("fixed", a, b) in points for a in range(0, 501, 10)
                            for b in range(0, 501, 10)))

    def test_zero(self):
        reference = sweep.check_raw(self.raw, self.pins)
        sweep.check_sample(sweep.ZERO, self.raw, self.raw)
        wires = list(sweep.wire_rows(reference, self.raw, self.raw))
        self.assertEqual(len(wires), 16)
        self.assertAlmostEqual(min(w["saved_wire_ps"] for w in wires), 0.189)
        row = sweep.summarize(sweep.ZERO, self.raw, self.checks, self.unchanged, 20)
        self.assertEqual((row["b8_span_ps"], row["b9_span_ps"]), (3036, 3128))
        self.assertEqual((row["b8_min_period_ps"], row["b9_min_period_ps"]), (3117, 3192))
        self.assertEqual((row["internal_floor_ps"], row["limiting_pin"]), (3168, "_501_/Y"))
        self.assertEqual((row["b8_early_via"], row["b9_late_via"]), (493, "other"))

    def test_fork_and_wire_checks(self):
        for mode in ("fixed", "early"):
            point = mode, 240, 110
            data = {k: row.copy() for k, row in self.raw.items()}
            for pin, (number, *sinks) in sweep.FORKS.items():
                for name in (pin, *sinks):
                    for sense, edge in sweep.EDGES:
                        if mode == "fixed" or sense == "min":
                            data[name, sense, edge]["arrival_ps"] += 240 if number == 493 else 110
            sweep.check_sample(point, data, self.raw)
            data["_496_/A", "min", "rise"]["arrival_ps"] += 0.1
            with self.assertRaisesRegex(ValueError, "Fork arrival"):
                sweep.check_sample(point, data, self.raw)

    def test_receiver_switch(self):
        pin = "_510_/D"
        data = self.raw.copy()
        data[pin, "min", "fall"] = dict(arrival_ps=1900, edge="fall", path="alternate", via=492)
        data[pin, "max", "rise"] = dict(arrival_ps=4600, edge="rise", path="overload", via=493)
        result = sweep.receiver(data, pin, self.checks, 20)
        self.assertEqual((result["early_ps"], result["late_ps"]), (1505, 4600))
        self.assertEqual((result["early_edge"], result["late_via"]), ("rise", 493))
        # Setup on the later rise and hold on the earlier rise set the period.
        self.assertEqual(result["min_period_ps"], 3095 + 58 - 20 + 40)


if __name__ == "__main__":
    unittest.main()
