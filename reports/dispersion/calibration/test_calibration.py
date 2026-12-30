"""Check the frozen predictions, guard preservation, scoring and archived TX pairs."""
import csv
import gzip
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

import predict as p
import score

r = p.r


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.record = json.loads(p.FROZEN.read_bytes())

    def test_frozen_outputs(self):
        self.assertEqual(r.digest(self.record),
                         "1a3269b1ed845494bfa591fab8ff5caf1e127a4ec4e035cefd54fd3a4d0eec63")
        self.assertEqual(r.digest(list(p.cases())), self.record["words_sha256"])
        fit = self.record["fit"]
        self.assertEqual(sum(c["events"] for c in fit["coefficients"].values()), 452*3*8)
        for tag, name, words, offset, start in p.cases():
            for model in p.MODELS:
                values, run = p.forecast(model, words, name, offset, fit)
                self.assertEqual(self.record["runs"][tag][model], p.summarize(values, run, start))

    def test_disable_correction_recovers_reference(self):
        fit = self.record["fit"]
        for op in fit["coefficients"].values():
            op["delay"] = op["width"] = {}
        for mask, offset in (("logic", 0), ("full", -250), ("fanout2", 250)):
            fit["schedule"][mask].update(taps_ps=r.TAPS, tx_ps=(r.TX, r.IO["tx_width_ps"]))
            ref = r.Replay(p.DIRECTED, p.MASKS[mask], offset)
            test = p.Calibrated(p.DIRECTED, mask, offset, fit)
            for key in ("rise", "width", "bit", "phase", "bad", "clipped", "outside", "margin"):
                np.testing.assert_array_equal(getattr(test, key), getattr(ref, key))
            self.assertEqual(test.guard_counts, ref.guard_counts)
            if offset == -250:
                self.assertTrue(test.outside.any())

    def test_guard_failure_retains_candidate_pulses(self):
        values, run = p.forecast("local", p.DIRECTED, "fanout2", 250, self.record["fit"])
        stats = p.summarize(values, run, 0)
        self.assertGreater(stats["rejected"], 0)
        self.assertGreater(stats["failed_checks"]["launch_index"], 0)
        self.assertGreater(stats["failed_checks"]["overlap"], 0)
        self.assertEqual(values.shape, (2, 10, 8))
        self.assertTrue(np.isfinite(values).all())

    def test_measured_mean_is_offset_blind(self):
        fit = self.record["fit"]
        early, late = (p.forecast("mean", p.DIRECTED, "logic", t, fit)[0] for t in (-35, 35))
        np.testing.assert_array_equal(early, late)
        np.testing.assert_array_equal(np.ptp(early, axis=2), 0)
        a, b = (p.Calibrated(p.DIRECTED, "logic", t, fit) for t in (-35, 35))
        np.testing.assert_allclose(b.rise[r.INPUTS] - a.rise[r.INPUTS], 70)
        np.testing.assert_array_equal(a.width[r.INPUTS], b.width[r.INPUTS])
        self.assertGreater(np.max(abs(a.rise[r.OUTPUTS] - b.rise[r.OUTPUTS])), 0)

    def test_third_pin(self):
        gate = next(g for g in r.NODES if g["op"] == "smaj")
        pins = np.array([[1, 1, 1], [1, 1, 1], [1, 0, 1]])
        rises = np.array([[100, 100, 100], [120, 120, 120], [135, 135, 171]])
        batch = p.lookup(gate, p.MASKS["full"], pins, rises, np.full_like(rises, 150), 105)
        keys, features = batch[-2:]
        np.testing.assert_array_equal(features[:, keys.index("third_ps")], [15, 0, 40])
        np.testing.assert_array_equal(features[:, keys.index("first")], [1, 0, 0])

    def test_prefix_exclusion_and_matched_pairs(self):
        tests = [case for case in p.cases() if case[1] == "full"]
        values, observed = {}, {}
        for tag, _, words, offset, start in tests:
            obs = observed[tag] = np.zeros((2, 10, len(words)))
            obs[:, :, :start] = 900
            if offset == 35:
                obs[0, 0, :2] = [-6, 2]
            for model in p.MODELS:
                values[tag, model] = np.zeros_like(obs)
                if offset == 35:
                    values[tag, model][0, 0, :2] = [-3, 4]
        rows = list(score.compare(values, observed, tests))
        stream = next(r for r in rows if r["case"] == "full_stream" and r["bit"] == "all")
        self.assertEqual(stream["count"], 640)
        self.assertEqual(stream["mae_ps"], 0)
        pair = next(r for r in rows if r["case"] == "full_matched" and r["bit"] == 0)
        self.assertEqual(pair["count"], 8)
        self.assertEqual(pair["bias_ps"], 5/8)
        self.assertEqual(pair["span_error_ps"], -1)
        self.assertEqual(pair["max_abs_diff_ps"], -2)
        self.assertEqual(pair["max_error_ps"], 3)

    def test_missing_and_duplicate_crossings(self):
        case = ("full_tx+0", "full", [0], 0, 0)
        meta = dict(period_ps=1000, corner="tt", supply_v=1.8, inputs=[0],
                    runs={case[0]: dict(assisted=452, step_ps=5)})
        with tempfile.TemporaryDirectory(dir=p.HERE) as temp:
            root = Path(temp)
            (root / "results.json").write_text(json.dumps(meta))
            archive = root / "pulses.csv.gz"
            with gzip.open(archive, "wt", newline="") as f:
                writer = csv.writer(f)
                writer.writerow("case kind gate launch bit actual status arrival_ps width_ps".split())
                for bit, n in enumerate(r.OUTPUTS):
                    writer.writerow([case[0], "gate", n, 0, 0, 0, "pass" if bit else "missing", 12, 8])
            obs = score.read_outputs(root, [case])[case[0]][0]
            metrics = score.metrics(np.zeros_like(obs), obs)
            self.assertEqual(metrics["invalid"], 1)
            self.assertIsNone(metrics["mae_ps"])
            with gzip.open(archive, "at") as f:
                csv.writer(f).writerow([case[0], "gate", r.OUTPUTS[0], 0, 0, 0, "pass", 12, 8])
            with self.assertRaisesRegex(ValueError, "duplicate"):
                score.read_outputs(root, [case])

    def test_shift_tables(self):
        def rows(path):
            with path.open() as f:
                return list(csv.DictReader(f))

        events = rows(p.HERE / "shift_events.csv")
        totals = rows(p.HERE / "shift_scores.csv")
        bits = rows(p.HERE / "shift_bits.csv")
        self.assertEqual((len(events), len(totals), len(bits)), (240, 72, 720))
        expected = {(m, j, b) for m in p.MASKS for j in range(8) for b in range(10)}
        self.assertEqual({(v["mask"], int(v["launch"]), int(v["bit"])) for v in events}, expected)
        limits = {v["case"]: v for v in rows(p.DOT / "shift/offsets.csv") if v["level"] == "15"}
        for mask in p.MASKS:
            group = [row for row in events if row["mask"] == mask]
            extreme = max(group, key=lambda v: abs(float(v["measured_rise_ps"])))
            self.assertEqual(extreme["node"], limits[mask]["shifted_gate"])
            self.assertEqual(extreme["launch"], limits[mask]["shifted_launch"])
            self.assertEqual(abs(float(extreme["measured_rise_ps"])), float(limits[mask]["shift_ps"]))
        for row in totals + bits:
            self.assertEqual(row["invalid"], "0")
            self.assertEqual(int(row["count"]), 80 if row["bit"] == "all" else 8)
            if not row["case"].endswith("_matched"):
                continue
            subset = [v for v in events if v["mask"] + "_matched" == row["case"]
                      and row["bit"] in ("all", v["bit"])]
            key = "_" + row["quantity"] + "_ps"
            mae = np.mean([abs(float(v[row["model"] + key]) - float(v["measured" + key]))
                           for v in subset])
            self.assertAlmostEqual(mae, float(row["mae_ps"]), delta=1.1e-6)

    def test_stream_scoring_uses_only_scored_words(self):
        tests = [case for case in p.cases() if case[0].endswith("_stream")]
        words = tests[0][2]
        answers = [r.graph.reference("dot4", w) for w in words]
        meta = dict(period_ps=1000, corner="tt", supply_v=1.8, inputs=words, runs={})
        outputs = {}
        with tempfile.TemporaryDirectory(dir=p.HERE) as temp:
            root = Path(temp) / "stream"
            root.mkdir()
            with gzip.open(root / "pulses.csv.gz", "wt", newline="") as f:
                writer = csv.writer(f)
                writer.writerow("case kind gate launch bit actual status arrival_ps width_ps".split())
                for tag, name, _, _, _ in tests:
                    meta["runs"][tag] = dict(assisted=len(p.MASKS[name].fast), step_ps=5)
                    for model in p.MODELS:
                        outputs[tag, model] = np.full((2, 10, len(words)), 100)
                    for bit, node in enumerate(r.OUTPUTS):
                        for j, answer in enumerate(answers):
                            rail = (answer >> bit) & 1
                            t = 500 if j < 2 else 101
                            writer.writerow([tag, "gate", node, j, rail, rail, "pass", t, t])
            (root / "results.json").write_text(json.dumps(meta))
            tables = score.score(outputs, Path(temp), "stream")
        self.assertEqual(set(tables), {"stream_scores.csv", "stream_bits.csv"})
        pooled = list(csv.DictReader(tables["stream_scores.csv"].splitlines()))
        self.assertEqual(len(pooled), 18)
        self.assertTrue(all(row["count"] == "640" and float(row["mae_ps"]) == 1 for row in pooled))


if __name__ == "__main__":
    unittest.main()
