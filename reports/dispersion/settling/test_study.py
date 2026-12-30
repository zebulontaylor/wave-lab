"""Check event selection, trace boundaries and all saved comparisons."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import study


class EventSelection(unittest.TestCase):
    def test_pulse_on_unchanged_pin(self):
        case = dict(design="sample", transitions=[[[], [100]], [[], [120]], [[], [80, 180]]])
        result = study.word(case, 1, [(0, 0), (1, 3)])
        self.assertEqual((result["changed"], result["settled"], result["activity"]), (20, 80, 100))
        self.assertEqual((result["changed_mask"], result["active_mask"]), ("003", "007"))

    def test_neighbors_cross_empty_intervals(self):
        step = study.STEP
        with patch.object(study, "WORDS", 3):
            groups = [[2 * step - 10], [], [2 * step - 20], []]
            gaps = list(study.pin_gaps(groups, 0, 0))
        self.assertEqual(gaps[1][0].fs, step + 10)
        self.assertEqual(gaps[1][1].fs, step - 20)
        self.assertFalse(gaps[1][1].censored)
        self.assertTrue(gaps[2][1].censored)
        self.assertEqual(gaps[2][1].fs, step * 9 // 10)

    def test_edge_coincident_with_capture(self):
        with self.assertRaisesRegex(ValueError, "coincides"):
            next(study.pin_gaps([[2 * study.STEP + 50]], 50, 0))


class SavedStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = study.study()

    def test_exports(self):
        with TemporaryDirectory() as folder:
            out = Path(folder)
            study.write(self.tables, out, detail=False)
            for file in out.glob("*.csv"):
                self.assertEqual(file.read_bytes(), (study.HERE / file.name).read_bytes(), file.name)

    def test_same_word_population_and_order(self):
        counts = {"all": 9719, "mixed": 8941, "one_bank": 778, "nine": 24}
        for row in self.tables["summary"]:
            self.assertEqual(row["words"], counts[row["subset"]])
        for row in self.tables["words"]:
            if row["changed_bits"]:
                self.assertLessEqual(row["changed"], row["settled"])
                self.assertLessEqual(row["settled"], row["activity"])
        for row in self.tables["pairs"]:
            self.assertEqual(row["words"], row["right_narrower"] + row["tied"] + row["right_wider"])

    def test_changed_metric_matches_original(self):
        with (study.matched.HERE / "cases.csv").open() as file:
            original = {r["design"]: r for r in csv.DictReader(file)
                        if r["corner"] == "tt" and r["period_ps"] == "3444"}
        for row in self.tables["summary"]:
            if row["subset"] == "all":
                expected = original[row["design"]]
                self.assertEqual(row["changed_p50_ps"], float(expected["word_p50_ps"]))
                self.assertEqual(row["changed_max_ps"], float(expected["worst_word_ps"]))

    def test_observed_quiet_and_censoring(self):
        for row in self.tables["quiet"]:
            self.assertEqual(row["pre_observed"], 10000)
            self.assertEqual(row["common_observed"], 9999)
            self.assertEqual(row["local_observed"], 9999)
        for row in self.tables["captures"]:
            self.assertEqual(row["post"].censored, row["launch"] == 9999)
            self.assertLessEqual(row["common"].fs, row["local"].fs)
            self.assertEqual(row["common"].fs, row["pre"].fs + row["post"].fs)

    def test_launch_8970(self):
        row = next(r for r in self.tables["examples"] if
                   r["design"] == "csax_latchpad" and r["launch"] == 8970)
        self.assertEqual((row["changed_ps"], row["settled_ps"], row["activity_ps"]),
                         (103.508, 212.505, 655.996))


if __name__ == "__main__":
    unittest.main()
