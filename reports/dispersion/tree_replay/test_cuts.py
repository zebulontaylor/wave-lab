"""Cross-check cut accounting and the guarded midpoint timing screen."""
import csv
from dataclasses import replace
import json
import unittest

import cuts
import replay as r
import study


class CutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (r.HERE / "cuts.csv").open() as f:
            cls.rows = list(csv.DictReader(f))
        cls.masks = {d.name: d for d in r.cases()}

    def test_boundaries(self):
        for depth in cuts.DEPTHS:
            used = {pin for g in r.NODES if g["level"] == depth+1 for pin in g["args"]}
            self.assertEqual(used, set(r.LEVELS[depth]))
        for row in self.rows:
            width = len(r.LEVELS[int(row["cut"])])
            self.assertEqual(int(row["dff_bits"]), width)
            self.assertEqual(int(row["estimated_only"]), int(width > 32))
            self.assertEqual(row["pre_min_overlap_ps"] == "", row["cut"] == "1")

    def test_midpoint_budget(self):
        limits = json.loads((r.operating.PHYSICAL / "sync/limits.json").read_bytes())["tt"]
        self.assertEqual(cuts.SETUP_PS, limits["setup_rising"] + 20 + 2*6)
        self.assertEqual(cuts.HOLD_PS, limits["hold_rising"] + 20 + 6)
        for row in self.rows:
            setup = float(row["cut_setup_ps"]) - cuts.SETUP_PS
            hold = float(row["cut_hold_ps"]) - cuts.HOLD_PS
            final = min(float(row["out_setup_ps"]), float(row["out_hold_ps"]))
            self.assertAlmostEqual(float(row["cut_guarded_setup_ps"]), setup, places=5)
            self.assertAlmostEqual(float(row["cut_guarded_hold_ps"]), hold, places=5)
            self.assertAlmostEqual(float(row["guarded_slack_ps"]), min(setup, hold, final), places=5)

    def test_coverage(self):
        keys = [(row["split"], row["design"], int(row["cut"]), int(row["offset_ps"]))
                for row in self.rows]
        self.assertEqual(len(keys), len(set(keys)))
        for split in ("train", "holdout"):
            for d in cuts.MASKS:
                for depth in cuts.DEPTHS:
                    self.assertIn((split, d, depth, 0), keys)
        for split in ("train", "holdout", "witness"):
            for d in cuts.MASKS:
                for depth in (cuts.ANCHOR, cuts.ALTERNATE):
                    for offset in r.OFFSETS:
                        self.assertIn((split, d, depth, offset), keys)

    def test_segment_accounting(self):
        words = json.loads(study.WITNESS.read_bytes())["source"]["words"]
        for name, cut in (("grounded", 8), ("arithmetic", 10), ("full", 14)):
            design = replace(self.masks[name], cut=cut, relaunch_shift=cuts.RELAUNCH_PS)
            run = cuts.CutReplay(words, design, 0)
            row = cuts.row("witness", run)
            self.assertEqual(row["pre_guard_events"] + row["post_guard_events"],
                             sum(run.guard_counts.values()))
            self.assertEqual(row["invalid_words"], int(run.bad.any(axis=0).sum()))
            self.assertEqual(row["pre_clipped_events"] + row["post_clipped_events"],
                             int(run.clipped.sum()))
            self.assertEqual(row["pre_outside_events"] + row["post_outside_events"],
                             int(run.outside.sum()))

    def test_holdout(self):
        for row in self.rows:
            if row["split"] != "holdout" or row["offset_ps"] != "0":
                continue
            self.assertEqual(int(row["words"]), study.HOLDOUT)
            if row["design"] == "grounded":
                self.assertGreater(int(row["invalid_words"]), 0)
            else:
                passes = int(row["invalid_words"]) == 0 and float(row["guarded_slack_ps"]) >= 0
                self.assertEqual(passes, 4 <= int(row["cut"]) <= 11)
            if row["design"] == "arithmetic" and int(row["cut"]) == cuts.ALTERNATE:
                self.assertEqual(int(row["pre_clipped_events"]) + int(row["post_clipped_events"]), 0)
                self.assertGreater(float(row["guarded_slack_ps"]), 80)
                self.assertLess(float(row["output_span_ps"]), 20)


if __name__ == "__main__":
    unittest.main()
