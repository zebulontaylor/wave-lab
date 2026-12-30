"""Check the demo against saved evidence without launching tools or contacting CAE."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import demo


class DemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        results, cls.data = demo.audit(demo.HERE)
        cls.layouts = results["layouts"]
        cls.run_summary = demo.read(demo.HERE / "gates/csa2.json")
        cls.replay = demo.read(demo.REPLAY / "results/csa2.json")

    def report(self, layout, wave):
        return demo.timing_report(self.data["cut"], wave, self.layouts["cut"], layout)

    def test_saved_gate_cases(self):
        report = self.report(self.layouts["csa2"], self.data["csa2"])
        demo.check_gate(report, self.data["csa2"], self.run_summary)
        demo.check_replay(self.run_summary, self.replay)
        self.assertFalse(report["scenarios"][-1]["pulse"]["feasible"])
        self.assertEqual(report["points"]["tt_9000"]["cycles"], 1)

    def test_stale_trace_or_backend_counters(self):
        for field, value in (("trace_sha256", {}), ("captures", 99999), ("checked_vcs", False)):
            replay = deepcopy(self.replay)
            replay["cases"]["tt_3000"][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "tt_3000"):
                demo.check_replay(self.run_summary, replay)
        replay = deepcopy(self.replay)
        replay["cases"]["delay"]["cuda"]["transitions"] += 1
        with self.assertRaisesRegex(ValueError, "delay"):
            demo.check_replay(self.run_summary, replay)

    def test_slow_control_requires_a_different_launch(self):
        report = self.report(self.layouts["csa2"], self.data["csa2"])
        report["points"]["tt_9000"]["cycles"] = 2
        with self.assertRaisesRegex(ValueError, "tt_9000"):
            demo.check_gate(report, self.data["csa2"], self.run_summary)

    def test_pulse_floor_can_exclude_an_individual_point(self):
        layout = deepcopy(self.layouts["csa2"])
        layout["corners"]["ff_n40C_1v95"]["pulse"]["min_period_ps"] = 2001
        with self.assertRaisesRegex(ValueError, "ff_2000.*pulse"):
            self.report(layout, self.data["csa2"])

    def test_failed_internal_check_stops_demo(self):
        wave = deepcopy(self.data["csa2"])
        tt, = (c for c in wave["corners"] if c["name"].startswith("tt_"))
        tt["internal"][0]["guard_ps"] = 3001
        with self.assertRaisesRegex(ValueError, "tt_3000.*internal"):
            self.report(self.layouts["csa2"], wave)

    def test_failed_cae_run_never_uses_old_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            result = subprocess.CompletedProcess(["cae.sh"], 255, f"Local results in {out}\n")
            with patch("demo.subprocess.run", return_value=result), redirect_stdout(io.StringIO()):
                with self.assertRaises(subprocess.CalledProcessError) as error:
                    demo.cae(out, "wave-fixtures")
            self.assertEqual(error.exception.returncode, 255)
            self.assertFalse((out / "wave-fixtures").is_symlink())
