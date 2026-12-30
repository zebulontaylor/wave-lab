"""Exercise the compiler and replay two archived transients without starting a physical job."""

from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import surf_block as block
import surf_sampling as sampling
from surf_run import Run, digest, read, write


class Commands(unittest.TestCase):
    def test_grouped_linear_graph(self):
        source = block.EDA / "surfing/lower/alpha.sv"
        flags = ["--rtl", str(source), "--allow-bypass", "--mapper", "linear_grouped",
                 "--scheduler", "relay", "--stop-after", "graph"]
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            out = Path(tmp) / "alpha"
            self.assertEqual(block.main([*flags, "--out", str(out)]), 0)
            result = read(out / "mapping.json")
            self.assertIn("affine coefficients", result["proof"])
            self.assertTrue(any("groups_" in c["key"] for c in result["candidates"]))

    def test_registered_copy_is_opt_in_and_bound_to_policy(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            root = Path(tmp)
            rtl = root / "partial.sv"
            rtl.write_text("""
                module partial(input clk, input [2:0] a, output logic [1:0] y);
                    logic [2:0] q;
                    always_ff @(posedge clk) begin q <= a; y <= {^q, q[0]}; end
                endmodule
            """)
            args = ["--rtl", str(rtl), "--stop-after", "graph"]
            self.assertEqual(block.main([*args, "--out", str(root / "strict")]), 1)
            enabled = root / "allowed"
            self.assertEqual(block.main([*args, "--allow-bypass", "--out", str(enabled)]), 0)
            self.assertTrue(read(enabled / "policy.json")["settings"]["allow_bypass"])
            path = read(enabled / "mapping.json")["bypasses"]["y[0]"]
            self.assertEqual(path["launch"], "a[0]")
            self.assertTrue(path["relays"])
            self.assertNotEqual(digest(root / "strict/policy.json"), digest(enabled / "policy.json"))

    def test_weak_library_requires_compatible_cost_and_checks(self):
        flags = ["--example", "--weak", "--auto", "--registered"]
        self.assertEqual(block.options(flags).score, "cells")
        self.assertEqual(block.options([*flags, "--score", "energy"]).score, "energy")
        for extra in (["--tight"], ["--explore", "--score", "energy"], ["--score", "area"],
                      ["--score", "timing"], ["--stop-after", "screen"], ["--routed", "--assembly"]):
            with self.subTest(extra=extra), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                block.options([*flags, *extra])

    def test_registered_falling_edge_and_internal_pulse_guards(self):
        folder = block.PHYSICAL / "surfing/compile_io/evidence/routed-add8/holdout"
        report = read(folder / "results.json")
        self.assertTrue(report["annotation"]["coupled"])
        observed = sampling.clock_metrics(report)
        self.assertGreater(observed["max_clock_slew_ps"]["fall"], 0)
        self.assertEqual(observed["pulse_counts"]["gates"], report["quality"]["gates"]["expected_rises"])
        report["drivers"]["groups"]["capture"]["sinks"]["fall_slew_ps"] = [1e6]
        with self.assertRaisesRegex(ValueError, "fall time"):
            sampling.clock_metrics(report)
        report = read(folder / "results.json")
        report["quality"]["logic_inputs"]["observed_rises"] -= 1
        with self.assertRaisesRegex(ValueError, "internal pulses"):
            sampling.clock_metrics(report)

    def test_graph_only_and_policy_lock(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            root = Path(tmp)
            flags = ["--example", "--stop-after", "graph"]
            first = root / "first"
            self.assertEqual(block.main([*flags, "--out", str(first)]), 0)
            data = read(first / "run.json")
            self.assertEqual(data["design"]["outputs"], 8)
            self.assertEqual(data["stages"]["graph"]["miter_sha256"], digest(first / "logic/surf_miter.sv"))
            self.assertNotIn("--out", data["retry"])
            self.assertFalse((first / "training.hex").exists())
            self.assertEqual(block.main([*flags, "--out", str(first)]), 1)
            self.assertEqual(read(first / "run.json"), data)
            second = root / "second"
            self.assertEqual(block.main([*flags, "--expect-policy", data["policy_sha256"],
                                         "--optimize", "--out", str(second)]), 1)
            self.assertEqual(read(second / "run.json")["failed_stage"], "policy")

    def test_route_reuse_verifies_hardware(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            root = Path(tmp)
            run = Run(root, [])
            opts = block.options(["--example", "--route", tmp])
            with patch.object(run, "call", side_effect=subprocess.CalledProcessError(4, "verify")) as cmd:
                with self.assertRaises(subprocess.CalledProcessError):
                    block.layout(run, opts, root / "graph.json")
                self.assertIn("--check-hardware", cmd.call_args.args)
            self.assertEqual(read(root / "run.json")["failed_stage"], "route")

    def test_no_physical_run_after_failed_proof(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with patch.object(Run, "call", side_effect=subprocess.CalledProcessError(7, "proof")) as cmd:
                self.assertEqual(block.main(["--example", "--out", str(Path(tmp)/"trial")]), 7)
            self.assertEqual(cmd.call_count, 1)
            self.assertIn("surfing.lower", cmd.call_args.args)

    def test_reject_unfinished_training_before_opening_holdout(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            source = Path(tmp)
            write(source / "run.json", dict(status="running"))
            write(source / "policy.json", dict(settings={}))
            dest = source / "next"
            with patch.object(Run, "call") as cmd:
                result = block.main(["--from-training", tmp, "--holdout", "unavailable.hex", "--out", str(dest)])
            self.assertEqual(result, 1)
            self.assertEqual(read(dest / "run.json")["failed_stage"], "policy")
            self.assertEqual(read(source / "run.json"), dict(status="running"))
            self.assertFalse((dest / "holdout.hex").exists())
            cmd.assert_not_called()

    def test_registered_period_is_an_initial_trial_only_in_auto(self):
        flags = ["--example", "--registered"]
        self.assertIsNone(block.options([*flags, "--auto"]).period)
        self.assertEqual(block.options([*flags, "--period", "810"]).period, 810)
        self.assertEqual(block.options([*flags, "--auto", "--period", "240"]).period, 240)
        for invalid in (["--auto", "--period", "239", "--registered"],
                        ["--auto", "--period", "810"], ["--periods", "810", "--auto", "--registered"]):
            with self.subTest(invalid=invalid), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                block.options(["--example", *invalid])

    def test_registered_capture_summary(self):
        from surfing.compile_io import schedule

        archive = block.PHYSICAL / "surfing/compile_io/evidence/estimated-add8"
        plan = read(archive / "schedule.json")

        def words(trial):
            record = read(archive / trial["path"] / "results.json")
            return list(zip(record["source"]["words"], record["expected"], strict=True))[:record["useful"]]

        def select(graph, rows, work, **kw):
            self.assertTrue(kw["require_disjoint"])
            self.assertEqual(kw["period"], plan["trials"][0]["period_ps"])
            self.assertEqual(kw["max_trials"], 3)
            self.assertEqual(rows, training)
            self.assertFalse((work.parent / "holdout.hex").exists())
            shutil.copytree(archive, work)
            self.assertEqual(kw["holdout"](), challenge)
            return plan

        training = words(plan["trials"][-1])
        challenge = words(plan["holdout"])
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            run = Run(Path(tmp), [])
            args = block.options(["--example", "--auto", "--registered", "--period", "720"])
            run.record.update(design=dict(top="add8_wave"), graph_sha256=plan["holdout"]["graph_sha256"],
                              policy_sha256="unused")
            args.holdout = run.out / "fresh.hex"
            for name, rows in (("training.hex", training), ("fresh.hex", challenge)):
                (run.out / name).write_text("".join(f"{x:x} {y:x}\n" for x, y in rows))
            with patch.object(schedule, "select", side_effect=select):
                sampling.registered(run, args, run.out / "graph.json", {}, None, training)
            summary = read(run.out / "summary.json")
            self.assertEqual(summary["period_ps"], 730)
            self.assertEqual(summary["training"]["launches"], 6)
            self.assertEqual(summary["training"]["drain_clocks"], 3)
            self.assertEqual(summary["holdout"]["capture_margin_ps"]["setup"], 23.807)


class Qualification(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)
        self.args = block.options(["--example"])
        forecasts = block.LAB / "reports/surfing/training/predictions"
        self.plan = read(forecasts / "small_hd_wave_tt.json")
        self.audit = read(forecasts / "small_hd_wave_tt_audit.json")
        archive = block.PHYSICAL / "surfing/compile/evidence"
        self.reports = [read(archive / f"small_hd_wave_tt{suffix}.json") for suffix in ("", "_holdout")]
        self.rows = sampling.vectors(self.args.train)
        with redirect_stdout(io.StringIO()):
            self.run = Run(self.out, [])
        self.run.record.update(graph_sha256=self.plan["training"]["hardware"]["graph_sha256"],
                               design=dict(top="small_hd_wave"), policy_sha256="unused")
        self.calls = []

    def replay(self, cwd, *args, **options):
        self.assertIn("surfing.compile", args)
        dest = args[args.index("--out")+1]
        self.calls.append(dest.name)
        held = dest.name == "holdout"
        if held:
            plan = read(self.out / "plan.json")
            self.assertEqual(float(args[args.index("--read")+1]), plan["prediction"]["delay_ps"])
        else:
            self.assertNotIn("--read", args)
            self.assertFalse((self.out / "holdout.hex").exists())
        dest.mkdir()
        write(dest / "results.json", self.reports[int(held)])
        if held and self.reports[1]["errors"]:
            self.assertTrue(options["allow_rejection"])
            return 1
        return 0

    def evaluate(self):
        captures = [self.plan["training"], self.audit["challenge"]]
        with patch.object(self.run, "call", side_effect=self.replay), \
                patch.object(sampling.predict, "capture", side_effect=captures), redirect_stdout(io.StringIO()):
            sampling.qualify(self.run, self.args, self.out / "graph.json", {}, None, self.rows)

    def test_blind_holdout_and_metrics(self):
        # The challenge file only becomes available after the plan has been persisted.
        challenge = self.args.holdout
        self.args.holdout = self.out / "late.hex"
        freeze = sampling.predict.freeze

        def publish(path, data):
            freeze(path, data)
            if path.name == "plan.json":
                self.args.holdout.write_bytes(challenge.read_bytes())

        with patch.object(sampling.predict, "freeze", side_effect=publish):
            self.evaluate()
        self.assertEqual(read(self.out / "plan.json"), self.plan)
        self.assertEqual(read(self.out / "audit.json"), self.audit)
        summary = read(self.out / "summary.json")
        self.assertEqual(summary["release_code"], 103)
        self.assertEqual(summary["reserve_ps"], [261.75, 261.75])
        self.assertEqual(summary["holdout"]["full_overlap_pairs"], 0)

    def test_holdout_veto_does_not_retrain(self):
        self.reports[1]["common_q_bands_ps"] = [[1132.75, 1200]]
        with self.assertRaisesRegex(ValueError, "frozen read rejected"):
            self.evaluate()
        self.assertEqual(self.calls, ["training", "holdout"])
        self.assertFalse((self.out / "summary.json").exists())
        self.assertIsNone(read(self.out / "audit.json")["outcome"]["release_code"])

    def test_failed_pulse_still_writes_holdout_audit(self):
        self.reports[1].update(verdict="fail", errors={"driver": 1})
        with self.assertRaisesRegex(ValueError, "frozen read rejected"):
            self.evaluate()
        outcome = read(self.out / "audit.json")["outcome"]
        self.assertIsNone(outcome["release_code"])
        self.assertTrue(outcome["checks"][1]["match"])
        self.assertEqual(outcome["checks"][1]["failures"], ["driver"])
        self.assertFalse((self.out / "summary.json").exists())

    def test_nonmatching_bus_vetoes(self):
        k = self.plan["prediction"]["code"] - sampling.predict.GRID.start
        self.audit["challenge"]["q"][k][0] = "ff"
        with self.assertRaisesRegex(ValueError, "frozen read rejected"):
            self.evaluate()

    def test_disjoint_inputs(self):
        self.args.holdout = self.args.train
        with self.assertRaisesRegex(ValueError, "repeats"):
            self.evaluate()
        self.assertEqual(self.calls, ["training"])

    def test_malformed_training_stops_before_holdout(self):
        self.plan["training"]["q"] = [None] * len(self.plan["training"]["q"])
        with self.assertRaisesRegex(ValueError, "training rejected"):
            self.evaluate()
        self.assertEqual(self.calls, ["training"])

    def test_failed_electrical_check_even_with_correct_bits(self):
        self.reports[0].update(verdict="fail", errors={"driver": 1})
        with self.assertRaisesRegex(ValueError, "electrical"):
            self.evaluate()
        self.assertEqual(self.calls, ["training"])

    def test_rejects_another_read_delay(self):
        self.reports[1]["read_ps"] += 1
        with self.assertRaisesRegex(ValueError, "frozen read"):
            self.evaluate()

    def test_rejects_a_different_graph(self):
        self.audit["challenge"]["hardware"]["graph_sha256"] = "stale"
        with self.assertRaisesRegex(ValueError, "proved logic"):
            self.evaluate()


if __name__ == "__main__":
    unittest.main()
