"""Check suite integrity, independent answers and failure reporting without EDA tools."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __package__:
    from . import cases, challenge, holdout, run
else:
    import cases
    import challenge
    import holdout
    import run


class Bench(unittest.TestCase):
    def test_reserved_inputs(self):
        pair = list(challenge.unseen())
        self.assertEqual(len(holdout.verify_inputs(pair)), 2)
        with self.assertRaisesRegex(ValueError, "changed"):
            holdout.verify_inputs(pair[:-1])

    def test_frozen_suite(self):
        self.assertEqual(cases.freeze(cases.suite()), run.load(run.HERE / "suite.json"))
        for case in cases.suite():
            with self.subTest(case=case.name):
                rows = [[int(n, 16) for n in line.split()] for line in case.burst().splitlines()]
                holdout.check_words(case, rows)
                changed = 0
                for _, answer in rows:
                    changed |= answer ^ rows[0][1]
                self.assertEqual(changed, (1 << case.widths[1]) - 1)

    def test_unequal_output_ports(self):
        split = next(case for case in cases.suite() if case.name == "split")
        self.assertEqual(split.expected(7 | 3 << 9 | 1 << 14), 10 | 1 << 10)
        with self.assertRaisesRegex(ValueError, "independent answer"):
            holdout.check_words(split, [[0, 0], [1, 2]])
        with self.assertRaisesRegex(ValueError, "outside launch"):
            split.expected(1 << 27)

    def test_rejects_static_output(self):
        stuck = cases.Region("stuck", dict(a=1), dict(y=1), ("1'b0",), lambda x: (0,))
        with self.assertRaisesRegex(ValueError, "uncovered output"):
            stuck.burst()

    def test_map_failure_stops_placement(self):
        def fail(log, cwd, args):
            log.write_text("Detailed log\nERROR proof failed\n")
            return dict(exit=7, wall_s=.1, cpu_s=.05, peak_mib=10)
        with TemporaryDirectory() as tmp, patch.object(run, "measure", side_effect=fail) as runner:
            row = run.benchmark(next(cases.suite()), Path(tmp) / "case", [], False, [])
        self.assertEqual(runner.call_count, 1)
        self.assertEqual(row["map"]["exit"], 7)
        self.assertEqual(row["error"], "ERROR proof failed")
        self.assertIn("map failed", list(run.table([row]))[-1])

    def test_saved_results(self):
        for name in ("generic", "automatic"):
            data = run.load(run.HERE / f"{name}.json")
            self.assertEqual(data["suite_sha256"], run.digest(run.HERE / "suite.json"))
            self.assertEqual(data["place_options"], ["--optimize"])
            self.assertFalse(data["map_only"])
            for case, row in zip(cases.suite(), data["rows"], strict=True):
                with self.subTest(mode=name, case=case.name):
                    self.assertEqual((row["case"], row["launch"], row["capture"]),
                                     (case.name, *case.widths))
                    if row["status"] != "placed":
                        self.assertIn(row["status"], ("map failed", "place failed"))
                        self.assertTrue(row["error"])
                        continue
                    self.assertEqual(row["map"]["exit"], 0)
                    self.assertEqual(row["place"]["exit"], 0)
                    self.assertEqual(row["cells"], sum(row["counts"].values()))
                    self.assertEqual(row["relays"], row["counts"].get("sbuf", 0))
                    self.assertLess(row["relay_um2"], row["cell_um2"])
                    self.assertAlmostEqual(row["cell_um2"]/row["row_um2"], row["utilization"], places=6)
                    self.assertLessEqual(row["peak_data_ff"], row["wire_estimate"]["peak_ff"])

    def test_comparison(self):
        generic = run.load(run.HERE / "generic.json")
        automatic = run.load(run.HERE / "automatic.json")
        self.assertEqual(generic["options"], ["--mapper", "generic", "--scheduler", "balanced", "--optimize"])
        self.assertEqual(automatic["options"], ["--mapper", "auto", "--scheduler", "auto"])
        readme = (run.HERE / "README.md").read_text()
        for old, new in zip(generic["rows"], automatic["rows"], strict=True):
            case = new["case"]
            values = (case, f"{new['launch']}/{new['capture']}", str(new["levels"]),
                      f"{new['relays']}/{new['cells']}", f"{old['cell_um2']:,.0f} → {new['cell_um2']:,.0f}",
                      f"{new['utilization']:.1%}", f"{new['peak_data_ff']:.1f}",
                      f"{new['wire_estimate']['peak_ff']:.1f}",
                      f"{new['map']['wall_s']:.2f} / {new['place']['wall_s']:.2f}")
            self.assertIn("| " + " | ".join(values) + " |", readme)

    def test_frozen_policy_no_retry(self):
        from hashlib import sha256
        import json
        import sys
        from types import SimpleNamespace
        pair = list(cases.suite())[:2]
        commitment = json.dumps(cases.freeze(pair, vectors=False), sort_keys=True,
                                separators=(",", ":")).encode()
        stub = SimpleNamespace(unseen=lambda: iter(pair))
        module = f"{holdout.__package__}.challenge" if holdout.__package__ else "challenge"

        def reject(log, cwd, argv):
            root = Path(argv[-1])
            root.mkdir()
            run.write(root / "policy.json", {"mode": "frozen"})
            if "--stop-after" in argv:
                return dict(exit=0)
            key = run.digest(root / "policy.json")
            self.assertEqual(argv[argv.index("--expect-policy") + 1], key)
            failure = dict(status="fail", error="no route", elapsed_s=1)
            run.write(root / "run.json", dict(policy_sha256=key, status="fail",
                                              failed_stage="route", stages=dict(route=failure)))
            return dict(exit=2)

        with TemporaryDirectory() as tmp, patch.dict(sys.modules, {module: stub}), \
                patch.object(holdout, "INPUTS", sha256(commitment).hexdigest()), \
                patch.object(holdout, "measure", side_effect=reject) as launch, \
                patch("builtins.print"):
            folder = Path(tmp) / "trial"
            self.assertEqual(holdout.run(folder), 1)
            self.assertEqual(launch.call_count, 3)
            saved = run.load(folder / "results.json")
            self.assertEqual(list(saved["results"]), [case.name for case in pair])
            for trial in saved["results"].values():
                self.assertEqual(trial["error"], "no route")
                self.assertEqual(trial["process"]["exit"], 2)
            with self.assertRaises(FileExistsError):
                holdout.run(folder)

    def test_routed_trials(self):
        import sys
        with patch.object(sys, "path", [str(run.LAB), *sys.path]):
            from reports.surfing.training import predict
        saved = run.load(run.HERE / "routed.json")
        self.assertEqual(saved["inputs"], holdout.verify_inputs(list(challenge.unseen())))
        self.assertEqual(saved["policy_sha256"], run.digest(run.HERE / "policy.json"))
        self.assertEqual(list(saved["inputs"]), list(saved["results"]))
        for case in challenge.unseen():
            row = saved["results"][case.name]
            root = run.HERE / "evidence" / case.name
            with self.subTest(case=case.name):
                self.assertEqual(row["status"], "pass")
                self.assertEqual(row["process"]["exit"], 0)
                for name, digest in row["sha256"].items():
                    self.assertEqual(run.digest(root / name), digest)
                summary = row["summary"]
                self.assertEqual(summary["policy_sha256"], saved["policy_sha256"])
                route = run.load(root / "route.json")
                self.assertTrue(route["routed"] and route["annotation"]["coupled"])
                self.assertEqual(route["design"], case.top)
                self.assertEqual(route["router_violations"], 0)
                self.assertEqual(route["sha256"]["routed.spef"], summary["spef_sha256"])
                self.assertEqual(route["routed_nets"], row["route"]["nets"])
                self.assertEqual(route["sink_pins"], row["route"]["sinks"])
                self.assertEqual(route["cell_area_um2"], summary["cell_area_um2"])
                selection = run.load(root / "selection.json")
                self.assertEqual(selection["status"], "selected")
                self.assertEqual(selection["code"], summary["release_code"])
                self.assertEqual(selection["delay_ps"], summary["read_ps"])
                plan = run.load(root / "plan.json")
                audit = run.load(root / "audit.json")
                for bank, report in zip(("training", "holdout"), audit["reports"], strict=True):
                    path = root / f"{bank}.json"
                    self.assertEqual(run.digest(path), summary[bank]["results_sha256"])
                    self.assertEqual(predict.certificate(path), report)
                    self.assertEqual(report["verdict"], "pass")
                    self.assertFalse(report["errors"])
                    rows = [list(pair) for pair in zip(report["source"]["words"], report["expected"], strict=True)]
                    self.assertEqual(rows, row["vectors"][bank])
                    holdout.check_words(case, rows)
                    overlap = run.load(path)["overlap"]
                    full = sum(pair["before_first_old_output_ps"] > 0 for pair in overlap)
                    partial = sum(pair["before_last_old_output_ps"] > 0 for pair in overlap) - full
                    self.assertEqual(full, summary[bank]["full_overlap_pairs"])
                    self.assertEqual(partial, summary[bank]["partial_overlap_pairs"])
                outcome = predict.audit(plan, audit["challenge"], audit["reports"])
                self.assertEqual(outcome, audit["outcome"])
                self.assertEqual(outcome["release_code"], summary["release_code"])
                self.assertIsNotNone(outcome["release_code"])
                self.assertEqual([x["reserve_ps"] for x in outcome["checks"]], summary["reserve_ps"])
