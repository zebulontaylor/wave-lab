"""Check plotted clock codes and receiver transitions against the saved runs."""

import unittest

from render import BOUNDS, EDA, corners, read, render, witness


class VariationViewerTest(unittest.TestCase):
    def setUp(self):
        self.data = read(BOUNDS / "spatial_tile_joint2.json")
        self.replay = read(EDA / "replay/results/variation_tile_joint2.json")

    def test_grid_and_crossed_bounds(self):
        nominal, upper, split = corners(self.data)["ss_n40C_1v40"]["rows"]
        self.assertIn(18200, nominal["codes"])
        self.assertEqual(upper["codes"], [17650])
        self.assertGreater(split["low"], split["high"])
        self.assertEqual(split["codes"], [])

    def test_compact_layouts(self):
        main = corners(read(BOUNDS / "spatial_tile_cm3100.json"))["ss_n40C_1v40"]
        self.assertEqual(main["preset"], 12400)
        self.assertTrue(all(main["preset"] in r["codes"] for r in main["rows"]))
        fast = corners(read(BOUNDS / "spatial_tile_cm2700.json"))["ss_n40C_1v40"]
        split = fast["rows"][2]
        self.assertEqual((split["limit"], split["low"], split["high"]),
                         ("directional", 11158, 10624))
        self.assertEqual(split["codes"], [])

    def test_guard_rejects_unguarded_code(self):
        upper = self.data["corners"]["ss_n40C_1v40"]["deterministic"]["upper_fast"]
        upper["codes_ps"] = [17700]
        with self.assertRaisesRegex(ValueError, "100 ps codes"):
            corners(self.data)

    def test_edge_and_recovery(self):
        data = witness(self.data, self.replay)
        self.assertEqual([r["dt"] for r in data["rows"]], [862105, -90859, 459141])
        self.replay["fields"]["ss_upper_-5"]["runs"]["17650"]["pair"]["fall_fs"] += 1
        with self.assertRaisesRegex(ValueError, "D transition"):
            witness(self.data, self.replay)

    def test_self_contained(self):
        page = render()
        self.assertNotIn("__DATA__", page)
        self.assertNotIn("<script src=", page)
        self.assertIn('"layouts":{"tile_cm3100":', page)
        self.assertIn("tile_cm2700", page)
        self.assertIn("tile_clone_robust", page)
        self.assertIn("_2096_/D", page)
