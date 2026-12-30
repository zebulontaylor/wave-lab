"""Check the saved grid, original forecasts and independent TT measurements."""

from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scan import DESIGNS, HERE, METRICS, predict, read, tables, windows, witness


class PeriodScan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {(r["design"], int(r["period_ps"])): r for r in read(HERE / "cases.csv")}
        cls.models = predict.load()

    def test_windows_and_ties(self):
        grid = windows()
        self.assertEqual(list(self.cases), [(name, ps) for name in DESIGNS for ps in grid[name]])
        sums = [t for _, t in predict.analyze.stream()]
        ambiguous = set()
        for tie in read(HERE / "ties.csv"):
            name, period = tie["design"], int(tie["period_ps"])
            ambiguous.add((name, period))
            launch, bit = int(tie["launch"]), int(tie["bit"])
            pin = self.models[name]["pins"][bit]
            self.assertIn(int(tie["time_fs"]), pin["d"][launch])
            old = (sums[launch - 1] >> bit) & 1
            with self.assertRaisesRegex(ValueError, "D exactly at"):
                predict.latch(pin, period * 1000, old, pin["d"][launch])
        self.assertEqual(len(ambiguous), 50)
        for key, row in self.cases.items():
            self.assertEqual(row["status"], "ambiguous" if key in ambiguous else "ok")
            self.assertEqual(int(row["words"]), 9719)
            if key in ambiguous:
                self.assertTrue(all(not row[k] for k in METRICS))
            else:
                for changed, activity in zip(METRICS[:4], METRICS[4:]):
                    self.assertLessEqual(float(row[changed]), float(row[activity]))

    def test_frozen_and_measured(self):
        for folder, fields, expected in (("latch_model", METRICS[:4], 10), ("clock_sweep", METRICS, 8)):
            checked = 0
            for ref in read(HERE.parent / folder / "cases.csv"):
                if ref["corner"] != "tt" or ref["design"] not in DESIGNS:
                    continue
                key = ref["design"], int(ref["period_ps"])
                if folder == "clock_sweep":
                    self.assertEqual(ref["passed"], "True")
                for field in (*fields, "words", "worst_word_launch"):
                    self.assertEqual(self.cases[key][field], ref[field], (folder, key, field))
                checked += 1
            self.assertEqual(checked, expected)

    def test_thresholds(self):
        bounds = read(HERE / "bounds.csv")
        for item in read(HERE / "thresholds.csv"):
            name, key, limit = item["design"], item["metric"], float(item["limit_ps"])
            first = int(item["period_ps"])
            for period in windows()[name]:
                row = self.cases[name, period]
                if row["status"] == "ok":
                    self.assertEqual(float(row[key]) <= limit, period >= first)
            for row in bounds:
                if row["design"] == name:
                    self.assertLessEqual(float(row["lower_" + key]), float(row["upper_" + key]))
                    if int(row["period_ps"]) < first:
                        self.assertGreater(float(row["lower_" + key]), limit)
                    else:
                        self.assertLessEqual(float(row["upper_" + key]), limit)

    def test_pending_q_witness(self):
        earlier, a, b = witness(self.models)
        self.assertEqual((earlier["period_ps"], earlier["fall_minus_due_fs"]), (3664, 1155))
        self.assertEqual((a["fall_minus_due_fs"], b["fall_minus_due_fs"]), (155, -845))
        self.assertEqual((a["trigger"], b["trigger"]), ("GATE", "D"))
        self.assertEqual((a["word_ps"], b["word_ps"]), (83.225, 628.810))

    @unittest.skipUnless(find_spec("numpy"), "full grid regeneration requires NumPy")
    def test_exports(self):
        with TemporaryDirectory() as temp:
            for name, rows in tables().items():
                path = Path(temp) / f"{name}.csv"
                predict.analyze.write_csv(path, rows)
                self.assertEqual(path.read_bytes(), (HERE / path.name).read_bytes(), name)


if __name__ == "__main__":
    unittest.main()
