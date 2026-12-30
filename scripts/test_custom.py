"""Exercise the custom design flow without launching physical jobs or CAE."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

# The gate adapter also has a top-level module named custom.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import custom as driver


class CustomTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.out = Path(root.name)
        self.args = SimpleNamespace(sensor=self.out / "monitor", core_um=130, strategy="greedy",
                                    ss=11500, slack=850, rtl="example.sv", manifest="ports.json",
                                    vectors="words.txt")

    def test_rejected_table_is_saved_with_inferred_register_counts(self):
        name = "binary_dot_wave"
        base = self.out / "trials" / (self.out.name + "_original") / "route" / name
        base.mkdir(parents=True)
        report = dict(area_um2=805, delay_cells=0,
                      windows=dict(tt=dict(min_period_ps=2451, max_period_ps=605)))
        (base / "trial.json").write_text(json.dumps(report))
        table = dict(feasible=False, errors=["tt: timing"],
                     scenarios=dict(tt=dict(corner="tt", point=None, rejected_by="timing")))

        def simulate(command, **kwargs):
            if "calibration.autotune" in command:
                self.assertIn("--launch-aware", command)
                json.dump(table, kwargs["stdout"])
                return subprocess.CompletedProcess(command, 1)

        with patch.object(driver, "BUILD", self.out), patch.object(driver.subprocess, "run", side_effect=simulate) as run, \
                redirect_stdout(io.StringIO()):
            directory, data = driver.screen(self.args, self.out, name, (19, 4), self.args.sensor)
        command = run.call_args_list[0].args[0]
        start = command.index("--bits") + 1
        self.assertEqual(command[start:start+3], ["19", "4", "0"])
        self.assertEqual(data, table)
        self.assertEqual(driver.read(directory / "table.json"), table)

    def test_no_target_stops_before_planning_or_cae(self):
        self.args.ss = None
        with patch.object(driver, "screen", return_value=(self.out, {"feasible": False})) as screen, \
                patch.object(driver.subprocess, "run") as run, redirect_stdout(io.StringIO()):
            self.assertIsNone(driver.prepare(self.args, self.out, "example_wave", (6, 4)))
        self.assertEqual(screen.call_count, 1)
        self.assertEqual(run.call_count, 1)  # Sensor validation only.

    def test_estimate_uses_the_binding_floor_or_existing_preset(self):
        ss = dict(min_period_ps=11600, pulse_min_period_ps=2915, directional_min_period_ps=10338, point=None)
        table = dict(step_ps=100, scenarios={"ss": ss})
        self.assertEqual(driver.estimate_ss(table), 11600)
        ss["directional_min_period_ps"] = 11601
        self.assertEqual(driver.estimate_ss(table), 11700)
        ss["point"] = dict(period_ps=12400)
        self.assertEqual(driver.estimate_ss(table), 12400)

    def test_mixed_uses_grid_reserve_only_without_a_valid_preset_or_user_margin(self):
        ss = dict(min_period_ps=2400, pulse_min_period_ps=2300, directional_min_period_ps=2401, point=None)
        table = dict(step_ps=50, scenarios={"ss": ss})
        self.args.ss, self.args.strategy, self.args.slack = "auto", "mixed", None
        self.assertEqual(driver.repair_target(self.args, table), (2550, 50))
        for slack in (0, 25):
            self.args.slack = slack
            self.assertEqual(driver.repair_target(self.args, table), (2450, slack))
        self.args.slack = None
        ss["point"] = dict(period_ps=2750)
        self.assertEqual(driver.repair_target(self.args, table), (2750, 0))
        self.args.ss = 2600
        self.assertEqual(driver.repair_target(self.args, table), (2600, 0))

    def test_greedy_auto_does_not_apply_a_mixed_pulse_margin(self):
        ss = dict(min_period_ps=11600, pulse_min_period_ps=2915, directional_min_period_ps=10338, point=None)
        table = dict(step_ps=100, scenarios={"ss": ss})
        self.args.ss = "auto"
        self.assertEqual(driver.repair_target(self.args, table), (11600, 850))
        self.args.slack = None
        self.assertEqual(driver.repair_target(self.args, table), (11600, 0))

    def test_one_repair_and_no_table_on_second_rejection(self):
        rejected = (self.out / "original", {"feasible": False})
        with patch.object(driver, "screen", return_value=rejected) as screen, \
                patch.object(driver.subprocess, "run") as run, redirect_stdout(io.StringIO()):
            run.return_value = subprocess.CompletedProcess([], 0, b"{}", b"")
            self.assertIsNone(driver.prepare(self.args, self.out, "example_wave", (6, 4)))
        self.assertEqual(screen.call_count, 2)
        self.assertEqual(screen.call_args.args[-1], self.out / "plan.json")
        command = run.call_args.args[0]
        self.assertIn("balance", command)
        self.assertEqual(command[command.index("--ss") + 1], "11500")
        self.assertFalse((self.out / "table.json").is_symlink())

    def test_valid_original_skips_requested_repair(self):
        accepted = (self.out / "original", {"feasible": True})
        with patch.object(driver, "screen", return_value=accepted) as screen, patch.object(driver.subprocess, "run") as run, \
                patch.object(driver, "check_clock_periods") as clocks:
            gate = driver.prepare(self.args, self.out, "example_wave", (6, 4))
        clocks.assert_called_once()
        self.assertEqual(screen.call_count, 1)
        self.assertFalse(any("balance" in call.args[0] for call in run.call_args_list))
        self.assertEqual(gate.name, self.out.name)
        self.assertEqual((self.out / "table.json").resolve(), self.out / "original/table.json")

    def test_planner_failure_keeps_diagnostics_without_a_second_route(self):
        rejected = (self.out / "original", {"feasible": False})
        with patch.object(driver, "screen", return_value=rejected) as screen, \
                patch.object(driver.subprocess, "run") as run, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run.return_value = subprocess.CompletedProcess(["balance"], 2, b"", b"no solution")
            with self.assertRaises(subprocess.CalledProcessError) as failure:
                driver.prepare(self.args, self.out, "example_wave", (6, 4))
        self.assertEqual(failure.exception.returncode, 2)
        self.assertEqual(screen.call_count, 1)
        self.assertEqual((self.out / "planner.log").read_text(), "no solution")
        self.assertFalse((self.out / "estimate.json").exists())
