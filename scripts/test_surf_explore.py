"""Exercise graph selection, shared training and frozen challenge guards without physical jobs."""

from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import surf_block as block
import surf_explore as explore
from surf_run import Run, digest, graph_digest, read, write


class Search(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for stream in (redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO())):
            stream.__enter__()
            self.addCleanup(stream.__exit__, None, None, None)

    def test_infer_region_and_rank_before_opening_any_answers(self):
        out = self.root / "graph"
        source = block.EDA / "surfing/lower/add8.sv"
        status = block.main(["--explore", "--budget", "1", "--stop-after", "graph",
                             "--rtl", str(source), "--out", str(out)])
        self.assertEqual(status, 0)
        self.assertEqual(read(out / "manifest.json")["top"], "add8_wave")
        stages = read(out / "run.json")["stages"]
        self.assertEqual(stages["graph"]["family"], "general")
        self.assertFalse(read(out / "preflight.json")["affine"])
        self.assertEqual(stages["graph"]["attempted"], len(read(out / "recipes.json")))
        self.assertEqual(len(stages["graph"]["shortlist"]), 1)
        report = read(out / "ranking.json")
        self.assertTrue(report["proof_required"])
        self.assertGreater(len(report["ranking"]), 1)
        self.assertEqual(stages["graph"]["ranking_sha256"], digest(out / "ranking.json"))
        self.assertFalse((out / "training.hex").exists())
        self.assertFalse((out / "holdout.hex").exists())
        self.assertFalse((out / "trials").exists())

    def test_affine_dispatch_without_mapper_or_vector_access(self):
        policy, out = self.root / "frozen", self.root / "candidate"
        flags = ["--explore", "--registered", "--train", "absent-train.hex", "--holdout", "absent-held.hex"]
        self.assertEqual(block.main([*flags, "--stop-after", "policy", "--out", str(policy)]), 0)
        key = digest(policy / "policy.json")
        self.assertEqual(block.main([*flags, "--stop-after", "graph", "--out", str(out),
                                     "--rtl", str(block.EXAMPLE / "mix24.sv"), "--expect-policy", key]), 0)
        run = read(out / "run.json")
        stages = run["stages"]
        cone = read(out / "preflight.json")
        self.assertEqual((cone["inputs"], cone["outputs"]), (24, 9))
        self.assertGreater(cone["inverted_outputs"], 0)
        self.assertEqual(read(out / "ranking.json")["affine"], cone)
        self.assertEqual(stages["region"]["plan"], "affine_recipes")
        self.assertEqual(stages["graph"]["family"], "affine")
        attempts = stages["graph"]["candidates"]
        self.assertEqual(stages["graph"]["attempted"], len(attempts))
        self.assertEqual({row["flags"][1] for row in attempts}, {"linear", "linear_grouped"})
        self.assertTrue(all(row["proof"] == "affine coefficients and cell SAT and launch equivalence"
                            for row in attempts))
        self.assertEqual(len({row["graph_sha256"] for row in attempts}), stages["graph"]["distinct_proved"])
        self.assertFalse((out / "training.hex").exists())
        self.assertFalse((out / "holdout.hex").exists())

    def test_bad_flags_and_bounds(self):
        for flags in (["--budget", "0"], ["--max-depth", "-1"], ["--score", "energy"], ["--tight"],
                      ["--max-measured-pj", "nan"], ["--max-measured-pj", "1", "--stop-after", "place"],
                      ["--routed", "--drt-iterations", "65"], ["--routed", "--detour-limit-ff", "inf"],
                      ["--mapper", "increment"], ["--route-seconds", "600"], ["--route", "older"]):
            with self.subTest(flags=flags), self.assertRaises(SystemExit):
                block.options(["--explore", "--example", *flags])
        settings = block.options(["--explore", "--example", "--registered"])
        self.assertTrue(settings.auto and settings.balance and settings.spread)
        self.assertEqual(settings.attempts, 1)
        hinted = block.options(["--explore", "--example", "--registered", "--period", "810"])
        trial = explore.trial_flags(hinted, self.root / "inputs", "train", 120)
        self.assertEqual(trial[trial.index("--period") + 1], "810")

    def test_weak_registered_ranker_uses_matching_model(self):
        out = self.root / "weak"
        flags = ["--example", "--explore", "--weak", "--registered", "--stop-after", "graph"]
        self.assertEqual(block.main([*flags, "--out", str(out)]), 0)
        model = digest(block.EDA / "surfing/energy/weak_probes.json")
        report = read(out / "ranking.json")
        self.assertEqual(report["profile"], "weak")
        self.assertTrue(report["registered"])
        for row in report["candidates"].values():
            self.assertEqual(row["energy_model_sha256"], model)
            self.assertGreater(row["boundary_area_um2"], 0)
        self.assertEqual(read(out / "graphs/energy_lead/mapping.json")["score"], "weak-energy")

    def test_energy_limit_counts_drain_and_stays_unrounded(self):
        measurement = dict(burst_energy_pj=30.000001, launches=6, clocks=9)
        item = {}
        self.assertFalse(explore.energy_check(item, measurement, 5))
        self.assertEqual(item["status"], "rejected")
        self.assertGreater(item["energy"]["pj_per_launch"], 5)
        self.assertTrue(explore.energy_check({}, dict(measurement, burst_energy_pj=30), 5))
        with self.assertRaises(ValueError):
            explore.energy_check({}, dict(measurement, burst_energy_pj=float("nan")), 5)

    def test_measured_holdout_veto_never_falls_back(self):
        root = self.root
        run = Run(root, [])
        trial = root / "trials" / "first"
        trial.mkdir(parents=True)
        write(trial / "run.json", {})
        settings = dict(weak=True, registered=True, routed=True, max_measured_pj=9)
        shared = dict(profile="weak", settings=settings, routed=True)
        comparison = dict(winner=0, shared=shared, candidates=[dict(pj_per_launch=8)])
        write(root / "comparison.json", comparison)
        write(root / "policy.json", dict(snapshot_sha256="frozen", settings=settings))
        write(root / "choice.json", dict(winner="first", graph_sha256="graph", policy_sha256="policy",
                                         snapshot_sha256="frozen", run_sha256=digest(trial / "run.json")))
        write(root / "ranking.json", {})
        run.record["policy_sha256"] = digest(root / "policy.json")
        run.record["stages"]["graph"] = dict(ranking_sha256=digest(root / "ranking.json"))
        run.record["stages"]["train"] = dict(choice_sha256=digest(root / "choice.json"), compared=["first"],
                                            comparison_sha256=digest(root / "comparison.json"))
        run.save()

        def held(run, compiler, dest, flags):
            dest.mkdir()
            write(dest / "summary.json", dict(holdout=dict(launches=6, clocks=9, burst_energy_pj=55)))
            return dict(completed="holdout", graph_sha256="graph")

        with patch.object(explore.surf_snapshot, "check"), patch.object(explore, "child", side_effect=held) as child, \
                patch.object(run, "call", side_effect=lambda *a, capture: write(capture, comparison)):
            with self.assertRaisesRegex(ValueError, "holdout rejected"):
                explore.challenge(run, root, root / "reserved.hex")
            child.assert_called_once()
        self.assertFalse((root / "summary.json").exists())
        self.assertEqual(run.record["stages"]["holdout"]["energy"]["clocks"], 9)
        with self.assertRaisesRegex(ValueError, "boundary"):
            explore.check_comparison(comparison, dict(settings, registered=False))
        with self.assertRaisesRegex(ValueError, "energy limit"):
            explore.check_comparison(comparison, dict(settings, max_measured_pj=7))

    def test_ignore_only_unused_capture_limits_when_allocating_trials(self):
        # Changing even one rail, launch mapping or active tap must keep a trial.
        base = dict(output_invert=[False], outputs=[3], input_bits=[0, 0, 1])
        items = {
            "original": base,
            "inactive": dict(base, capture_lead=2),
            "inverted": dict(base, output_invert=[True]),
            "remapped": dict(base, input_bits=[0, 1, 1]),
            "earlier": dict(base, outputs=[2], capture_lead=1),
            "other_active_limit": dict(base, outputs=[2], capture_lead=2),
        }
        rows, costs = {}, {}
        for label, graph in items.items():
            key = graph_digest(graph)
            write(self.root / label, graph)
            rows[key] = dict(label=label, graph=self.root / label, graph_sha256=key)
            costs[key] = dict(active_capture_lead=int(graph["outputs"] == [2]))
        report = dict(ranking=list(rows), candidates=costs)
        chosen = explore.distinct_trials(report, rows)
        self.assertEqual([r["label"] for r in chosen], [k for k in items if k != "inactive"])
        skipped = rows[graph_digest(items["inactive"])]
        self.assertEqual(skipped["same_as"], "original")
        self.assertEqual(read(skipped["graph"]), items["inactive"])
        self.assertNotEqual(skipped["graph_sha256"], chosen[0]["graph_sha256"])
        write(skipped["graph"], base)
        with self.assertRaisesRegex(ValueError, "ranked graph changed"):
            explore.distinct_trials(report, rows)

    def test_unspent_budget_never_starts_an_extra_router(self):
        args = block.options(["--explore", "--example", "--stop-after", "route", "--route-seconds", "20"])
        run = Run(self.root, [])
        run.record["stages"]["vectors"] = dict(vectors_sha256="all")
        rows = [dict(label=k, graph_sha256=k, flags=[], area_um2=10, physical_cells=1200,
                     estimated_fj=40, boundary_area_um2=0) for k in ("one", "two")]

        def routed(run, root, folder, flags, **options):
            self.assertEqual(flags[flags.index("--timeout")+1], "20")
            self.assertEqual(flags[flags.index("--train")+1], self.root / "training.hex")
            self.assertNotIn("--holdout", flags)
            self.assertIn("--partition", flags)
            (folder / "layout").mkdir(parents=True)
            write(folder / "layout/execution.json", dict(openroad_seconds=19.8))
            design = dict(cell_area_um2=10, physical_cells=1200, occupied_um2={}, profile="folded")
            trial = dict(status="pass", completed="route", graph_sha256="one", design=design,
                         stages=dict(vectors=dict(vectors_sha256="all")))
            write(folder / "run.json", trial)
            return trial

        with patch.object(explore, "child", side_effect=routed) as solver:
            selected = explore.train(run, self.root, args, [], rows)
        self.assertEqual(selected.name, "one")
        self.assertEqual(solver.call_count, 1)
        self.assertEqual(run.record["stages"]["route"]["candidates"][1]["status"], "excluded")

    def test_no_challenge_after_changed_choice(self):
        run = Run(self.root, [])
        write(self.root / "policy.json", {})
        write(self.root / "choice.json", {})
        run.record["policy_sha256"] = digest(self.root / "policy.json")
        run.record["stages"]["train"] = dict(choice_sha256="changed")
        run.save()
        with patch.object(run, "call") as process, self.assertRaisesRegex(ValueError, "changed exploration"):
            explore.challenge(run, self.root, None)
        process.assert_not_called()
        self.assertFalse((self.root / "holdout.hex").exists())


if __name__ == "__main__":
    unittest.main()
