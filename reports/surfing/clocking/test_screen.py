"""Check the saved source candidates, including failure and alias cases."""

import unittest

if __package__:
    from . import screen
else:
    import screen


class ClockingTest(unittest.TestCase):
    def test_classifier(self):
        accepted = []
        for rise in range(4):
            for fall in range(4):
                try:
                    accepted.append((rise, fall, screen.preset(rise, fall)))
                except ValueError:
                    pass
        self.assertEqual(accepted, [(0, 3, 3), (1, 2, 2), (3, 0, 1)])

    def test_nontracking(self):
        sensor = screen.read(screen.PHYSICAL / "sensor/results.json")["corners"]["tt"]
        self.assertEqual(screen.sensor_band(sensor, (1, 2)), (845594, 1679871))
        lo, hi = screen.sensor_band(sensor, (1, 1))
        self.assertLessEqual(lo, 830000)
        self.assertGreaterEqual(hi, 830000)

    def test_candidates(self):
        rows = screen.read(screen.HERE / "gate.json")
        limits = screen.read(screen.PHYSICAL / "surfing/sync/limits.json")
        presets = {}
        for tag, code, band, bridge in screen.codes():
            row = rows[tag]
            presets[code] = row["period_ps"]
            self.assertLessEqual(band[0], 950000)
            self.assertGreaterEqual(band[1], 1050000)
            self.assertLess(screen.gate_screen(row, bridge), 0)
            self.assertEqual(min(screen.leaf_margins(row, limits[tag+"_tree"])) >= 0, tag != "ss")
        self.assertEqual(presets, {1: 800, 2: 1200, 3: 4800})
        self.assertEqual(rows["ss_trim"]["period_ps"], presets[3])
        self.assertEqual(rows["ss_trim"]["high_bias_ps"], 120)
        self.assertEqual(screen.leaf_margins(rows["ss"], limits["ss_tree"]), (-68.49, 937.09))
        self.assertEqual(screen.leaf_margins(rows["ss_trim"], limits["ss_tree"]), (55.23, 815.43))

    def test_source_lookup_requires_no_corner_input(self):
        rows = screen.read(screen.HERE / "gate.json")
        limits = screen.read(screen.PHYSICAL / "surfing/sync/limits.json")
        loaded = screen.read(screen.HERE / "flops.json")["ss_trim"]
        table = screen.candidates(rows, limits, loaded)
        self.assertEqual(table[screen.preset(3, 0)], (800, 400))
        self.assertEqual(table[screen.preset(1, 2)], (1200, 600))
        self.assertEqual(table[screen.preset(0, 3)], (4800, 2520))
        with self.assertRaises(ValueError):
            screen.candidates(dict(rows, ss_trim=rows["ss"]), limits, loaded)
        with self.assertRaises(ValueError):
            screen.candidates(rows, limits, dict(loaded, period_ps=4900))

    def test_loaded_gate(self):
        row = screen.read(screen.HERE / "flops.json")["ss_trim"]
        cap = screen.read(screen.HERE / "gate.json")["ss_trim"]
        for key in ("period_ps", "high_bias_ps", "sta"):
            self.assertEqual(row[key], cap[key])
        limits = screen.read(screen.PHYSICAL / "surfing/sync/limits.json")["ss_tree"]
        self.assertEqual(row["spice"]["pulses"], 8)
        self.assertEqual(row["spice"]["checked_q_samples"], 104*8)
        self.assertEqual(screen.leaf_margins(row, limits), (69.57, 797.01))

    def test_bad_gate(self):
        tag, _, _, bridge = next(screen.codes())
        row = screen.read(screen.HERE / "gate.json")[tag]
        with self.assertRaises(ValueError):
            screen.gate_screen(dict(row, spice=dict(row["spice"], pulses=7)), bridge)
        for key in ("gate_setup_ps", "gate_low_ps"):
            with self.assertRaises(ValueError):
                screen.gate_screen(dict(row, sta={**row["sta"], key: -1}), bridge)
        limits = screen.read(screen.PHYSICAL / "surfing/sync/limits.json")[tag+"_tree"]
        with self.assertRaises(ValueError):
            screen.leaf_margins(row, dict(limits, max_clock_slew_ps=1))
