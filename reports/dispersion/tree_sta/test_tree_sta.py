"""Verify the archived dot product timing and branch comparisons offline."""

import unittest

import analyze


class TreeTest(unittest.TestCase):
    def test_exports(self):
        for name, content in analyze.exports():
            with self.subTest(name=name):
                self.assertEqual((analyze.HERE / name).read_text(), content)

    def test_register_boundaries(self):
        rows = analyze.build()
        layouts = {r["design"]: r for r in rows["layouts.csv"]}
        self.assertEqual(len(layouts), 20)
        cut = layouts["cut"]
        self.assertEqual((cut["mid_d_span_ps"], cut["mid_q_span_ps"], cut["span_ps"]),
                         (2789, 90, 2592))
        direct = [r for r in rows["bits.csv"] if r["design"] == "cut" and r["max_depth"] == 0]
        self.assertEqual([r["bit"] for r in direct], [0, 1, 2, 3])
        self.assertTrue(all(r["paths"] == 1 and r["span_ps"] == 9 for r in direct))

    def test_rejoining_paths(self):
        rows = analyze.build()
        merge = {r["design"]: r for r in rows["joins.csv"] if r["pin"] == "_498_/Y"
                 and r["design"] in ("csa", "csa2")}
        for node in merge.values():
            self.assertEqual((node["paths"], node["shared_launch_bits"]), (9910, 28))
        self.assertEqual((merge["csa"]["early_input"], merge["csa"]["late_input"]),
                         ("_498_/B", "_498_/A"))
        self.assertEqual(merge["csa2"]["early_input"], merge["csa2"]["late_input"])
        paths = {r["design"]: r for r in rows["paths.csv"] if r["bit"] == 8 and r["sense"] == "min"}
        self.assertEqual(paths["csa"]["launch"], paths["csa2"]["launch"])
        self.assertEqual((paths["csa"]["logic_cells"], paths["csa2"]["logic_cells"]), (5, 7))
        self.assertEqual(paths["csa2"]["delay_cells"], 3)

    def test_static_and_gate_results(self):
        rows = analyze.build()
        windows = {r["design"]: r for r in rows["windows.csv"] if r["corner"] == "all"}
        self.assertEqual({d for d, r in windows.items() if r["feasible"]}, {"cut", "pipe"})
        bounds = {r["bit"]: r for r in rows["bits.csv"] if r["design"] == "original"}
        self.assertEqual(bounds[9]["earliest_capture_ps"] - bounds[0]["latest_capture_ps"], 717)
        examples = [r for r in rows["gates.csv"] if r["design"] == "csa2" and r["period_ps"] == 9000]
        self.assertEqual({r["cycles"]: r["passed"] for r in examples}, {1: True, 2: False})
        bad, = [r for r in examples if not r["passed"]]
        self.assertEqual((bad["first_bad_launch"], bad["bit"]), (0, 9))


if __name__ == "__main__":
    unittest.main()
