"""Exercise search policy and failure handling without invoking OpenROAD or CAE."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import waveflow as flow


def candidate(label, mode, periods, area):
    return dict(layout=label, mode=mode, feasible=all(periods), area_um2=area,
                periods_ps=dict(zip(flow.TAGS, periods)), margin_fs=dict.fromkeys(flow.TAGS, 1000))


class Waveflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.fast = candidate("round1", "integrated", [1000, 800, 3000], 1300)
        self.small = candidate("auto", "fixed", [1100, 900, 3200], 1000)

    def test_whole_layout_objectives(self):
        rows = [self.fast, self.small, candidate("round2", "fixed", [900, 600, None], 800)]
        self.assertIs(flow.best(rows, "throughput"), self.fast)
        self.assertIs(flow.best(rows, "area"), self.small)
        self.assertIs(flow.best(rows, "efficiency"), self.small)
        self.assertIs(flow.best(rows, "throughput", "fixed"), self.small)
        self.assertIsNone(flow.best(rows[-1:], "throughput"))

    def test_no_promotion_from_estimate_or_benchmark(self):
        flow.dump(self.out / "inputs.json", dict(top="test_wave"))
        rows = [dict(self.fast, mode="programmable"), dict(self.small, layout="baseline")]
        options = flow.argparse.Namespace(step_ps=100, margin_ps=0, objective="throughput")
        with redirect_stdout(StringIO()):
            report = flow.finalize(self.out, rows, [], options)
        self.assertIsNone(report["selected"])
        self.assertFalse((self.out / "selected").exists())

    def test_unusable_external_window(self):
        for cycles, first, last in [(5, 1, 2), (3, 1, 1)]:
            window = dict(drain_cycles=cycles, sample_after_ps=first, sample_before_ps=last,
                          input_after_ps=-1, input_before_ps=10)
            with patch("strobe.integrate.drain.bounds", return_value=window):
                row = flow.check_interface(self.out, dict(top="test_wave"), dict(self.fast, errors=[]))
            self.assertFalse(row["feasible"])

    def prepare(self):
        for row in [self.small, self.fast]:
            stage = self.out / row["layout"]
            folder = stage / ("joint" if row is self.fast else "trial") / "route/test_wave"
            folder.mkdir(parents=True)
            (folder / "routed.v").write_text(row["layout"])
            row["routed_sha256"] = flow.digest(folder / "routed.v")
            flow.dump(flow.settings_path(stage, row["mode"]), dict(integrated=row is self.fast))
        selected = self.out / "selected"
        selected.mkdir()
        (selected / "route").symlink_to(self.out / "round1/joint/route/test_wave")
        shutil.copy(self.out / "round1/joint/integrated.json", selected / "settings.json")
        return dict(top="test_wave", verified=False, objective="throughput", selected=self.fast,
                    rows=[self.fast, self.small, dict(self.fast, mode="programmable")])

    def test_width_screen_includes_search_and_checks_corner_coverage(self):
        report = self.prepare()
        point = dict(period_ps=1000, code=2)
        settings = dict(integrated=True, sha256={"routed.v": self.fast["routed_sha256"]},
                        scenarios=dict(tt=dict(point=point)))
        flow.dump(self.out / "round1/joint/integrated.json", settings)
        flow.dump(self.out / "selected/settings.json", settings)

        def simulate(cmd, log, **kw):
            self.assertIn("--explore", cmd)
            wide = dict(from_hex="cafe", to_hex="aaaa", width_fs=80)
            early = dict(from_hex="cdfd", to_hex="beef", width_fs=50)
            widths = dict(observed_width_fs=80, pooled_width_fs=90, witnesses=[wide],
                          earliest=early, latest=wide)
            continuous = dict(period_fs=1000000, capture_cycles=2, captures=10000, sample_errors=0)
            flow.dump(cmd[-1], dict(corners=dict(tt=dict(search=widths, bound_width_fs=100,
                                                        words=10000, code=2, receivers=["pin"],
                                                        continuous=continuous))))

        with patch.object(flow, "run", side_effect=simulate), redirect_stdout(StringIO()):
            flow.simulate_width(self.out, report, ["tt"])
            self.assertEqual(self.fast["width"]["corners"]["tt"]["observed_width_fs"], 80)
            self.assertFalse(report["verified"])
            with self.assertRaisesRegex(ValueError, "wrong corners"):
                flow.simulate_width(self.out, report, ["tt", "ff"])
        self.assertTrue((self.out / "selected/wave_width.json").exists())
        pairs = (self.out / "selected/spice_pairs.csv").read_text().splitlines()
        self.assertEqual(len(pairs), 3)
        self.assertIn("width 1, latest", pairs[1])
        self.assertIn("earliest,cdfd,beef", pairs[2])

    def test_infrastructure_error_preserves_exit(self):
        report = self.prepare()
        with patch.object(flow, "verify", side_effect=subprocess.CalledProcessError(255, ["ssh"])):
            with self.assertRaises(subprocess.CalledProcessError) as err:
                flow.validate(self.out, report)
        self.assertEqual(err.exception.returncode, 255)
        self.assertFalse(report["verified"])
        self.assertNotIn("rejected", report)

    def test_failed_simulation_kept_before_fallback(self):
        report = self.prepare()
        sha = flow.digest(self.out / "selected/settings.json")
        flow.dump(self.out / "round1/integrated_vcs.json",
                  dict(passed=False, exit_code=3, settings=dict(integrated_sha256=sha),
                       cases=dict(ss_3000=dict(passed=False, first_bad_launch=dict(index=189)))))
        with patch.object(flow, "retune", return_value=None), redirect_stdout(StringIO()), \
                patch.object(flow, "verify", return_value=dict(verified=True)) as verify:
            flow.validate(self.out, report)
        verify.assert_called_once_with(self.out, self.small)
        self.assertIs(report["selected"], self.small)
        self.assertTrue(report["verified"])
        self.assertEqual(report["rejected"][0]["exit_code"], 3)
        self.assertTrue((self.out / "rejected_1/settings.json").exists())

    def test_local_failure_rechecks_fallback_before_cae(self):
        report = self.prepare()
        report.update(width_corners=["ss"], explore=4)
        shutil.move(self.out / "selected", self.out / "prepared")

        def publish(out, state):
            (out / "selected").mkdir()
            flow.dump(out / "selected/wave_width.json", dict(layout=state["selected"]["layout"]))
            state["selected"]["width"] = dict(result="selected/wave_width.json")

        bad = {"ss": dict(launch_id=189, pin="_72_/D")}
        with patch.object(flow, "publish", side_effect=publish), redirect_stdout(StringIO()), \
                patch.object(flow, "retune", return_value=None), \
                patch.object(flow, "simulate_width", side_effect=[bad, {}]) as simulate:
            flow.publish_screened(self.out, report)
        self.assertEqual(simulate.call_count, 2)
        self.assertFalse(report["verified"])
        self.assertIs(report["selected"], self.small)
        failure = report["rejected"][0]
        self.assertEqual(failure["source"], "CPU")
        self.assertEqual(flow.read(self.out / failure["result"])["layout"], "round1")

    def test_changed_selection_stops_before_gate_run(self):
        report = self.prepare()
        (self.out / "selected/settings.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            flow.validate(self.out, report)

    def test_cli_errors_before_routing(self):
        for args in (["--rtl", "example.sv", "--manifest", "test.json"], ["--benchmark", "--step-ps", "3"],
                     ["--verify", "path", "--check-only"], ["--rtl", "design.sv", "--replay"]):
            with patch.object(sys, "argv", ["waveflow", *args]), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as err:
                    flow.main()
                self.assertEqual(err.exception.code, 2)

    def test_tt_prefers_fastest_complete_layout(self):
        fast_tt = candidate("tt", "integrated", [990, 1100, 3900], 1900)
        faster_incomplete = candidate("miss", "fixed", [950, 810, None], 1300)
        rows = [self.fast, fast_tt, faster_incomplete]
        self.assertIs(flow.best(rows, "throughput"), self.fast)
        self.assertIs(flow.best(rows, "tt"), fast_tt)

    def test_variation_defaults_and_overrides(self):
        for args, expected in [
                ([], (0, 0, 100, "throughput")),
                (["--robust"], (50000, 25, 10, "tt")),
                (["--ocv-ppm", "20000", "--margin-ps", "40", "--step-ps", "100"],
                 (20000, 40, 100, "tt"))]:
            with patch.object(sys, "argv", ["waveflow", "--rtl", "dot.sv", *args]), \
                    patch.object(flow, "tools"), patch.object(flow, "run"), \
                    patch.object(flow.tempfile, "mkdtemp", return_value=str(self.out)), \
                    patch.object(flow, "design", return_value=True) as design, redirect_stdout(StringIO()):
                self.assertEqual(flow.main(), 0)
                opts = design.call_args.args[-1]
                self.assertEqual((opts.ocv_ppm, opts.margin_ps, opts.step_ps, opts.objective), expected)

    def test_robust_selected_needs_matching_budget(self):
        report = self.prepare()
        report.update(ocv_ppm=50000, step_ps=10, margin_ps=25)
        self.fast.update(tuning="integrated_ocv", margin_fs=dict.fromkeys(flow.TAGS, 25000))
        settings = self.out / "round1/joint/integrated_ocv.json"
        flow.dump(settings, dict(ocv_ppm=0, step_ps=10, margin_ps=25))
        with self.assertRaisesRegex(ValueError, "ocv_ppm"):
            flow.check_stress(self.out, report)
        point = dict(margin_fs=25000, margins_fs=dict(setup=26000, hold=25000))
        flow.dump(settings, dict(ocv_ppm=50000, step_ps=10, margin_ps=25, skew_ps=20,
                                 sample_at_edge=True, feasible=True,
                                 scenarios={tag: dict(point=point) for tag in flow.TAGS}))
        self.assertEqual(flow.check_stress(self.out, report)[1], settings)
        self.fast["margin_fs"]["ss"] -= 1
        with self.assertRaisesRegex(ValueError, "reserve"):
            flow.check_stress(self.out, report)

    def test_stress_reranks_even_with_width_disabled(self):
        report = self.prepare()
        report.update(ocv_ppm=50000, width_corners=[])
        shutil.move(self.out / "selected", self.out / "prepared")

        def publish(out, state):
            (out / "selected").mkdir()
            flow.dump(out / "selected/stress.json", dict(layout=state["selected"]["layout"]))
            state["selected"]["stress"] = dict(result="selected/stress.json")

        bad = {"ss": ["strobe_hold"]}
        with patch.object(flow, "publish", side_effect=publish), redirect_stdout(StringIO()), \
                patch.object(flow, "retune", return_value=None), \
                patch.object(flow, "simulate_stress", side_effect=[bad, {}]) as replay:
            flow.publish_screened(self.out, report)
        self.assertEqual(replay.call_count, 2)
        self.assertIs(report["selected"], self.small)
        self.assertEqual(report["rejected"][0]["source"], "stress")
        self.assertEqual(self.fast["stress"]["result"], "rejected_1/stress.json")
