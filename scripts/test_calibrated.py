"""Exercise the calibrated run's selection and acceptance checks without EDA tools."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import calibrated as cal


class CalibratedTest(unittest.TestCase):
    def test_recipe_extracts_assumptions_only(self):
        with tempfile.TemporaryDirectory() as root, patch.object(cal, "ARCHIVE", Path(root)):
            plan = cal.ARCHIVE / "plans/repaired.json"
            plan.parent.mkdir()
            plan.write_text("{}")
            layout = dict(top="tiledcsa_wave", bits=[64, 40, 0], core_um=260, tile_map=None,
                          sha256={"plan.json": cal.autotune.digest(plan)})
            spec = dict(selected="repaired", layouts={"repaired": layout})
            table = cal.ARCHIVE / "repaired/table.json"
            table.parent.mkdir()
            clock = dict(step_ps=100, jitter_ps=5, drift_ppm=1000)
            table.write_text(json.dumps(dict(clock, entries=[dict(period_ps=1234)])))
            layout["table"] = cal.autotune.digest(table)
            (cal.ARCHIVE / "results.json").write_text(json.dumps(spec))
            self.assertEqual(cal.recipe(None), ("repaired", layout, clock))
            with self.assertRaisesRegex(ValueError, "Unknown"):
                cal.recipe("../other")
            plan.write_text('{"modified": true}')
            with self.assertRaisesRegex(ValueError, "plan changed"):
                cal.recipe("repaired")
            table.write_text("{}")
            with self.assertRaisesRegex(ValueError, "table changed"):
                cal.recipe("repaired")

    def test_ocv_requires_the_matching_archive(self):
        with tempfile.TemporaryDirectory() as root, patch.object(cal, "ARCHIVE", Path(root)):
            plan = cal.ARCHIVE / "plans/tile.json"
            plan.parent.mkdir()
            plan.write_text("{}")
            table = cal.ARCHIVE / "tile/ocv/table.json"
            table.parent.mkdir(parents=True)
            clock = dict(step_ps=100, jitter_ps=5, drift_ppm=1000, ocv_ppm=50000)
            table.write_text(json.dumps(dict(clock, entries=[dict(period_ps=12400)])))
            layout = dict(top="tiledcompact_wave", bits=[64, 40, 0], tile_map=None,
                          sha256={"plan.json": cal.autotune.digest(plan)},
                          ocv=dict(ocv_ppm=50000, table=cal.autotune.digest(table)))
            spec = dict(selected="tile", layouts={"tile": layout})
            (cal.ARCHIVE / "results.json").write_text(json.dumps(spec))
            self.assertEqual(cal.recipe(None, 50000), ("tile", layout, clock))
            with self.assertRaisesRegex(ValueError, "no archived OCV"):
                cal.recipe("tile", 40000)
            with self.assertRaisesRegex(ValueError, "no calibrated clock table"):
                cal.recipe("tile")
            table.write_text("{}")
            with self.assertRaisesRegex(ValueError, "table changed"):
                cal.recipe("tile", 50000)

    def test_variation_uses_measured_nominal_periods_in_cli_order(self):
        entries = [dict(tag=tag, period_ps=period) for tag, period in
                   (("ss", 12300), ("tt", 3200), ("ff", 2000))]
        table = dict(feasible=True, errors=[], entries=entries)
        clock = dict(step_ps=100, jitter_ps=5, drift_ppm=1000)
        with tempfile.TemporaryDirectory() as root, patch("calibrated.subprocess.run") as run, \
                patch("calibrated.autotune.generate", return_value=table) as generate:
            preflight = Path(root)
            cal.extract_bounds("route", preflight, "sensor", dict(clock, ocv_ppm=50000))
            generate.assert_called_once_with("route", preflight, "sensor", **clock)
            cmd = run.call_args.args[0]
            first = cmd.index("--periods") + 1
            self.assertEqual(cmd[first:first + 3], ["3200", "2000", "12300"])
            self.assertTrue(run.call_args.kwargs["check"])
            self.assertEqual(Path(run.call_args.kwargs["stdout"].name), preflight / "bounds.json")

    def test_ocv_flag_sets_budget_only_on_new_runs(self):
        args = ["calibrated.py", "--ocv-ppm", "50000"]
        with patch("sys.argv", args), patch("calibrated.recipe", side_effect=ValueError("stop")) as recipe, \
                redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                cal.main()
            recipe.assert_called_once_with(None, 50000)
            args.extend(["--resume", "."])
            with self.assertRaises(SystemExit):
                cal.main()
            self.assertEqual(recipe.call_count, 1)

    def test_kernel_replication_is_explicit(self):
        layout = dict(top="tiledcsa_wave", core_um=260, tile_map=None)
        command = cal.tile_command("test", layout, Path("edits.json"))
        self.assertNotIn("--tile-map", command)
        layout["tile_map"] = {"kernel": "dot4csa_wave"}
        clone = cal.tile_command("test", layout, Path("edits.json"))
        self.assertEqual(clone[:-2], command)
        self.assertEqual(clone[-2], "--tile-map")
        self.assertEqual(clone[-1], cal.BUILD / "trials/test_kernel/dot4csa_wave")
        layout["launch_clock_stages"] = 2
        skew = cal.tile_command("test", layout, Path("edits.json"))
        self.assertEqual(skew, clone + ["--launch-clock-stages", "2"])

    def test_compact_layout_uses_its_own_mapping_and_rtl(self):
        layout = dict(top="tiledcompact_wave", core_um=250, tile_map={"kernel": "dot4compact_wave"})
        cmd = cal.tile_command("test", layout, Path("plan.json"))
        self.assertEqual(cmd[cmd.index("--core-um") + 1], "250")
        self.assertEqual(cmd[cmd.index("--rtl") + 1], cal.ARRAY / "rtl/tiledcompact.sv")
        self.assertEqual(cmd[cmd.index("--extra-rtl") + 1], cal.ARRAY / "rtl/dot4compact.sv")
        self.assertEqual(cmd[-1], cal.BUILD / "trials/test_kernel/dot4compact_wave")

    def test_three_complete_streams(self):
        table = dict(feasible=True, entries=[])
        checks = {}
        replay = dict(passed=True, cases={})
        for tag, taps, code, period in (("tt", 1, 2, 4800), ("ff", 3, 1, 3100), ("ss", 0, 3, 18200)):
            reading = dict(clk_code=code, period_ps=period)
            table["entries"].append(dict(tag=tag, lo=taps, **reading))
            reading["samples"] = [dict(normalized=taps)]
            reading["first_source_fs"] = 1000
            checks[tag] = dict(calibration=reading, words=10000, pins=dict.fromkeys(range(40)), passed=True)
            replay["cases"][tag] = dict(period_ps=period, captures=400000, passed=True, checked_vcs=True,
                                        first_source_fs=1000, latency=2, launch_clocks_checked=64)
        with redirect_stdout(io.StringIO()):
            cal.summarize(table, checks, replay)
            checks["ss"]["calibration"]["clk_code"] = 2
            with self.assertRaisesRegex(ValueError, "ss: incomplete"):
                cal.summarize(table, checks, replay)
            del checks["ss"]
            with self.assertRaisesRegex(ValueError, "Missing"):
                cal.summarize(table, checks, replay)

    def test_interrupted_run_preserves_launcher_status(self):
        with redirect_stderr(io.StringIO()), patch("sys.argv", ["calibrated.py", "--resume", "."]), \
                patch("calibrated.subprocess.run"), \
                patch("calibrated.validate", side_effect=subprocess.CalledProcessError(255, "cae.sh")):
            self.assertEqual(cal.main(), 255)

    def test_area_includes_delays_only_once_and_rejects_stale_controller(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            out = Path(tmp)
            (out / "gate").mkdir()
            rtl = out / "gate/controller.sv"
            rtl.write_text("module top; endmodule")
            clock = {name: dict(area_um2=area, rtl_sha256=cal.autotune.digest(rtl))
                     for name, area in (("wave_clock", 30), ("wave_clock_bridge", 5))}
            data = [dict(area_um2=100, delay_cells=3, delay_area_um2=20), dict(area_um2=10),
                    dict(layouts=dict(tiled_pipe=dict(routed_area_um2=120)))]
            saved = dict(compact_cut15=dict(routed_area_um2=110))
            with patch("calibrated.read", side_effect=data):
                cal.report_area(out, out, clock, saved)
            report = cal.read(out / "area.json")
            self.assertEqual(report["total_excluding_source_um2"], 145)
            self.assertEqual(report["registered_tiles_um2"], {"tiled_pipe": 120, "tiledcompact_pipe": 110})
            rtl.write_text("module updated; endmodule")
            with patch("calibrated.read", side_effect=data), self.assertRaisesRegex(ValueError, "stale"):
                cal.report_area(out, out, clock, saved)
