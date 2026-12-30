"""Check joins, clocked boundaries and the vectorized model against scalar replay."""
import csv
from dataclasses import replace
import json
import unittest

import numpy as np

import replay as r
import study


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.words = json.loads(study.WITNESS.read_bytes())["source"]["words"]
        cls.cases = {d.name: d for d in r.cases()}

    def test_scalar(self):
        # Negative phase stress crosses the fitted phase interval. Repeated words
        # still pulse and exercise the launch-ID check.
        words = self.words + [0, 0, 0xffffffff, 0xffffffff, 0x5555aaaa]
        for name, offset in (("full", 0), ("grounded", 35), ("full", -250)):
            with self.subTest(name=name, offset=offset):
                ref = r.Replay(words, self.cases[name], offset)
                timing = dict(corner="tt", period_ps=r.PERIOD, pulses=[
                    dict(rise_ps=r.TAPS[1:].tolist(), width_ps=220)])
                inputs = [dict(word=w, rise_ps=i*r.PERIOD + r.TX + offset, width_ps=r.IO["tx_width_ps"])
                          for i, w in enumerate(words)]
                sample = dict(r.IO, capture_ps=2*r.PERIOD)
                got = r.model.replay(r.GRAPH, r.CELLS, timing, inputs,
                                     assist=name == "full", receiver=sample, trace=True)
                for key, value in (("bit", ref.bit), ("rise_ps", ref.rise), ("width_ps", ref.width)):
                    scalar = np.array([[row[key] for row in launch] for launch in got["trace"]])
                    if key == "rise_ps":
                        scalar -= np.arange(len(words))[:, None]*r.PERIOD
                    np.testing.assert_allclose(value, scalar.T, atol=1e-9, rtol=0)
                self.assertEqual(got["good"], int((~ref.bad.any(axis=0)).sum()))
                self.assertEqual(got["errors"], {k: v for k, v in ref.guard_counts.items() if v})
                for key, margin in got["margins_ps"].items():
                    self.assertAlmostEqual(margin, ref.limits[key]["margin_ps"], places=8)
                if name == "full":
                    self.assertEqual(got["outside_table"], int(ref.outside.sum()))

    def test_majority_ties(self):
        bits = np.array([[1, 1, 0], [1, 1, 0], [1, 0, 0]])
        rises = np.array([[10, 20, 40], [10, 50, 10], [10, 10, 15]])
        value, active = r.enable("smaj", bits, rises)
        self.assertEqual(value.tolist(), [1, 1, 0])
        self.assertEqual(active.T.tolist(), [[True, True, False], [True, True, False],
                                              [False, True, True]])

    def test_register(self):
        hybrid = self.cases["hybrid"]
        early, late = (r.Replay(self.words, hybrid, t) for t in (-35, 35))
        self.assertTrue(np.any(early.rise[r.LEVELS[8]] != late.rise[r.LEVELS[8]]))
        np.testing.assert_array_equal(early.rise[r.LEVELS[9]], late.rise[r.LEVELS[9]])
        self.assertFalse(early.bad.any())
        base = r.Replay(self.words, hybrid, 0)
        delayed = r.Replay(self.words, replace(hybrid, relaunch_shift=170), 0)
        np.testing.assert_allclose(delayed.rise[r.OUTPUTS]-base.rise[r.OUTPUTS], 170)
        self.assertFalse(delayed.bad.any())
        wrong = r.Replay(self.words, self.cases["hybrid_2t"], 0)
        np.testing.assert_allclose(wrong.rise[r.OUTPUTS]-base.rise[r.OUTPUTS], 500)
        self.assertEqual(wrong.guard_words["hold"].sum(), len(self.words)-1)
        self.assertEqual(wrong.guard_words["launch_index"].sum(), len(self.words)-1)

    def test_bad_join_is_retained(self):
        run = r.Replay(self.words, self.cases["grounded"], 0)
        self.assertEqual(run.settled_mismatches, 0)
        self.assertEqual(run.bad.any(axis=0).sum(), 5)
        self.assertTrue(run.bad[474, 6])
        w = run.witness(474, 6)
        self.assertAlmostEqual(w["overlap_ps"] - 54, w["margin_ps"])
        self.assertLess(w["overlap_ps"], 0)
        self.assertEqual(len(list(study.witness_rows(run, json.loads(study.WITNESS.read_bytes())))), 80)

    def test_budget(self):
        for name in ("arithmetic", "shuffled", "fanout2"):
            self.assertEqual(len(self.cases[name].fast), 238)
        for level in r.LEVELS:
            self.assertEqual(len(self.cases["arithmetic"].fast.intersection(level)),
                             len(self.cases["shuffled"].fast.intersection(level)))

    def test_report(self):
        summary = json.loads((r.HERE / "summary.json").read_bytes())
        self.assertEqual(summary["streams"]["holdout"]["words"], 10240)
        self.assertEqual(summary["graph_sha256"], r.digest(r.GRAPH))
        with (r.HERE / "levels.csv").open() as f:
            rows = list(csv.DictReader(f))
        expected = 2*len(self.cases)*len(r.OFFSETS)*len(r.LEVELS)
        self.assertEqual(len(rows), expected)
        for row in rows:
            self.assertAlmostEqual(float(row["arrival_max_ps"]) - float(row["arrival_min_ps"]),
                                   float(row["span_ps"]), places=5)
            self.assertLessEqual(float(row["within_max_ps"]), float(row["span_ps"]))
            self.assertLessEqual(float(row["net_span_max_ps"]), float(row["span_ps"]))
            self.assertLessEqual(float(row["span_ps"]), float(row["pooled_span_ps"]))

    def test_witness_pairs(self):
        data = json.loads((r.HERE / "summary.json").read_bytes())["witness_pairs"]
        with (r.HERE / "witness.csv").open() as f:
            rows = list(csv.DictReader(f))
        for name, pair in data.items():
            arrivals = np.empty((3, 10, len(self.words)))
            selected = [row for row in rows if row["design"] == name]
            self.assertEqual(len(selected), arrivals.size)
            for row in selected:
                offset = r.OFFSETS.index(int(row["offset_ps"]))
                arrivals[offset, int(row["bit"]), int(row["launch"])] = float(row["arrival_ps"])
            shift = arrivals[2] - arrivals[0]
            np.testing.assert_allclose(shift.mean(axis=1), pair["bit_mean_shift_ps"], atol=1e-6)
            self.assertAlmostEqual(abs(shift).max(), pair["shift_abs_max_ps"], places=5)
            self.assertAlmostEqual(np.ptp(arrivals), pair["pooled_span_ps"], places=5)


if __name__ == "__main__":
    unittest.main()
