"""Exercise the archived three-cycle table and receiver contract."""

import unittest

if __package__:
    from . import check_three as demo
else:
    import check_three as demo


class ThreeWaveTests(unittest.TestCase):
    def test_three_anchor_replay(self):
        demo.verify()

    def test_reject_two_cycle_receiver(self):
        folder = demo.HERE
        table = demo.read(folder / "table.json")
        run = demo.read(folder / "measured.json")
        timing = demo.read(folder / "timing.json")
        sensor = demo.read(demo.SENSOR)
        with self.assertRaisesRegex(ValueError, "wrong capture depth"):
            demo.measured.verify(run, folder, timing, sensor, table)
        run["cases"]["tt"]["calibration"]["drain_cycles"] = 3
        with self.assertRaisesRegex(ValueError, "invalid clock handoff"):
            demo.measured.verify(run, folder, timing, sensor, table, latency=3)
