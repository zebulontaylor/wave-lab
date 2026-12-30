"""Check the local pin schedules and scoring without running ngspice."""

import csv
import json
import unittest

import numpy as np

from sweep import HERE, VDD, cases, crossings, deck, level, stimulus


class SweepTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = json.loads((HERE / "inputs.json").read_text())
        cls.inputs["events_ps"] = {int(k): v for k, v in cls.inputs["events_ps"].items()}
        cls.cases = list(cases(cls.inputs["events_ps"]))

    def test_saved_pin_history(self):
        with (HERE.parent / "low_bits/witness.csv").open() as f:
            rows = list(csv.DictReader(f))
        for period, pins in self.inputs["events_ps"].items():
            def events(name, value):
                return [float(r["from_close_ps"]) for r in rows if int(r["period_ps"]) == period
                        and r["signal"] == name and int(r["value"]) == value]

            self.assertEqual(events("store_4/D", 0), pins["d_falls"])
            self.assertEqual(events("store_4/D", 1), [pins["d_rise"]])
            self.assertEqual(events("store_4/GATE", 1), [pins["open"]])
            self.assertEqual(events("store_4/GATE", 0), [0])
            self.assertEqual(events("_506_/CLK", 1), [pins["sample"]])

    def test_ramp_centers_and_slews(self):
        for case in self.cases:
            close, stop, edges = stimulus(case, self.inputs)
            lines = deck(case, self.inputs).splitlines()
            for pin, seq in edges.items():
                row, = [r for r in lines if r.startswith(f"V{pin} ")]
                fields = row.split("PWL(")[1].rstrip(")").split()
                times = np.array([float(x.rstrip("p")) for x in fields[::2]]) - close
                values = np.array([float(x) for x in fields[1::2]])
                self.assertTrue(np.all(np.diff(times) > 0))
                self.assertLess(times[-1], stop-close)
                np.testing.assert_allclose(crossings(times, values, VDD/2), [t for t, _, _ in seq],
                                           atol=1e-6, rtol=0)
                for i, (_, slew, rise) in enumerate(seq):
                    lo, hi = 2*i+1, 2*i+2
                    self.assertAlmostEqual((times[hi]-times[lo])*.6, slew, places=5)
                    self.assertEqual(values[hi] > values[lo], rise)

    def test_reversal_and_rail_classification(self):
        t = np.array([0, 1, 2, 3])
        np.testing.assert_allclose(crossings(t, np.array([0, 1, 0, 1]), .5), [.5, 1.5, 2.5])
        self.assertEqual([level(v) for v in (0, .7, 1.4)], ["0", "mid", "1"])

    def test_saved_results(self):
        with (HERE / "results.csv").open() as f:
            rows = list(csv.DictReader(f))
        for case, row in zip(self.cases, rows, strict=True):
            self.assertEqual((row["case"], int(row["period_ps"]), float(row["d_minus_close_ps"]),
                              int(row["max_step_ps"]), float(row["extra_ff"])),
                             (case.name, case.period, case.offset, case.step, case.extra_ff))
            self.assertEqual(row["captured"], level(float(row["receiver_q_v"])))
            slew = self.inputs["slew_ps"]
            self.assertAlmostEqual(float(row["d_rise_ps"]), slew["d_rise"]*case.data_scale, places=3)
            self.assertAlmostEqual(float(row["gate_fall_ps"]), slew["gate_fall"]*case.gate_scale, places=3)
            self.assertEqual(bool(row["first_q50_ps"]), int(row["q_crossings"]) > 0)
            if row["first_q50_ps"]:
                self.assertLessEqual(float(row["first_q50_ps"]),
                                     self.inputs["events_ps"][case.period]["sample"])
        controls = {float(r["d_minus_close_ps"]): r["captured"] for r in rows if r["case"] == "nominal"}
        self.assertEqual((controls[-1200], controls[800]), ("1", "0"))
        for row in rows:
            if row["case"] == "fine":
                self.assertEqual(row["captured"], controls[float(row["d_minus_close_ps"])])

    def test_waveforms(self):
        with (HERE / "waveforms.csv").open() as f:
            waves = np.loadtxt(f, delimiter=",", skiprows=1)
        with (HERE / "results.csv").open() as f:
            nominal = {float(row["d_minus_close_ps"]): row for row in csv.DictReader(f)
                       if row["case"] == "nominal"}
        high = max(t for t, row in nominal.items() if row["captured"] == "1")
        low = min(t for t, row in nominal.items() if row["captured"] == "0")
        observed = self.inputs["events_ps"][14700]["d_rise"]
        self.assertEqual(set(waves[:, 0]), {high, low, observed})
        for offset in (high, low, observed):
            _, t, d, gate, clk, q, rx, out = waves[waves[:, 0] == offset].T
            np.testing.assert_array_equal(t, np.arange(-7500, 12001, 20))
            self.assertAlmostEqual(crossings(t, d, VDD/2)[-1], offset, places=3)
            self.assertAlmostEqual(crossings(t, gate, VDD/2)[1], 0, places=3)
            sample = self.inputs["events_ps"][14700]["sample"]
            self.assertAlmostEqual(crossings(t, clk, VDD/2)[-1], sample, places=3)
            self.assertEqual(level(np.interp(sample, t, q)), level(float(nominal[offset]["q_at_sample_v"])))
            self.assertEqual(level(np.interp(sample, t, rx)), level(float(nominal[offset]["receiver_d_v"])))
            self.assertEqual(level(out[-1]), nominal[offset]["captured"])
