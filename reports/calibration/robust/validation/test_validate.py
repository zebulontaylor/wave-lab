"""Regression controls from the archived compact tile and a launch-skewed variant."""

import sys
import unittest

import validate as v

sys.path.insert(0, str(v.PHYSICAL / "scripts"))
from screen import clock_ranges


class InputScreen(unittest.TestCase):
    def test_joint_selector(self):
        folder = v.HERE / "tile_r3"
        manifest = folder / "manifest.json"
        inputs = v.autotune.reports(folder / "timing.json", folder / "summary.json",
                                   folder / "directional.json", manifest)
        launch = v.read(folder / "launch_inputs.json"), v.read(manifest)
        table = v.autotune.build(inputs, folder / "summary.json", v.SENSOR, ocv_ppm=v.PPM,
                                 ocv_bounds=folder / "bounds.json", launch_data=launch)
        self.assertTrue(table["feasible"] and table["launch_aware"])
        result = v.evaluate(table, v.read(folder / "bounds.json"), *launch)
        self.assertEqual(result, v.read(folder / "validation.json"))

    def test_rejected_grid(self):
        for name, upper, lower, pulse, hold in (("tile_r3m", 12000, 12100, -92482, -73300),
                                                ("tile_r3c", 11300, 11800, -413287, -486250)):
            with self.subTest(name=name):
                path = v.HERE / "rejected" / name
                trial = v.read(path / "trial.json")
                data = v.read(path / "bounds.json")
                manifest = v.read(path / "manifest.json")
                sha = trial["sha256"]
                self.assertEqual(sha["plan.json"], v.digest(v.HERE / "plans" / (name + ".json")))
                self.assertEqual(sha["ss_n40C_1v40/clock.tsv"], v.digest(path / "clock.tsv"))
                clocks = {pin + "/CLK" for pin in manifest["launches"] + manifest["captures"]}
                endpoints = {pin + "/D" for pin in manifest["captures"]}
                self.assertEqual(clock_ranges(path / "clock.tsv", clocks, endpoints),
                                 trial["clock"]["ss_n40C_1v40"])
                self.assertEqual(data["clock"], v.CLOCK)
                self.assertTrue(manifest["source_sha256"].items() <= sha.items())
                sdfs = {tag + ".sdf": manifest["annotation"][tag]["sdf_sha256"] for tag in v.TAGS}
                self.assertEqual(data["sha256"], dict(manifest["source_sha256"], **sdfs))
                rows = data["corners"]["ss"]["rows"]
                grid = {p: v.ocv.checks(rows, p, v.PPM, 5, 1000) for p in v.bounds.GRID}
                self.assertEqual(grid[upper]["directional"]["slack_fs"], pulse)
                self.assertEqual(grid[lower]["hold"]["slack_fs"], hold)
                self.assertFalse(any(all(c["passed"] for c in row.values()) for row in grid.values()))

    def test_routed_trial(self):
        result = v.verify(v.HERE, "tile_r3")
        for tag, period in zip(v.TAGS, (3000, 1900, 12400)):
            row = result["corners"][tag]
            self.assertEqual(row["selected_ps"], period)
            ref = row["at_reference"]
            extra = row["extra_shift"]["shift_fs"]
            self.assertGreater(min(ref["checks"][k]["slack_fs"] for k in ("setup", "hold")), extra)
            self.assertGreater(min(ref["launch"][k] for k in ("setup_fs", "hold_fs")), extra)

    def test_original_tile(self):
        result = v.comparator()
        self.assertTrue(result["accepted"])
        self.assertEqual(v.periods(), dict(tt=3100, ff=2000, ss=12500))
        ss = result["corners"]["ss"]
        self.assertEqual(ss["checks"]["directional"]["slack_fs"], 12319)
        self.assertEqual(ss["checks"]["hold"]["slack_fs"], 49150)
        self.assertEqual(ss["launch"]["extra_fs"], 20061)
        self.assertEqual(ss["extra_shift"]["endpoint_fs"], 45407)

    def test_reject_partial_edges(self):
        inputs = v.read(v.HERE / "reference_inputs.json")
        next(iter(inputs["ff"]["pins_fs"].values()))["wire"].pop()
        manifest = v.read(v.CAL / v.CONTROL / "manifest.json")
        with self.assertRaisesRegex(ValueError, "both D transitions"):
            v.input_limits(inputs, manifest, v.reference())

    def test_reject_skewed_launch(self):
        folder = v.CAL / "tile_cskew2"
        launch = v.CAL / "launch"
        path = launch / "bounds.json"
        data = v.read(path)
        manifest = folder / "manifest.json"
        inputs = v.autotune.reports(folder / "timing.json", folder / "summary.json",
                                   folder / "directional.json", manifest)
        table = v.autotune.build(inputs, folder / "summary.json", v.SENSOR,
                                 ocv_ppm=v.PPM, ocv_bounds=path)
        for tag, target in v.periods().items():
            row = data["corners"][tag]
            row.update(v.bounds.sweep(row["rows"], 2, target, v.CLOCK))
        result = v.evaluate(table, data, v.read(launch / "launch_inputs.json"), v.read(manifest))
        self.assertFalse(result["accepted"])
        for tag, period, slack in (("tt", 3300, -30082), ("ff", 2100, -65004)):
            row = result["corners"][tag]
            self.assertEqual(row["selected_ps"], period)
            self.assertTrue(all(c["passed"] for c in row["checks"].values()))
            self.assertEqual(row["launch"]["hold_fs"], slack)
            self.assertNotIn(period, row["legal_ps"])
        ss = result["corners"]["ss"]
        self.assertIsNone(ss["selected_ps"])
        self.assertEqual((ss["lower_grid_ps"], ss["upper_grid_ps"]), (14000, 12600))


if __name__ == "__main__":
    unittest.main()
