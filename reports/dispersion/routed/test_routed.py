"""Check the saved envelopes, legal clock edges and failed controls offline."""

import unittest

import analyze


class RoutedTest(unittest.TestCase):
    def test_exports(self):
        for name, contents in analyze.exports():
            with self.subTest(name=name):
                self.assertEqual((analyze.HERE / name).read_text(), contents)

    def test_tt_register_cut_and_completion(self):
        curves = analyze.build()["envelopes.csv"]
        matched = {(row["design"], row["point"]): row for row in curves
                   if row["corner"].startswith("tt_") and row["period_ps"] == 1012}
        before = matched["parity_pipe", "cut_D"]
        after = matched["parity_pipe", "cut_Q"]
        self.assertEqual((before["span_ps"], before["max_pin_span_ps"]), (269, 250))
        self.assertEqual((after["span_ps"], after["max_pin_span_ps"]), (31, 21))
        self.assertGreater(after["early_ps"], before["late_ps"])
        self.assertEqual(matched["parity_pipe", "output_Q"]["late_ps"], 2828)
        self.assertEqual(matched["parity_wave", "output_Q"]["late_ps"], 2806)

    def test_parity_window_edges(self):
        timing = analyze.read(analyze.SKY / "parity_wave.json")
        cases = analyze.read(analyze.GATES / "parity_edges.json")["cases"]
        pulses = analyze.read(analyze.HERE / "sources.json")["layouts"]["parity_wave"]["pulses"]
        for corner in timing["corners"]:
            name = corner["name"]
            data = {**timing, "corners": [corner]}
            result = analyze.solve(data, 2)
            low, high = result["min_period_ps"], result["max_period_ps"]
            self.assertGreaterEqual(low, pulses[name]["min_period_ps"])
            for period in (low - 1, low, high, high + 1):
                with self.subTest(corner=name, period=period):
                    static = analyze.solve(data, 2, period_ps=period)
                    self.assertEqual(static["feasible"], low <= period <= high)
                    case = cases[f"{name[:2]}_{period}"]
                    # The finite stream misses the limiting hold path at high + 1.
                    self.assertEqual(case["passed"], period != low - 1)

    def test_dot4_limits(self):
        bits = [row for row in analyze.build()["dot4.csv"] if row["corner"].startswith("tt_")]
        first = max(bits, key=lambda row: row["earliest_capture_ps"])
        last = min(bits, key=lambda row: row["latest_capture_ps"])
        self.assertEqual((first["bit"], first["earliest_capture_ps"]), (9, 4748))
        self.assertEqual((last["bit"], last["latest_capture_ps"]), (0, 4550))
        failure = analyze.read(analyze.GATES / "dot4_unbalanced.json")["cases"]["tt_3963"]
        self.assertEqual(failure["first_bad_launch"]["index"], 0)
        self.assertEqual(failure["first_bad_launch"]["pin"] + "/D", bits[2]["pin"])


if __name__ == "__main__":
    unittest.main()
