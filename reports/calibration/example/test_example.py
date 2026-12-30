"""Replay the Hamming example and reject bank, clock and reload mistakes."""

from copy import deepcopy
import unittest

if __package__:
    from . import check_example as demo
else:
    import check_example as demo


class Reuse(unittest.TestCase):
    def test_two_clock_sources(self):
        table = demo.verify()
        self.assertEqual([r["period_ps"] for r in table["entries"]], [3300, 900, 500])

    def test_wrong_bank_sizes(self):
        for folder in (demo.HERE / "hd25cbm", demo.HERE.parent / "tile_cm3100"):
            run = demo.read(folder / "measured.json")
            for bank in ("launches", "middles", "captures"):
                with self.subTest(top=run["manifest"]["top"], bank=bank):
                    bad = deepcopy(run)
                    bad["manifest"][bank].append("_extra_")
                    with self.assertRaisesRegex(ValueError, "register counts"):
                        demo.measured.verify(bad, folder, None, None, None)

    def test_wrong_clock_model(self):
        folder = demo.HERE / "hd25cbm"
        with self.assertRaisesRegex(ValueError, "testbench changed"):
            demo.measured.verify(demo.read(folder / "ungated.json"), folder, None, None,
                                 demo.read(folder / "table.json"))

    def test_reload_before_last_clock(self):
        folder = demo.HERE / "hd25cbm"
        observations = demo.read(folder / "traffic.json")["ff"]
        cal = demo.read(folder / "ungated.json")["cases"]["ff"]["calibration"]
        data = demo.read(folder / "launch_inputs.json")["ff"]
        raw, _ = demo.traffic.schedule(cal, observations["insertion_fs"])
        with self.assertRaisesRegex(ValueError, "reload interval"):
            demo.idle_slack(cal, raw, cal["unlock_fs"], data)
