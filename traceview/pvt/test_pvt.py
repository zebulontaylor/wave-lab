"""Regression checks against the archived SKY130 points."""

from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from traceview.pvt.render import collect, render


class PVTViewer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.designs = collect()
        cls.tile = cls.designs["tile_cm3100"]["rows"]
        cls.dot = cls.designs["binary_dot"]["rows"]

    def test_groups(self):
        self.assertEqual(self.tile.keys(), self.dot.keys())
        for rows, fits in ((self.tile, 6), (self.dot, 7)):
            self.assertEqual(Counter(r["group"] for r in rows.values()), {0: 3, 1: 6, 2: 5, 3: 2})
            self.assertEqual(sum(r["in_range"] and r["result"] == "inside" for r in rows.values()), fits)
            self.assertTrue(all(r["result"] == "inside" for r in rows.values() if r["anchor"]))
            self.assertEqual(rows["ff_n40C_1v76"]["result"], "unresolved")
            self.assertIsNone(rows["ff_n40C_1v76"]["period_ps"])
            self.assertLess(rows["ss_n40C_1v28"]["controller"], 0)
            self.assertTrue(all(r["result"] == "fault" for r in rows.values() if not r["in_range"]))

    def test_disjoint(self):
        for data in self.designs.values():
            self.assertTrue(data["pairs"])
            for pair in data["pairs"]:
                a, b = (data["rows"][k] for k in pair["keys"])
                self.assertTrue(set(a["grid_ps"]).isdisjoint(b["grid_ps"]))
                self.assertTrue(all(a[k] == b[k] for k in ("rise", "fall", "period_ps")))
        voltage = ["ff_n40C_1v56", "ff_n40C_1v65"]
        self.assertEqual(self.designs["tile_cm3100"]["pairs"][0]["keys"], voltage)
        self.assertNotIn(voltage, [p["keys"] for p in self.designs["binary_dot"]["pairs"]])

    def test_gate_results_are_separate(self):
        point = self.tile["ss_n40C_1v60"]
        self.assertEqual((point["period_ps"], point["result"]), (3200, "short"))
        self.assertEqual(point["setup"], -6129)
        self.assertEqual(self.tile["ff_n40C_1v65"]["hold"], -57)
        runs = {v["preset"]: v for v in point["vcs"]}
        self.assertEqual(runs["nominal"]["first_bad_launch"]["observed"], "x")
        self.assertEqual(runs["nominal"]["post_startup_bad_launch"]["observed"], 1)
        self.assertEqual((runs["retuned"]["period_ps"], runs["retuned"]["outcome"]), (6800, "pass"))
        self.assertFalse(any(r["vcs"] for r in self.dot.values()))

    def test_four_tap_tables(self):
        for name, data in self.designs.items():
            points = data["four"]
            self.assertEqual(len({r["clk_code"] for r in points.values() if r["clk_code"]}), 9)
            for key, r in points.items():
                rtl, = [run for run in r["vcs"] if not run["routed"]]
                if data["rows"][key]["in_range"]:
                    self.assertIn(r["period_ps"], data["rows"][key]["grid_ps"])
                    self.assertEqual((rtl["outcome"], rtl["checked"], rtl["restart_words"]), ("pass", 10000, 4))
                else:
                    self.assertIsNone(r["period_ps"])
                    self.assertEqual((rtl["outcome"], rtl["checked"]), ("stopped", 0))
            for pair in data["pairs"]:
                first, second = (points[k] for k in pair["keys"])
                self.assertNotEqual(first["counts"], second["counts"])
                self.assertNotEqual(first["period_ps"], second["period_ps"])
            self.assertEqual(points["ss_n40C_1v60"]["counts"], [2, 2, 3, 3])
            self.assertEqual(points["ss_n40C_1v60"]["period_ps"], 6700 if name == "tile_cm3100" else 6000)
            self.assertEqual(points["ss_n40C_1v44"]["shift"], 2148)

    def test_separate_sensor_model(self):
        self.assertEqual(sum(bool(r["analog"]) for r in self.tile.values()), 14)
        anchor = self.tile["tt_025C_1v80"]
        self.assertEqual((anchor["clk_code"], anchor["analog"]["code"]), (2, 1))
        self.assertEqual(sum(r["clk_code"] != r["analog"]["code"] for r in self.tile.values()
                             if r["clk_code"] is not None), 6)

    def test_embedded_data(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "chart.html"
            render(self.designs, path)
            page = path.read_text()
            payload = page.split('id="data">', 1)[1].split("</script>", 1)[0]
            self.assertEqual(json.loads(payload), self.designs)
            self.assertNotIn("<script src=", page)
