"""Check placement budgets, deterministic sampling and retained invalid words."""
import csv
import unittest

import numpy as np

import permutations as p
import replay as r
import study


class PlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.designs = list(p.placements())
        with (r.HERE / "permutations.csv").open() as f:
            cls.rows = list(csv.DictReader(f))

    def test_budget_and_identity(self):
        self.assertEqual(len(self.designs), 131)
        self.assertEqual(len({d.fast for d in self.designs}), len(self.designs))
        self.assertEqual(len(self.rows), len(self.designs))
        for d, row in zip(self.designs, self.rows, strict=True):
            self.assertEqual(row["mask"], d.name)
            self.assertEqual(row["mask_sha256"], r.digest(sorted(d.fast)))
            self.assertEqual(len(d.fast), 238)
            self.assertEqual([len(d.fast.intersection(ids)) for ids in r.LEVELS], p.COUNTS)
            self.assertEqual(int(row["words"]), study.HOLDOUT)
        self.assertEqual([d.name for d in self.designs[3:]], list(map(str, range(128))))
        shuffled = next(d for d in r.cases() if d.name == "shuffled")
        self.assertEqual(p.shuffled(471).fast, shuffled.fast)

    def test_topology_score(self):
        # An all-grounded path has one cell per level on every input.
        self.assertEqual(p.structure(frozenset())["max_xor_gap"], 0)
        self.assertEqual(p.structure(p.ARITHMETIC.fast)["reversed_pairs"], 0)
        self.assertEqual(p.structure(p.ARITHMETIC.fast)["final_xor_gap"], 2)
        swap = next(d for d in self.designs if d.name == "swap_464_466")
        self.assertEqual(swap.fast ^ p.ARITHMETIC.fast, {464, 466})
        self.assertEqual(p.structure(swap.fast)["final_xor_gap"], 4)
        for d, row in zip(self.designs, self.rows, strict=True):
            for name, score in p.structure(d.fast).items():
                self.assertEqual(int(row[name]), score)

    def test_diagnostic_spans(self):
        for row in self.rows:
            failed = int(row["invalid_words"])
            clean = int(row["clean_words"])
            self.assertLessEqual(clean+failed, study.HOLDOUT)
            self.assertGreaterEqual(float(row["output_span_ps"]), float(row["within_max_ps"]))
            if clean:
                self.assertLessEqual(float(row["clean_span_ps"]), float(row["output_span_ps"]))
            else:
                self.assertEqual(row["clean_span_ps"], "")
            self.assertEqual(float(row["min_overlap_slack_ps"]) < 0,
                             int(row["overlap_rejections"]) > 0)
        words = study.words(r.GRAPH, study.TRAIN+study.HOLDOUT, study.SEED)[study.TRAIN:]
        for design, row in zip(self.designs[:2], self.rows[:2], strict=True):
            run = r.Replay(words, design, 0)
            self.assertEqual(int(row["invalid_words"]), int(run.bad.any(axis=0).sum()))
            self.assertAlmostEqual(float(row["output_span_ps"]), np.ptp(run.rise[r.OUTPUTS]), places=5)
            self.assertAlmostEqual(float(row["min_overlap_slack_ps"]), np.nanmin(run.margin), places=5)

    def test_witness(self):
        with (r.HERE / "permutations.witness.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 72)
        self.assertEqual({int(row["mask"]) for row in rows}, set(p.WITNESS_SEEDS))
        for actual, expected in zip(rows, p.witness_rows(), strict=True):
            self.assertEqual(actual, {k: "" if v is None else str(v) for k, v in expected.items()})
            if int(actual["invalid"]):
                self.assertEqual(actual["first_check"], "overlap")
                first = int(actual["first_node"])
                self.assertEqual(int(actual["first_level"]), r.NODES[first-len(r.INPUTS)]["level"])
            else:
                self.assertEqual(actual["first_level"], "")


if __name__ == "__main__":
    unittest.main()
