"""Cross-check the period sweep against the annotated receiver events."""

import csv
import json
from pathlib import Path
import tempfile
import unittest

from evaluate import HERE, MIXED, comparisons, matched, predictions
from run_sweep import PERIODS, periods


class ClockSweep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.traces = matched.load(HERE)
        cls.tables = comparisons(cls.traces)

    def test_reproduction(self):
        with tempfile.TemporaryDirectory() as temp:
            for name, rows in self.tables.items():
                dest = Path(temp)/f"{name}.csv"
                matched.write_csv(dest, rows)
                self.assertEqual(dest.read_bytes(),(HERE/dest.name).read_bytes())
        self.assertEqual(predictions(),json.loads((HERE/"sources.json").read_text())["predictions"])

    def test_corners(self):
        self.assertEqual(len(self.tables["cases"]),36)
        self.assertEqual(len(self.tables["bits"]),360)
        for trial in MIXED:
            self.assertEqual(len(periods(trial)),12)
            for corner in PERIODS:
                group = [c for c in self.traces if c["design"]==trial and c["corner"]==corner]
                self.assertEqual({c["period_ps"] for c in group},set(PERIODS[corner]))
                self.assertEqual(len({c["report"]["annotation"]["sdf_sha256"] for c in group}),1)
                for case in group:
                    self.assertTrue(case["report"]["passed"])
                    self.assertEqual(len(case["midpoints"]),10)
                    for pin in case["midpoints"].values():
                        self.assertGreater(sum(pin["q_events_by_path"].values()),0)

    def test_flop_period_slope(self):
        for corner, values in PERIODS.items():
            few = [c for c in self.tables["cases"] if c["design"]=="csax_fallpad"
                   and c["corner"]==corner]
            self.assertEqual(len(few),len(values))
            self.assertEqual({c["multi_intervals"] for c in few},{0})
            for field in ("worst_word_ps","word_p50_ps"):
                self.assertEqual(len({round(c[field]-c["period_ps"]/2,3) for c in few}),1)

    def test_pairs(self):
        for row in self.tables["pairs"]:
            self.assertEqual(row["narrower"]+row["tied"]+row["wider"],row["words"])
            self.assertEqual(row["words"],{"all":9719,"mixed":8941,"one_bank":778}[row["subset"]])

    def test_forecasts(self):
        with (HERE.parent/"latch_model/bits.csv").open() as stream:
            frozen = {(r["design"],int(r["period_ps"]),int(r["bit"])):r for r in csv.DictReader(stream)}
        for row in self.tables["bits"]:
            if row["corner"]!="tt":
                self.assertIsNone(row["prediction_exact"])
                continue
            expected = frozen[row["design"],row["period_ps"],row["bit"]]
            self.assertEqual(row["prediction_exact"],row["events_sha256"]==expected["events_sha256"])
            self.assertEqual(row["prediction_exact"],row["bin_mismatches"]==0)


if __name__=="__main__":
    unittest.main()
