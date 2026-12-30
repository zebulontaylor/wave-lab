"""Check latch edge ordering, the original VCS traces and the saved predictions."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from predict import BASE, DESIGNS, HERE, WORDS, analyze, digest, latch, load, tables


class Latch(unittest.TestCase):
    def setUp(self):
        self.pin = dict(rise_fs=10, fall_fs=8, wire_fs=[2, 3],
                        arcs_fs={"GATE": [120, 140], "D": [70, 95]})

    def test_change_across_opening(self):
        # Just after opening, D-to-Q is shorter than GATE-to-Q.
        self.assertEqual(latch(self.pin, 1000, 1, [1009]), ([1132], "GATE", 1132))
        self.assertEqual(latch(self.pin, 1000, 1, [1011]), ([1083], "D", 1083))

    def test_pending_pulse(self):
        # At 1150 fs the pending rising Q has committed.
        self.assertEqual(latch(self.pin, 1000, 0, [950, 1149])[0], [])
        self.assertEqual(latch(self.pin, 1000, 0, [950, 1151])[0], [1153, 1223])

    def test_crossing_and_ties(self):
        for changes in ([507], [1509], [1010], [950, 1150]):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                latch(self.pin, 1000, 0, changes)


class Predictions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.designs = load()
        cls.tables = tables(cls.designs)

    def test_exports(self):
        with TemporaryDirectory() as folder:
            for name, rows in self.tables.items():
                path = Path(folder) / f"{name}.csv"
                analyze.write_csv(path, rows)
                self.assertEqual(path.read_bytes(), (HERE / path.name).read_bytes(), name)

    def test_3444_receiver_events(self):
        original = {case["design"]: case for case in analyze.load(analyze.HERE)
                    if case["period_ps"] == BASE and case["corner"] == "tt" and case["design"] in DESIGNS}
        for case in original.values():
            analyze.measured(case, analyze.stream())
        for row in self.tables["bits"]:
            if row["period_ps"] == BASE:
                events = original[row["design"]]["transitions"][row["bit"]]
                self.assertEqual(row["events_sha256"], digest(events), (row["design"], row["bit"]))

    def test_cancelled_pulse(self):
        pin = self.designs["csax_latchpad"]["pins"][7]
        self.assertEqual(latch(pin, BASE * 1000, 1, pin["d"][419]), ([4190855], "GATE", 4872071))

    def test_populations_and_falling_edge(self):
        for row in self.tables["cases"]:
            self.assertEqual((row["words"], row["changed"]), (9719, 44392))
            if row["model"] == "flop":
                for metric in ("delta_word_p50_ps", "delta_word_p95_ps", "delta_worst_word_ps"):
                    self.assertEqual(row[metric], (row["period_ps"] - BASE) / 2)
            else:
                self.assertEqual(row["gate_changes"] + row["data_changes"], 24482)
        for row in self.tables["bits"]:
            self.assertEqual(row["intervals"], WORDS - 1)
            if row["model"] == "flop" or row["bit"] < 4:
                self.assertEqual(row["delta_span_ps"], 0)


if __name__ == "__main__":
    unittest.main()
