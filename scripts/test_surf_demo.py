"""Check the quick surfing run without starting ngspice or compiling the replay."""

from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import surf_demo as demo


class SurfDemoTest(unittest.TestCase):
    def test_requires_a_complete_matching_decode(self):
        result = dict(corner="tt", launches=16, period_ps=1000, passed=True)
        decoded = dict(operation="add2", corner="tt", launches=16, period_ps=1000)
        self.assertEqual(demo.confirm(result, decoded, 16), decoded)
        for field, value in (("passed", False), ("corner", "ff"), ("launches", 15), ("period_ps", 999)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                demo.confirm({**result, field: value}, decoded, 16)
        with self.assertRaises(ValueError):
            demo.confirm(result, decoded, 17)

    def test_each_run_writes_separate_results(self):
        row = dict(launches=16, width=3, period_ps=1000, peak_inflight=1)
        with tempfile.TemporaryDirectory() as tmp, patch.object(demo, "LAB", Path(tmp)), \
                patch("surf_demo.shutil.which", return_value="tool"), \
                patch("surf_demo.adder", return_value=row) as measure, \
                patch("surf_demo.tile", return_value=dict(row, width=40)), redirect_stdout(io.StringIO()):
            self.assertEqual(demo.main(), 0)
            self.assertEqual(demo.main(), 0)
            runs = {call.args[0].parent for call in measure.call_args_list}
            self.assertEqual(len(runs), 2)
            for path in runs:
                self.assertEqual(demo.read(path / "summary.json")["add2"], row)

    def test_replay_matches_every_saved_measurement(self):
        measured = dict(passed=False, launches=demo.LAUNCHES, first_error=dict(launch=162),
                        margins_ps=dict(overlap=-34.5), observed_sha256="abcd")
        saved = dict(measured, witnesses=[{}])
        demo.compare_run(dict(measured, pack_ms=1, solve_ms=2), saved, False)
        for change in (dict(passed=True), dict(launches=16), dict(first_error=dict(launch=163)),
                       dict(margins_ps=dict(overlap=-35)), dict(observed_sha256="modified")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                demo.compare_run(dict(measured, **change), saved, False)

    def test_fitted_control_requires_the_recorded_failure_exit_code(self):
        case = dict(name="tile", corner="tt", assist=True, passed=False)
        with tempfile.TemporaryDirectory() as tmp, patch("surf_demo.subprocess.run") as run, \
                patch("surf_demo.read", return_value={"cases": [case]}), redirect_stdout(io.StringIO()):
            for status, error in ((0, ValueError), (2, subprocess.CalledProcessError)):
                with self.subTest(status=status), self.assertRaises(error):
                    run.return_value = subprocess.CompletedProcess(["solver"], status)
                    demo.replay_tile(Path(tmp), "fitted")
            self.assertEqual(run.call_args.kwargs["env"]["SURFING_NATIVE_DIR"], tmp)

    def test_taper_changes_the_timing_chain_and_keeps_the_fitted_cells(self):
        case = dict(name="tile", corner="tt", assist=True, passed=True)
        with tempfile.TemporaryDirectory() as tmp, patch("surf_demo.subprocess.run") as run, \
                patch("surf_demo.read", side_effect=[{"cases": [case]}, case]), redirect_stdout(io.StringIO()):
            run.return_value = subprocess.CompletedProcess(["solver"], 0)
            self.assertEqual(demo.replay_tile(Path(tmp), "tapered"), case)
            command = run.call_args.args[0]
            self.assertEqual(command[command.index("--profile") + 1], "tapered")
            self.assertEqual(command[command.index("--cells") + 1], demo.PHYSICAL / "surfing/fitted/tt.json")
            self.assertEqual(command[command.index("--timing") + 1], demo.PHYSICAL / "surfing/pulses/sizing.json")

    def test_failed_transient_preserves_exit_code_and_stops_replay(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(demo, "LAB", Path(tmp)), \
                patch.object(demo, "PHYSICAL", Path(tmp)), patch("surf_demo.shutil.which", return_value="tool"), \
                patch("surf_demo.subprocess.run", side_effect=subprocess.CalledProcessError(4, "ngspice")), \
                patch("surf_demo.tile") as replay, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(demo.main(), 4)
            replay.assert_not_called()
            self.assertEqual(list(Path(tmp).rglob("summary.json")), [])
