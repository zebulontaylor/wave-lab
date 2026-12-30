"""Check the archived carry-save comparisons without a timing installation."""

import json
import unittest

import analyze


class CompressorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = analyze.load()
        cls.tables = analyze.build(cls.archive)
        cls.bits = {(r["design"], r["corner"], r["bit"]): r for r in cls.tables["bits.csv"]}
        cls.windows = {(r["design"], r["corner"]): r for r in cls.tables["windows.csv"]}

    def test_exports(self):
        for name, content in analyze.exports(self.tables):
            self.assertEqual((analyze.HERE / name).read_text(), content, name)

    def test_clock_frames(self):
        original = self.bits["csa1", "tt", 9]
        self.assertEqual((original["raw_early_ps"], original["raw_late_ps"]), (1360, 4488))
        self.assertEqual((original["early_ps"], original["late_ps"]), (947, 4074))
        self.assertEqual((original["early_launch"], original["late_launch"]), ("a[3]", "b[3]"))
        grouped = self.bits["group_mux", "tt", 9]
        self.assertEqual((grouped["driver_pin"], grouped["span_ps"]), ("_646_/Y", 2960))
        self.assertEqual((grouped["earliest_input_driver"], grouped["latest_input_driver"]),
                         ("_642_/Y", "_638_/Y"))

    def test_transition_specific_checks(self):
        # The earliest D transition need not be the one with the tightest hold.
        bit = self.bits["group_mux", "tt", 0]
        window = self.windows["group_mux", "tt"]
        self.assertEqual(bit["early_edge"], "fall")
        self.assertEqual(window["hold_pin"], "_649_/D:rise")
        self.assertEqual((window["internal_floor_ps"], window["hold_ceiling_ps"]), (3001, 781))
        self.assertFalse(window["feasible"])

    def test_repairs(self):
        mux = self.windows["mux_tt", "tt"]
        self.assertEqual((mux["delay_cells"], mux["min_period_ps"], mux["max_period_ps"]),
                         (51, 2859, 3070))
        self.assertEqual((mux["setup_bit"], mux["hold_bit"]), (6, 7))
        grouped = self.windows["group_mux_tt", "tt"]
        self.assertEqual((grouped["setup_bit"], grouped["hold_bit"]), (7, 9))
        self.assertEqual(grouped["window_width_ps"], 39)
        self.assertEqual(self.bits["group_mux_tt", "tt", 9]["output_pads"], 2)

    def test_shared_delays(self):
        for name in ("fork1", "fork2"):
            files = self.archive[name]
            trial = json.loads(files["trial.json"])
            _, _, drivers, inputs, _ = analyze.inventory(files["routed.v"], trial)
            first = drivers[inputs["_496_/Y"]["B"]]
            self.assertEqual(first, drivers[inputs["_494_/Y"]["A"]])
            self.assertEqual(drivers[inputs[first]["A"]], "_493_/Y")
            second = drivers[inputs["_496_/Y"]["A"]]
            self.assertEqual(second, drivers[inputs["_495_/Y"]["A"]])
            if name == "fork1":
                self.assertEqual(second, "_492_/X")
            else:
                self.assertEqual(drivers[inputs[second]["A"]], "_492_/X")
        for corner in ("tt", "ff", "ss"):
            first = self.windows["fork1", corner]
            second = self.windows["fork2", corner]
            self.assertEqual((first["internal_pin"], second["internal_pin"]), ("_501_/Y", "_498_/Y"))
            self.assertLess(second["internal_floor_ps"], first["internal_floor_ps"])

    def test_mixed_delays(self):
        for corner, hold in (("tt", 0), ("ff", 8), ("ss", 9)):
            window = self.windows["group_mux_mix", corner]
            self.assertTrue(window["feasible"])
            self.assertEqual((window["setup_bit"], window["hold_bit"]), (4, hold))
        slow = self.windows["group_mux_mix", "ss"]
        self.assertEqual((slow["min_period_ps"], slow["max_period_ps"]), (13313, 13923))

    def test_intersection(self):
        for design in analyze.SCREENS:
            corners = [self.windows[design, c] for c in ("tt", "ff", "ss")]
            common = self.windows[design, "all"]
            self.assertEqual(common["min_period_ps"], max(r["min_period_ps"] for r in corners))
            self.assertEqual(common["max_period_ps"], min(r["max_period_ps"] for r in corners))
            self.assertFalse(common["feasible"])
        self.assertTrue(self.windows["csa5", "ss"]["feasible"])
        self.assertFalse(self.windows["mux_tt", "ss"]["feasible"])


if __name__ == "__main__":
    unittest.main()
