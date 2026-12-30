"""Exercise CAE staging without contacting a login server."""

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from vcs import (BASELINE, CORNERS, FEC, check_annotation, closedloop_cases, gate_cases, gate_run,
                 generic_sources, main, pvt_cases, pvt_schedule, run, run_gates, run_int8_gate, stage_vectors)


class Ws4Test(unittest.TestCase):
    def test_m2_fast(self):
        with tempfile.TemporaryDirectory() as root, \
                patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                patch("sys.argv", ["vcs.py", "wave-m2-fast"]), \
                patch("vcs.run") as runner, redirect_stdout(io.StringIO()):
            version = f"Compiler version = VCS {BASELINE}"
            runner.side_effect = [version, "", "PASS ws4_m2_fast_tb cycles=13421 outputs=4004"]
            main()
            self.assertIn("+define+WS4_M2_FAST", runner.call_args_list[1].args)
            runner.side_effect = [version, "", "PASS ws4_m2_fast_tb cycles=13420 outputs=4003"]
            with self.assertRaisesRegex(SystemExit, "Missing PASS ws4_m2_fast_tb"):
                main()

    def test_group_and_dot_latency(self):
        for variant, group, cycles in (("group1", 1, 7), ("group2", 2, 3), ("group4", 4, 1),
                                       ("pipe1", 0, 1), ("pipe2", 0, 2), ("pipe4", 0, 4)):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as root, \
                    patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                    patch("sys.argv", ["vcs.py", "wave-ws4", variant]), \
                    patch("vcs.run") as runner, redirect_stdout(io.StringIO()):
                version = f"Compiler version = VCS {BASELINE}"
                runner.side_effect = [version, "", "PASS ws4_tb cycles=12000 outputs=4004"]
                main()
                args = runner.call_args_list[1].args
                self.assertIn(f"+define+WS4_DOT_CYCLES={cycles}", args)
                self.assertIn(f"+define+WS4_PE_GROUP={group}", args)
                runner.side_effect = [version, "", "PASS ws4_tb cycles=12000 outputs=4000"]
                with self.assertRaisesRegex(SystemExit, "Missing PASS ws4_tb"):
                    main()


class Int8Test(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.version = f"Compiler version = VCS {BASELINE}"

    def test_array_compiles_region_before_rtl(self):
        for project, region in (("wave-int8", "rtl/int8/int8_mul.sv"),
                                ("wave-int8-mapped", "build/int8/region.sv"),
                                ("wave-int8-sliced", "rtl/int8/int8_mul.sv"),
                                ("wave-int8-sliced-mapped", "build/int8/region.sv"),
                                ("wave-int8-fast", "rtl/int8/int8_mul.sv"),
                                ("wave-int8-fast-mapped", "build/int8/region.sv")):
            sliced = "-sliced" in project
            fast = "-fast" in project
            top = "int8_fast_tb" if fast else "int8_tb"
            files = []
            if sliced:
                files.append("rtl/int8/int8_sliced.sv")
            if fast:
                files.append("rtl/int8/int8_fast.sv")
            files.extend([region, "rtl/int8/int8_array.sv", f"tb/{top}.sv"])
            script = Path(__file__).with_name("vcs.py")
            staged = subprocess.check_output(["python3", script, project, "--sources"], text=True)
            self.assertEqual(staged.splitlines(), files)
            with patch("vcs.__file__", str(self.root / "scripts/vcs.py")), \
                    patch("sys.argv", ["vcs.py", project]), patch("vcs.run") as runner, \
                    redirect_stdout(io.StringIO()):
                cycles, matrices = (12619, 1190) if fast else (272180 if sliced else 272166, 1186)
                marker = f"PASS {top} cycles={cycles} matrices={matrices}"
                runner.side_effect = [self.version, "", marker]
                main()
                args = runner.call_args_list[1].args
                self.assertEqual([arg for arg in args if str(arg).endswith(".sv")],
                                 [str(self.root / path) for path in files])
                self.assertIn("-timescale=1ps/1ps", args)
                self.assertEqual(args[args.index("-top") + 1], top)
                runner.side_effect = [self.version, "", f"PASS {top} cycles={cycles} matrices=0"]
                with self.assertRaisesRegex(SystemExit, f"Missing PASS {top}"):
                    main()
                if sliced or fast:
                    runner.side_effect = [self.version, "", f"PASS {top} cycles=272166 matrices=1186"]
                    with self.assertRaisesRegex(SystemExit, f"Missing PASS {top}"):
                        main()

    def test_power_staging_checks_all_inputs(self):
        trial = self.root / "wave-physical/build/gate/int8"
        trial.mkdir(parents=True)
        names = ["cells.v", "routed.v", "power_tb.sv", "vectors.hex", "power.sdf"]
        for name in names:
            (trial / name).write_text(name)
        hashes = {name: sha256((trial / name).read_bytes()).hexdigest() for name in names}
        (trial / "manifest.json").write_text(json.dumps({"sha256": hashes}))
        output = io.StringIO()
        with patch("vcs.__file__", str(self.root / "wave-lab/scripts/vcs.py")), \
                patch("sys.argv", ["vcs.py", "wave-int8-gate", "int8", "--sources"]), \
                redirect_stdout(output), redirect_stderr(io.StringIO()):
            main()
            self.assertEqual(output.getvalue().splitlines(),
                             ["build/gate/int8/" + name for name in [*names, "manifest.json"]])
            for name in names:
                (trial / name).write_text("changed")
                with self.assertRaises(SystemExit):
                    main()
                (trial / name).write_text(name)
            (trial / "vectors.hex").unlink()
            (trial / "vectors.hex").symlink_to(trial / "cells.v")
            with self.assertRaises(SystemExit):
                main()

    def test_power_requires_clean_annotation_and_both_logs(self):
        trial = self.root / "build/gate/int8"
        trial.mkdir(parents=True)
        (trial / "vectors.hex").write_text("12ab\n")
        folder = self.root / "build/vcs"
        folder.mkdir()
        log = ('SDF file: "../gate/int8/power.sdf"\nAnnotation scope: power_tb.dut\n'
               'MTM selection: "MAXIMUM"\nTotal errors: 0\nTotal warnings: 0\n')
        passed = "PASS power_tb period_ps=4000 checked=66"
        with patch("vcs.run") as runner, redirect_stdout(io.StringIO()):
            for name in ("results.log", "power.log"):
                (folder / name).write_text("data")
            runner.side_effect = [log, passed]
            run_int8_gate(folder, ["vcs"], trial)
            self.assertIn("+maxdelays", runner.call_args_list[0].args)
            self.assertEqual((folder / "vectors.hex").read_text(), "12ab\n")
            runner.side_effect = [log.replace("power_tb.dut", "power_tb")]
            with self.assertRaisesRegex(ValueError, "annotation scope"):
                run_int8_gate(folder, ["vcs"], trial)
            runner.side_effect = [log, passed + "\nTiming violation"]
            with self.assertRaisesRegex(ValueError, "simulation.log"):
                run_int8_gate(folder, ["vcs"], trial)
            (folder / "power.log").write_text("")
            runner.side_effect = [log, passed]
            with self.assertRaisesRegex(ValueError, "power.log"):
                run_int8_gate(folder, ["vcs"], trial)


class GenericTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.trial = "run.ABCDEFGH"
        self.folder = self.root / "build/vcs" / self.trial
        self.folder.mkdir(parents=True)
        self.plan = self.folder / "plan.json"

    def test_generic_sources_and_pass_markers(self):
        self.plan.write_text('{"add16": "mapped", "sum8": "rtl"}')
        files, cases = generic_sources(self.root, self.trial)
        self.assertEqual(len(set(files)), len(files))
        self.assertIn(self.folder / "add16/interface.json", [self.root / f for f in files])
        self.assertIn(self.folder / "add16/mapped.v", [self.root / f for f in files])
        self.assertNotIn(self.folder / "sum8/mapped.v", [self.root / f for f in files])
        self.assertEqual(len(cases), 2)
        with patch("vcs.__file__", str(self.root / "scripts/vcs.py")), \
                patch("sys.argv", ["vcs.py", "wave-generic", self.trial]), \
                patch("vcs.run") as runner, redirect_stdout(io.StringIO()):
            version = f"Compiler version = VCS {BASELINE}"
            mapped = "PASS generic_tb top=add16 mode=mapped launches=10000"
            rtl = "PASS generic_tb top=sum8 mode=rtl launches=10000"
            runner.side_effect = [version, "", mapped, "", rtl]
            main()
            self.assertIn(str(self.folder / "add16/gates.v"), runner.call_args_list[1].args)
            self.assertIn("+vectors=" + str(self.folder / "add16/vectors.hex"), runner.call_args_list[2].args)
            self.assertNotIn(str(self.folder / "add16/mapped.v"), runner.call_args_list[3].args)
            for wrong in (rtl, mapped.replace("10000", "9999"), mapped.replace("mapped", "rtl")):
                runner.side_effect = [version, "", wrong]
                with self.assertRaisesRegex(SystemExit, "simulation_add16.log"):
                    main()

    def test_generic_rejects_unsafe_names_and_empty_plans(self):
        for trial in ("../trial", "run.1234", None):
            with self.assertRaises(ValueError):
                generic_sources(self.root, trial)
        for plan in ({}, {"../add16": "rtl"}, {"add16": "unknown"}):
            self.plan.write_text(json.dumps(plan))
            with self.assertRaises(ValueError):
                generic_sources(self.root, self.trial)

    def test_generic_packs_wide_ports_without_truncating_the_reference(self):
        surfing = Path(__file__).resolve().parents[2] / "wave-array/surfing"
        with patch("sys.path", [str(surfing), *sys.path]):
            from generic import prepare

        inputs = {"a": 65, "b": 3}
        outputs = {"lo": 2, "hi": 65}
        with patch.object(prepare.reference, "evaluate", side_effect=lambda top, x: {
                "lo": x["b"] & 3, "hi": x["a"]}):
            rows = list(prepare.vectors("wide", inputs, outputs))
        self.assertEqual(len(rows), 10000)
        for row in rows:
            value = int(row, 16)
            word, expected = divmod(value, 1 << 67)
            self.assertEqual(expected, ((word & ((1 << 65) - 1)) << 2) | (word >> 65 & 3))
        text = prepare.bench("wide", inputs, outputs, mapped=True)
        self.assertIn(".b(word[65 +: 3])", text)
        self.assertIn(".hi(observed[2 +: 65])", text)
        self.assertIn("word = vectors[launch][134:67]", text)

    def test_generic_rejects_stale_rtl_and_changed_netlist_before_compilation(self):
        surfing = Path(__file__).resolve().parents[2] / "wave-array/surfing"
        with patch("sys.path", [str(surfing), *sys.path]):
            from generic import prepare

        candidate = self.root / "candidate"
        candidate.mkdir()
        rtl = (surfing / "kernels/add16.sv").read_bytes()
        hashes = {}
        for name in ("interface.json", "design.json", "mapped.v", "collapsed.v", "small.lib"):
            (candidate / name).write_text(name)
            hashes[name] = sha256(name.encode()).hexdigest()
        proof = {"top": "add16", "rtl_sha256": {"add16.sv": sha256(rtl).hexdigest()}, "sha256": hashes}
        (candidate / "proof.json").write_text(json.dumps(proof))
        ports = prepare.reference.MANIFEST["add16"]
        with self.assertRaisesRegex(ValueError, "different RTL"):
            prepare.stage_mapped(self.folder, candidate, "add16", rtl + b"\n", ports)
        (candidate / "mapped.v").write_text("changed")
        with self.assertRaisesRegex(ValueError, "mapped.v differs from the proof"):
            prepare.stage_mapped(self.folder, candidate, "add16", rtl, ports)


class CompilerTest(unittest.TestCase):
    def test_fec_shift_requires_every_word(self):
        with tempfile.TemporaryDirectory() as root, patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                patch("vcs.run") as runner, patch("sys.argv", ["vcs.py", "wave-fec-shift"]), \
                redirect_stdout(io.StringIO()):
            for n in (255, 256, 257):
                runner.side_effect = [f"Compiler version = VCS {BASELINE}", "", f"PASS fec_shift_tb words={n}"]
                if n == 256:
                    main()
                else:
                    with self.assertRaisesRegex(SystemExit, "Missing PASS"):
                        main()

    def test_fec_trained_selects_one_fixture(self):
        with tempfile.TemporaryDirectory() as root, patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                patch("vcs.run") as runner, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            for case in ("fec4_wave", "fec8_wave", "fec_pow3_wave", "fec_pow15_wave"):
                argv = ["vcs.py", "wave-fec-trained", case]
                with patch("sys.argv", argv + ["--sources"]), redirect_stdout(io.StringIO()) as lines:
                    main()
                self.assertEqual(lines.getvalue().splitlines(), ["build/fec/trained/trained.sv"])
                with patch("sys.argv", argv):
                    version = f"Compiler version = VCS {BASELINE}"
                    runner.side_effect = [version, "", f"PASS fec_trained_tb top={case} words=8"]
                    main()
                    runner.side_effect = [version, "", f"PASS fec_trained_tb top={case} words=7"]
                    with self.assertRaisesRegex(SystemExit, "Missing PASS"):
                        main()
            for bad in ([], ["fec3_wave"], ["../fec4_wave"]):
                with patch("sys.argv", ["vcs.py", "wave-fec-trained", *bad]), self.assertRaises(SystemExit):
                    main()

    def test_fec_sources_and_complete_markers(self):
        for name, (top, files, image) in FEC.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as root, \
                    patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), patch("vcs.run") as runner, \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                with patch("sys.argv", ["vcs.py", name, "--sources"]), redirect_stdout(io.StringIO()) as lines:
                    main()
                self.assertEqual(lines.getvalue().splitlines(), [*files, "build/fec/" + image])
                self.assertEqual(len(files), len(set(files)))
                if top in ("fec_roundtrip_tb", "fec_projected_tb"):
                    self.assertIn("surfing/fec/rx/fec_rx.sv", files)
                    self.assertIn("surfing/fec/encoder/fec_encode_stream.sv", files)
                modes = [None]
                if name in ("wave-fec", "wave-fec-pulses"):
                    modes.extend(("smoke", "full"))
                if name == "wave-fec-pulses":
                    modes.append("clip")
                for option in modes:
                    argv = ["vcs.py", name] + ([option] if option else [])
                    version = f"Compiler version = VCS {BASELINE}"
                    marker = "frames=1"
                    if name == "wave-fec":
                        marker = "cycles=100 frames=1"
                    elif name == "wave-fec-pulses" or name.startswith(("wave-fec-products", "wave-fec-pair")):
                        marker = "cycles=100"
                    with patch("sys.argv", argv):
                        runner.reset_mock()
                        runner.side_effect = [version, "", f"PASS {top} {marker}"]
                        main()
                        compile_args = runner.call_args_list[1].args
                        self.assertIn(top, compile_args)
                        self.assertEqual("+define+FEC_TX_PULSES" in compile_args, name == "wave-fec-tx-pulses")
                        self.assertEqual("+define+FEC_ROUNDTRIP_PROJECTED" in compile_args,
                                         name == "wave-fec-roundtrip-projected")
                        self.assertEqual("+clip" in runner.call_args.args, option == "clip")
                        self.assertEqual("+bad_phase" in runner.call_args.args, name == "wave-fec-pair-phase")
                        runner.side_effect = [version, "", f"PASS {top}"]
                        with self.assertRaisesRegex(SystemExit, "Missing PASS"):
                            main()
                for bad in ["trial/dir", "clip"] if name != "wave-fec-pulses" else ["trial/dir"]:
                    with patch("sys.argv", ["vcs.py", name, bad]), self.assertRaises(SystemExit):
                        main()

    def test_deferred_arithmetic_needs_all_words(self):
        script = Path(__file__).with_name("vcs.py")
        files = ["build/defer/dot_bias/events.sv", "surfing/defer/defer_tb.sv"]
        self.assertEqual(subprocess.check_output(["python3", script, "wave-defer", "--sources"],
                                                text=True).splitlines(), files)
        with tempfile.TemporaryDirectory() as root, \
                patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                patch("sys.argv", ["vcs.py", "wave-defer"]), patch("vcs.run") as runner, \
                redirect_stdout(io.StringIO()):
            version = f"Compiler version = VCS {BASELINE}"
            runner.side_effect = [version, "", "PASS defer_tb words=1024"]
            main()
            self.assertIn("defer_tb", runner.call_args_list[1].args)
            runner.side_effect = [version, "", "PASS defer_tb words=102"]
            with self.assertRaisesRegex(SystemExit, "Missing PASS defer_tb"):
                main()

    def test_rv32_optional_processors(self):
        script = Path(__file__).with_name("vcs.py")
        dual = ("dual", "dual-early", "dual-short", "scoreboard", "busy")
        for kind in ("ops", "fast", "control", "state", "burst", "pc-only", "pc-only-tt", "pc-board", *dual):
            for timed in (False, True):
                if not timed and kind in ("dual-early", "dual-short", "pc-board"):
                    continue
                name = f"wave-rv32-{kind}" + ("-pulses" if timed else "")
                paths = subprocess.check_output(["python3", script, name, "--sources"], text=True)
                files = paths.splitlines()
                self.assertEqual(len(files), len(set(files)))
                for file in files:
                    self.assertFalse(Path(file).is_absolute())
                    self.assertNotIn("..", Path(file).parts)
                stem = {"pc-only": "pc", "pc-only-tt": "pc_tt", "pc-board": "board", "scoreboard": "scoreboard", "busy": "scoreboard"}.get(
                    kind, "dual" if kind in dual else "control")
                self.assertEqual(files[-1], f"build/rv32_surf/{stem}.hex")
                top = {"state": "rv32_surf_state_tb", "pc-only": "rv32_pc_only_tb",
                       "pc-only-tt": "rv32_pc_only_tb",
                       "pc-board": "rv32_pc_board_tb"}.get(
                           kind, "rv32_dual_tb" if kind in dual else "rv32_surf_control_tb")
                self.assertEqual(len(files), len({Path(f).name for f in files}))
                if kind in ("pc-only", "pc-only-tt"):
                    module = "pc_only_pulses" if timed else "pc_only_graph"
                    folder = "pc_tt" if kind.endswith("-tt") else "pc"
                    self.assertIn(f"build/rv32_surf/{folder}/{module}.sv", files)
                if kind == "scoreboard":
                    self.assertIn("surfing/dual/scoreboard/rv32_surf_scoreboard.sv", files)
                if kind == "busy":
                    self.assertIn("surfing/dual/scoreboard/rv32_surf_busy.sv", files)
                    self.assertIn("surfing/dual/scoreboard/rv32_surf_raw.sv", files)
                if timed and kind in ("dual-early", "scoreboard", "busy", "dual-short"):
                    variant = "short" if kind == "dual-short" else "early"
                    self.assertIn(f"build/rv32_surf/{variant}_pair.sv", files)
                    self.assertIn(f"build/rv32_surf/rv32_surf_{variant}_pulses.sv", files)
                output = "PASS " + top + " traces complete"
                if timed:
                    output += "\nSURF_TARGET issue=1 edge_ps=5820\nSURF_PAIRS bursts=3 overlap=3"
                with tempfile.TemporaryDirectory() as root, \
                        patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                        patch("sys.argv", ["vcs.py", name]), patch("vcs.run") as run_cmd, \
                        redirect_stdout(io.StringIO()):
                    version = f"Compiler version = VCS {BASELINE}"
                    run_cmd.side_effect = [version, "", output]
                    main()
                    args = run_cmd.call_args_list[1].args
                    runtime = run_cmd.call_args_list[2].args
                    self.assertIn(top, args)
                    self.assertEqual([p for p in args if isinstance(p, str) and p.startswith(root)],
                                     [str(Path(root) / p) for p in files[:-1]])
                    self.assertEqual("+define+RV32_PC_TT" in args, kind == "pc-only-tt")
                    self.assertEqual("+define+RV32_FAST" in args, kind == "fast")
                    self.assertEqual("+define+RV32_OPS" in args, kind in ("ops", "fast"))
                    self.assertEqual("+define+RV32_TIMED_BURST" in args, timed and kind in (*dual, "burst"))
                    self.assertEqual("+define+RV32_SCOREBOARD" in args, kind == "scoreboard")
                    self.assertEqual("+define+RV32_BUSY" in args, kind == "busy")
                    self.assertEqual("+define+RV32_EARLY_BURST" in args,
                                     timed and kind in ("dual-early", "scoreboard", "busy"))
                    self.assertEqual("+define+RV32_SHORT_BURST" in args, kind == "dual-short")
                    self.assertEqual("+target_trace" in runtime, timed and kind in ("ops", "fast", "control"))
                    self.assertEqual("+cone_trace" in runtime, timed and kind in ("ops", "fast"))
                    if kind == "burst" and timed:
                        run_cmd.side_effect = [version, "", output.replace("overlap=3", "overlap=2")]
                        with self.assertRaisesRegex(SystemExit, "paired burst"):
                            main()

    def test_rv32_dot_trace_checks_each_partial_and_its_spacing(self):
        with tempfile.TemporaryDirectory() as root, \
                patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                patch("sys.argv", ["vcs.py", "wave-rv32-dot-pulses", "trace"]), \
                patch("vcs.run") as runner, redirect_stdout(io.StringIO()):
            folder = Path(root) / "build/vcs"
            folder.mkdir(parents=True)
            (folder / "rv32_surf_1.log").write_text("program one\n3 D 0 ffffffff 10000\n5 P 000 00f\n")
            rows = [f"SURF_DOT_CAPTURE issue={n} lo=000 hi={v} lo_ps={6200*n} hi_ps={6200*n+640}\n"
                    for n, v in enumerate(("000", "000", "000", "00f"), 1)]
            status = "SURF_DOT_OVERLAP words=2 time_ps=16440\nPASS rv32_surf_tb traces complete"
            version = f"Compiler version = VCS {BASELINE}"
            runner.side_effect = [version, "", "".join(rows) + status]
            main()
            self.assertIn("+dot_trace", runner.call_args_list[-1].args)
            for changed in ("", rows[-1].replace("00f", "010"), rows[-1].replace("25440", "25441")):
                runner.side_effect = [version, "", "".join(rows[:-1]) + changed + status]
                with self.assertRaisesRegex(SystemExit, "DOT8 capture"):
                    main()

    def test_rv32_surf_selects_one_datapath_and_stages_programs_as_data(self):
        script = Path(__file__).with_name("vcs.py")
        versions = {
            "wave-rv32-surf": ["surfing/exec/rv32_surf_graph.sv", "rtl/rv32_surf_exec.sv"],
            "wave-rv32-selected": ["build/rv32_surf/selected/rv32_surf_graph.sv",
                                   "rtl/rv32_surf_exec.sv"],
            "wave-rv32-retimed": ["surfing/exec/rv32_surf_graph.sv", "rtl/rv32_surf_exec.sv",
                                  "rtl/rv32_surf_retimed.sv"],
            "wave-rv32-dot": ["surfing/exec/rv32_surf_graph.sv", "rtl/rv32_surf_exec.sv",
                              "surfing/dot8/rv32_surf_dot_exec.sv"],
            "wave-rv32-dot-pulses": ["surfing/exec/rv32_surf_graph.sv", "rtl/rv32_surf_exec.sv",
                                     "surfing/dot8/rv32_surf_dot_pulses.sv"],
            "wave-rv32-pulses": ["surfing/exec/rv32_surf_pulses.sv"],
            "wave-rv32-slow": ["build/rv32_surf/rv32_surf_slow.sv"],
            "wave-rv32-ff": ["build/rv32_surf/rv32_surf_ff.sv"],
            "wave-rv32-calibrated": ["build/rv32_surf/rv32_surf_calibrated.sv"],
        }
        for project, execution in versions.items():
            files = subprocess.check_output(["python3", script, project, "--sources"], text=True)
            dot8 = project in ("wave-rv32-dot", "wave-rv32-dot-pulses")
            core = "rtl/rv32_surf_dot8.sv" if dot8 else "rtl/rv32_surf_core.sv"
            expected = ["rtl/sll.sv", "rtl/rv32_core.sv", *execution, core, "tb/rv32_surf_tb.sv"]
            image = "extended.hex" if project == "wave-rv32-retimed" else "programs.hex"
            if dot8:
                image = "dot.hex"
            self.assertEqual(files.splitlines(), [*expected, "build/rv32_surf/" + image])
            with tempfile.TemporaryDirectory() as root, \
                    patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                    patch("sys.argv", ["vcs.py", project]), patch("vcs.run") as runner, \
                    redirect_stdout(io.StringIO()):
                timed = project in ("wave-rv32-pulses", "wave-rv32-calibrated", "wave-rv32-ff")
                slow = project == "wave-rv32-slow"
                version = f"Compiler version = VCS {BASELINE}"
                passed = "PASS rv32_surf_tb traces complete"
                overlap = ("SURF_OVERLAP time_ps=17355 words=3 phase_ps=479 "
                           "levels=0,7,14 tx=000000001ffffffff\n")
                single = ("SURF_SINGLE time_ps=17355 words=1 phase_ps=479 "
                          "levels=0 tx=000000001ffffffff\n")
                marker = overlap if timed else single if slow else ""
                if project == "wave-rv32-dot-pulses":
                    marker = "SURF_DOT_OVERLAP words=2 time_ps=17355 tx=00000001\n"
                runner.side_effect = [version, "", marker + passed]
                main()
                args = runner.call_args_list[1].args
                self.assertEqual("+define+TIMED_PULSES" in args, timed)
                self.assertEqual("+define+TIMED_SLOW" in args, slow)
                self.assertEqual("+define+COMPARE_RETIMED" in args, project == "wave-rv32-retimed")
                self.assertEqual("+define+DOT8" in args, dot8)
                self.assertEqual([s for s in args if isinstance(s, str) and s.startswith(root)],
                                 [str(Path(root) / name) for name in expected])
                if timed:
                    for missing in ("", overlap.replace("words=3", "words=2"),
                                    overlap.replace("000000001ffffffff", "00000000000000000")):
                        runner.side_effect = [version, "", missing + passed]
                        with self.assertRaisesRegex(SystemExit, "overlap"):
                            main()
                if slow:
                    runner.side_effect = [version, "", overlap + passed]
                    with self.assertRaisesRegex(SystemExit, "single-wave"):
                        main()
                if project == "wave-rv32-dot-pulses":
                    runner.side_effect = [version, "", marker.replace("words=2", "words=1") + passed]
                    with self.assertRaisesRegex(SystemExit, "DOT8 overlap"):
                        main()

    def test_rv32_suppress_idle_needs_matching_model_and_marker(self):
        project = "wave-rv32-calibrated"
        with tempfile.TemporaryDirectory() as root, \
                patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                patch("sys.argv", ["vcs.py", project, "idle"]), patch("vcs.run") as runner, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            version = f"Compiler version = VCS {BASELINE}"
            output = ("SURF_OVERLAP time_ps=17355 words=3 phase_ps=479 levels=0,7,14 "
                      "tx=000000001ffffffff\nPASS rv32_surf_tb traces complete")
            runner.side_effect = [version, "", "SURF_SUPPRESS_IDLE\n" + output]
            main()
            self.assertIn("+define+RV32_SUPPRESS_IDLE", runner.call_args_list[1].args)
            runner.side_effect = [version, "", output]
            with self.assertRaisesRegex(SystemExit, "idle suppression"):
                main()
            for args in ([project, "other"], ["wave-rv32-pulses", "idle"], ["wave-rv32", "idle"]):
                with patch("sys.argv", ["vcs.py", *args, "--sources"]), self.assertRaises(SystemExit):
                    main()

    def test_rv32_generated_files_cannot_overwrite_link_targets(self):
        with tempfile.TemporaryDirectory() as temp:
            scripts = Path(temp) / "wave-lab/scripts"
            design = Path(temp) / "wave-rv32"
            build = design / "build/rv32_surf"
            scripts.mkdir(parents=True)
            build.mkdir(parents=True)
            (design / "tb").mkdir()
            (design / "tb/rv32_surf.py").touch()
            for name in ("cae.sh", "vcs.py"):
                shutil.copy(Path(__file__).with_name(name), scripts)
            for project, target in (("wave-rv32-ff", "rv32_surf_ff.sv"),
                                    ("wave-rv32-ff", "ff_profile.json"),
                                    ("wave-rv32-pc-only-tt-pulses", "pc_tt.hex"),
                                    ("wave-rv32-pc-board-pulses", "board.hex"),
                                    ("wave-rv32-scoreboard", "scoreboard.hex")):
                output = build / target
                output.symlink_to(design / "tb/rv32_surf.py")
                result = subprocess.run([scripts / "cae.sh", project],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(f"Linked RV32 output {target}", result.stderr)
                output.unlink()

    def test_rv32_selection_uses_the_local_execution_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            scripts = Path(temp) / "wave-lab/scripts"
            design = Path(temp) / "wave-rv32"
            execution = Path(temp) / "compiler output"
            for folder in (scripts, execution, design / "tb", design / "surfing/exec"):
                folder.mkdir(parents=True)
            for name in ("cae.sh", "vcs.py"):
                shutil.copy(Path(__file__).with_name(name), scripts)
            (design / "tb/rv32_surf.py").touch()
            # Stop before SSH. A failed proof must prevent staging.
            (design / "surfing/exec/generate.py").write_text(
                "import sys\nprint(repr(sys.argv[1:]))\nsys.exit(17)\n")
            command = [scripts / "cae.sh", "wave-rv32-selected"]
            result = subprocess.run([*command, execution], capture_output=True, text=True)
            self.assertEqual(result.returncode, 17)
            self.assertEqual(result.stdout.strip(), repr(["--execution", str(execution)]))
            for extra in ([], [execution / "missing"], [execution, "idle"]):
                result = subprocess.run([*command, *extra], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn("local execution directory", result.stderr)

    def test_closedloop_depth_keeps_sensor_in_charge(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            self.assertEqual(closedloop_cases(folder), ([(t, None, 2) for t in CORNERS], 2))
            (folder / "capture_cycles.txt").write_text("3\n")
            self.assertEqual(closedloop_cases(folder), ([(t, None, 3) for t in CORNERS], 3))
            with patch("vcs.run", return_value="PASS gate_tb period_ps=2300 expect_cycles=2 checked=10000") as runner:
                with self.assertRaises(ValueError):
                    gate_run(folder, "simv", "gate_tb", "tt", None, 3)
                self.assertNotIn("+period_ps", str(runner.call_args))
            (folder / "capture_cycles.txt").write_text("4\n")
            with self.assertRaises(ValueError):
                closedloop_cases(folder)

    def test_optimized_graph_stages_only_chosen_variant(self):
        script = Path(__file__).with_name("vcs.py")
        command = ["python3", script, "wave-surfing-optimized"]
        for variant in ("staggered", "fanout", "fused"):
            output = subprocess.check_output([*command, variant, "--sources"], text=True)
            self.assertEqual(output.splitlines(), [f"build/surfing/optimized/{variant}/tile.sv",
                             "rtl/dot4.sv", "rtl/dot4_tile.sv", "surfing/surfing_tb.sv"])
        for variant in ("../fused", "unlisted"):
            result = subprocess.run([*command, variant, "--sources"], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, b"")

    def test_surfing_uses_generated_tile_and_requires_full_stream(self):
        with tempfile.TemporaryDirectory() as root, \
                patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                patch("sys.argv", ["vcs.py", "wave-surfing"]), \
                patch("vcs.run") as runner, redirect_stdout(io.StringIO()):
            version = f"Compiler version = VCS {BASELINE}"
            runner.side_effect = [version, "", "PASS surfing_tb (10000 launches)"]
            main()
            compile_args = runner.call_args_list[1].args
            for name in ("build/surfing/tile.sv", "rtl/dot4.sv", "rtl/dot4_tile.sv",
                         "surfing/surfing_tb.sv"):
                self.assertIn(str(Path(root) / name), compile_args)
            runner.side_effect = [version, "", "PASS surfing_tb (10 launches)"]
            with self.assertRaisesRegex(SystemExit, "Missing PASS surfing_tb"):
                main()

    def test_single_rail_stages_the_mapped_tile_and_checks_every_launch(self):
        self.check_single_rail("wave-surfing-single-rail", "single_rail", "tile", 10160,
                               ("rtl/dot4cut.sv", "rtl/tiled.sv"))

    def test_single_rail_stages_the_mapped_dot_and_checks_every_launch(self):
        self.check_single_rail("wave-surfing-single-rail-dot", "single_rail_dot", "dot", 10108,
                               ("rtl/dot4.sv",))

    def check_single_rail(self, project, generated, bench, launches, rtl):
        folder = f"build/surfing/{generated}"
        files = [f"{folder}/{name}" for name in ("gates.v", "mapped.v", "collapsed.v")]
        files.extend((*rtl, f"surfing/single_rail/{bench}_tb.sv"))
        vectors = f"{folder}/vectors.hex"
        script = Path(__file__).with_name("vcs.py")
        staged = subprocess.check_output(["python3", script, project, "--sources"], text=True)
        self.assertEqual(staged.splitlines(), [*files, vectors])
        with tempfile.TemporaryDirectory() as root, \
                patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                patch("sys.argv", ["vcs.py", project]), patch("vcs.run") as runner, \
                redirect_stdout(io.StringIO()):
            version = f"Compiler version = VCS {BASELINE}"
            runner.side_effect = [version, "", f"PASS single_rail_{bench}_tb ({launches} launches)"]
            main()
            compile_args = runner.call_args_list[1].args
            for name in files:
                self.assertIn(str(Path(root) / name), compile_args)
            self.assertNotIn(str(Path(root) / vectors), compile_args)
            runner.side_effect = [version, "", f"PASS single_rail_{bench}_tb ({launches - 1} launches)"]
            with self.assertRaisesRegex(SystemExit, f"Missing PASS single_rail_{bench}_tb"):
                main()

    def test_other_version_stops_before_compile(self):
        with tempfile.TemporaryDirectory() as root, \
                patch("vcs.__file__", str(Path(root) / "scripts/vcs.py")), \
                patch("sys.argv", ["vcs.py", "wave-clock"]), \
                patch("vcs.run", return_value="Compiler version = VCS other") as runner, \
                self.assertRaises(SystemExit) as failed:
            main()
        self.assertIn(BASELINE, str(failed.exception))
        runner.assert_called_once_with(Path(root) / "build/vcs", "version", "vcs", "-full64", "-ID")

    def test_synopsys_run_status_reaches_launcher(self):
        with tempfile.TemporaryDirectory() as root, patch("vcs.subprocess.run") as runner, \
                redirect_stderr(io.StringIO()):
            for status, expected in ((3, 3), (-9, 137)):
                runner.return_value.returncode = status
                with self.assertRaises(SystemExit) as failed:
                    run(Path(root), "compile", "vcs", "-full64")
                self.assertEqual(runner.call_args.args[0], ["synopsys-run", "vcs", "-full64"])
                self.assertEqual(failed.exception.code, expected)


class GateInputsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "cases.json"

    def test_case_order_keeps_distinct_traces(self):
        cases = [["tt", 900, 2], ["ff", 900, 1], ["tt", 2000, 1]]
        self.path.write_text(json.dumps(cases))
        self.assertEqual(gate_cases(self.path), cases)

    def test_stage_only_requested_sdf_files(self):
        workspace = self.path.parent
        script = workspace / "wave-lab/scripts/vcs.py"
        script.parent.mkdir(parents=True)
        shutil.copyfile(Path(__file__).with_name("vcs.py"), script)
        trial = workspace / "wave-physical/build/gate/example"
        trial.mkdir(parents=True)
        (trial / "cases.json").write_text('[["tt",900,2],["tt",2000,1],["ff",600,2]]')
        output = subprocess.check_output(
            ["python3", script, "wave-gate", "example", "--sources"], text=True)
        expected = ["cells.v", "routed.v", "gate_tb.sv", "cases.json", "ff.sdf", "tt.sdf"]
        self.assertEqual(output.splitlines(), ["build/gate/example/" + name for name in expected])

    def test_elastic_boundary_and_case_limits(self):
        workspace = self.path.parent
        trial = workspace / "wave-physical/build/gate/stream"
        trial.mkdir(parents=True)
        cases = trial / "cases.json"
        cases.write_text('[["tt",3200,2],["ff",2000,2]]')
        command = ["vcs.py", "wave-elastic", "stream", "--sources"]
        with patch("vcs.__file__", workspace / "wave-lab/scripts/vcs.py"), \
                patch("sys.argv", command), redirect_stdout(io.StringIO()) as out:
            main()
            names = ["cells.v", "routed.v", "wave_boundary.sv", "elastic_gate_tb.sv",
                     "cases.json", "ff.sdf", "tt.sdf"]
            self.assertEqual(out.getvalue().splitlines(), ["build/gate/stream/" + n for n in names])
            cases.write_text('[["tt",3200,1]]')
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                main()
            self.assertEqual(error.exception.code, 2)

    def test_rejects_bad_cases_and_overwritten_traces(self):
        for cases in ([], {}, [["tt", 0, 1]], [["ss", 1, 3]], [["ff", 4, True]],
                      [["ff", 0.2, 1]], [["ss", 200]], [["../ss", 200, 2]],
                      [["tt", 900, 1], ["tt", 900, 2]]):
            with self.subTest(cases=cases):
                self.path.write_text(json.dumps(cases))
                with self.assertRaises(ValueError):
                    gate_cases(self.path)

    def test_pareto_and_fec_gate_latency_limits(self):
        workspace = self.path.parent
        trial = workspace / "wave-physical/build/gate/depth"
        trial.mkdir(parents=True)
        cases = trial / "cases.json"
        with patch("vcs.__file__", workspace / "wave-lab/scripts/vcs.py"), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            for project in ("wave-pareto", "wave-fec-gate", "wave-gate"):
                for cycles in (0, 1, 2, 3, 16, 17, 2.0, True):
                    cases.write_text(json.dumps([["tt", 2300, cycles]]))
                    with patch("sys.argv", ["vcs.py", project, "depth", "--sources"]):
                        if type(cycles) is int and 1 <= cycles <= (2 if project == "wave-gate" else 16):
                            with redirect_stdout(io.StringIO()) as lines:
                                main()
                            self.assertEqual("build/gate/depth/vectors.hex" in lines.getvalue().splitlines(),
                                             project == "wave-fec-gate")
                        else:
                            with self.assertRaises(SystemExit):
                                main()
        with patch("vcs.run", return_value="PASS gate_tb period_ps=2300 expect_cycles=16 checked=10000") as runner, \
                redirect_stdout(io.StringIO()):
            gate_run(".", "simv_tt", "gate_tb", "tt", 2300, 16)
            self.assertIn("+expect_cycles=16", runner.call_args.args)

    def test_pvt_requires_unique_literal_library_tags(self):
        self.path.write_text('{"corners":{"tt_025C_1v80":{}}}')
        cases = self.path.with_name("pvt_cases.json")
        for invalid in ([], {}, [None], ["tt_025C_1v80"] * 2, ["ss_n40C_1v49"],
                        ["../tt_025C_1v80"], ["tt_025C_1v80+FOO"], ["tt_025C_1V80"]):
            cases.write_text(json.dumps(invalid))
            with self.subTest(tags=invalid), self.assertRaises(ValueError):
                pvt_cases(cases, self.path)
        cases.write_text('["tt_025C_1v80"]')
        link = cases.with_name("link.json")
        link.symlink_to(cases)
        with self.assertRaisesRegex(ValueError, "linked"):
            pvt_cases(link, self.path)

    def test_pvt_stages_only_selected_sensor_and_datapath_pairs(self):
        workspace = self.path.parent
        design = workspace / "wave-physical"
        trial = design / "build/gate/selected"
        trial.mkdir(parents=True)
        library = design / "pvt/lib"
        library.mkdir(parents=True)
        tags = ["tt_025C_1v80", "ss_n40C_1v40"]
        (trial / "pvt_cases.json").write_text(json.dumps(tags))
        (library / "manifest.json").write_text(json.dumps({"corners": dict.fromkeys(tags)}))
        with patch("vcs.__file__", workspace / "wave-lab/scripts/vcs.py"), \
                patch("sys.argv", ["vcs.py", "wave-pvt", "selected", "--sources"]), \
                redirect_stdout(io.StringIO()) as out:
            main()
        names = ["cells.v", "routed.v", "sensor.v", "controller.sv", "gate_tb.sv", "pvt_cases.json"]
        names.extend(prefix + tag + ".sdf" for tag in tags for prefix in ("", "sensor_"))
        self.assertCountEqual(out.getvalue().splitlines(), ["build/gate/selected/" + n for n in names])

    def test_pvt_stop_requires_explicit_selected_case(self):
        folder = self.path.parent
        tags = ["ss_n40C_1v28", "tt_025C_1v80"]
        (folder / "pvt_cases.json").write_text(json.dumps(tags))
        self.assertEqual(pvt_schedule(folder)[0], [(tag, None, 2) for tag in tags])
        stop = folder / "pvt_stops.json"
        stop.write_text(json.dumps(tags[:1]))
        self.assertEqual(pvt_schedule(folder), ([(tags[0], None, 0), (tags[1], None, 2)],
                                                ["pvt_cases.json", "pvt_stops.json"]))
        stop.write_text('["ss_n40C_1v35"]')
        with self.assertRaisesRegex(ValueError, "stop cases"):
            pvt_schedule(folder)

    def test_pvt_rejects_partial_controller_annotation(self):
        folder = self.path.parent
        tags = ["ss_n40C_1v28", "tt_025C_1v80"]
        (folder / "pvt_cases.json").write_text(json.dumps(tags))
        files = [folder / f"control_{tag}.sdf" for tag in tags]
        files[0].touch()
        with self.assertRaisesRegex(ValueError, "controller SDF"):
            pvt_schedule(folder)
        files[1].touch()
        self.assertCountEqual(pvt_schedule(folder)[1], ["pvt_cases.json", *(p.name for p in files)])

    def test_trial_stays_in_gate_directory(self):
        script = Path(__file__).with_name("vcs.py")
        for project in ("wave-gate", "wave-elastic", "wave-closedloop", "wave-pvt",
                        "wave-fec-gate", "wave-int8-gate", "wave-autoclock", "wave-oscillator", "wave-strobe"):
            for trial in ("../trial", ".", "ss/trial", "/absolute", "'"):
                with self.subTest(project=project, trial=trial):
                    result = subprocess.run(["python3", script, project, trial, "--sources"],
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("trial directory name", result.stderr)
                    self.assertEqual(result.stdout, "")

    def test_missing_or_linked_sensor_table_fails_before_ssh(self):
        workspace = self.path.parent
        scripts = workspace / "wave-lab/scripts"
        scripts.mkdir(parents=True)
        for name in ("cae.sh", "vcs.py"):
            shutil.copy(Path(__file__).with_name(name), scripts)
        # No accidental SSH access if the preflight check regresses.
        ssh = scripts / "ssh"
        ssh.write_text("#!/bin/sh\nexit 99\n")
        ssh.chmod(0o700)
        env = dict(os.environ, PATH=str(scripts) + os.pathsep + os.environ["PATH"])
        project = ["wave-closedloop", "trial"]
        sources = subprocess.check_output(["python3", scripts / "vcs.py", *project, "--sources"],
                                          text=True)
        design = workspace / "wave-physical"
        trial = design / "build/gate/trial"
        trial.mkdir(parents=True)
        for name in sources.splitlines():
            (design / name).touch()
        (trial / "manifest.json").write_text("{}")
        for name in ("timing", "sensor_manifest", "sensor_timing", "directional"):
            (trial / (name + ".json")).touch()
        for linked in (False, True):
            if linked:
                self.path.touch()
                (trial / "table.json").symlink_to(self.path)
            result = subprocess.run([scripts / "cae.sh", *project], env=env, capture_output=True,
                                    text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("Missing or linked input " + str(trial / "table.json"), result.stderr)


class GateVectorsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.trial = self.workspace / "wave-physical/build/gate/custom"
        self.trial.mkdir(parents=True)
        self.vectors = self.trial / "vectors.hex"
        self.payload = b"1f\n" * 10000
        self.manifest = self.trial / "manifest.json"
        (self.trial / "cases.json").write_text('[["tt",900,2]]')

    def write_trial(self, payload, **fields):
        self.vectors.write_bytes(payload)
        data = dict(custom={}, launches=["a", "b"], captures=["x", "y", "z"],
                    sha256={"vectors.hex": sha256(payload).hexdigest()})
        self.manifest.write_text(json.dumps({**data, **fields}))

    def test_vectors_only_stage_as_data(self):
        self.write_trial(self.payload)
        library = self.workspace / "wave-physical/pvt/lib"
        library.mkdir(parents=True)
        (library / "manifest.json").write_text('{"corners":{"tt_025C_1v80":{}}}')
        (self.trial / "pvt_cases.json").write_text('["tt_025C_1v80"]')
        for project in ("wave-gate", "wave-closedloop", "wave-pvt"):
            command = ["vcs.py", project, "custom"]
            with patch("vcs.__file__", self.workspace / "wave-lab/scripts/vcs.py"), \
                    patch("sys.argv", [*command, "--sources"]), redirect_stdout(io.StringIO()) as out:
                main()
            self.assertEqual(out.getvalue().splitlines().count("build/gate/custom/vectors.hex"), 1)
            with patch("vcs.__file__", self.workspace / "wave-physical/scripts/vcs.py"), \
                    patch("sys.argv", command), patch("vcs.run_gates") as runner, \
                    patch("vcs.run", return_value=f"Compiler version = VCS {BASELINE}"), \
                    redirect_stdout(io.StringIO()):
                main()
            self.assertNotIn(str(self.vectors), runner.call_args.args[1])

    def test_only_exact_normalized_words(self):
        for row in (b"20\n", b"1F\n", b"@0\n", b"0x\n", b" 1\n", b"0\r\n", b"1\n", b""):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.write_trial(row + self.payload[3:])
                stage_vectors(self.trial)
        self.write_trial(b"f" * 32 + b"\n", launches=list(range(64)), captures=list(range(64)))
        with self.assertRaises(ValueError):
            stage_vectors(self.trial)
        self.write_trial((b"f" * 32 + b"\n") * 10000, launches=list(range(64)), captures=list(range(64)))
        self.assertTrue(stage_vectors(self.trial))

    def test_requires_matching_regular_file_and_manifest(self):
        self.assertFalse(stage_vectors(self.trial))
        for fields in ({"custom": None}, {"sha256": {}}, {"captures": []},
                       {"launches": list(range(65))}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.write_trial(self.payload, **fields)
                stage_vectors(self.trial)
        self.write_trial(self.payload)
        self.vectors.write_bytes(b"1e\n" * 10000)
        with self.assertRaisesRegex(ValueError, "manifest"):
            stage_vectors(self.trial)
        self.vectors.unlink()
        with self.assertRaises(ValueError):
            stage_vectors(self.trial)
        other = self.workspace / "outside"
        other.write_bytes(self.payload)
        self.vectors.symlink_to(other)
        with self.assertRaisesRegex(ValueError, "linked"):
            stage_vectors(self.trial)


class CalibratedGateTest(unittest.TestCase):
    def test_strobe_requires_both_macro_annotations_and_the_sensor(self):
        top = "wave_strobe_tb"
        log = "".join(f'SDF file: "../gate/trial/{file}"\nAnnotation scope: {top}.{scope}\n'
                      'MTM selection: "MAXIMUM"\nTotal errors: 0\nTotal warnings: 0\n'
                      for file, scope in (("tt.sdf", "dut.strobe"), ("tt.sdf", "sweep"),
                                          ("sensor_tt.sdf", "sensor")))
        with tempfile.TemporaryDirectory() as root, redirect_stdout(io.StringIO()), \
                redirect_stderr(io.StringIO()), patch("vcs.run") as runner:
            folder = Path(root)
            args = (folder, ["vcs"], top, Path("build/gate/trial"), [("tt", None, None)], False)
            (folder / "tt_events.log").write_text("events")
            runner.side_effect = [log, "PASS wave_strobe_tb"]
            run_gates(*args)
            self.assertIn("+trace=tt_events.log", runner.call_args.args)
            for altered in (log.replace("sweep", "dut.strobe"), log.replace("sensor_tt", "sensor_ff"),
                            log.replace("warnings: 0", "warnings: 1", 1)):
                runner.side_effect = [altered]
                with self.assertRaises(SystemExit):
                    run_gates(*args)

    def test_elastic_requires_full_stream_and_annotated_tile(self):
        log = ('SDF file: "../gate/stream/tt.sdf"\nAnnotation scope: elastic_gate_tb.dut\n'
               'MTM selection: "MAXIMUM"\nTotal errors: 0\nTotal warnings: 0\n')
        result = "PASS elastic_gate_tb period_ps=3200 expect_cycles=2 checked=10000 stalls=2300"
        with patch("vcs.run", side_effect=[log, result, log, result.replace("10000", "9999")]) as runner, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            args = (".", ["vcs"], "elastic_gate_tb", Path("build/gate/stream"), [("tt", 3200, 2)], False)
            run_gates(*args)
            self.assertEqual(runner.call_args.args[2:], ("./simv_tt", "-exitstatus", "+sdfverbose",
                             "+period_ps=3200", "+expect_cycles=2", "+trace=tt_3200_events.log"))
            with self.assertRaises(SystemExit):
                run_gates(*args)

    def test_stop_and_capture_markers_cannot_substitute_for_each_other(self):
        stop = "PASS gate_tb safe_stop=1 checked=0"
        active = "PASS gate_tb period_ps=3200 expect_cycles=2 checked=10000"
        with patch("vcs.run", return_value=stop) as runner, redirect_stdout(io.StringIO()):
            args = (".", "simv", "gate_tb", "ss_n40C_1v28", None)
            gate_run(*args, 0)
            for latency, output in ((2, stop), (0, active), (0, stop + " trailing"),
                                    (0, stop + "\n" + active), (2, active + "\n" + stop)):
                runner.return_value = output
                with self.subTest(output=output), self.assertRaises(ValueError):
                    gate_run(*args, latency)

    def annotations(self, tag):
        return {f"../gate/trial/{tag}.sdf": "gate_tb.dut",
                f"../gate/trial/sensor_{tag}.sdf": "gate_tb.sensor"}

    def log(self, tag):
        return "".join(f'SDF file: "{name}"\nAnnotation scope: {scope}\n'
                       'MTM selection: "MAXIMUM"\nTotal errors: 0\nTotal warnings: 0\n'
                       for name, scope in self.annotations(tag).items())

    def test_staging_includes_sensor_and_tile_at_all_corners(self):
        script = Path(__file__).with_name("vcs.py")
        files = subprocess.check_output(
            ["python3", script, "wave-closedloop", "trial", "--sources"], text=True)
        expected = ["cells.v", "routed.v", "sensor.v", "controller.sv", "gate_tb.sv"]
        expected.extend(prefix + tag + ".sdf" for tag in CORNERS for prefix in ("", "sensor_"))
        self.assertCountEqual(files.splitlines(), ["build/gate/trial/" + name for name in expected])

    def test_staging_three_cycle_capture(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "wave-physical/build/gate/trial"
            path.mkdir(parents=True)
            (path / "capture_cycles.txt").write_text("3\n")
            out = io.StringIO()
            with patch("vcs.__file__", str(Path(root) / "wave-lab/scripts/vcs.py")), \
                    patch("sys.argv", ["vcs.py", "wave-closedloop", "trial", "--sources"]), \
                    redirect_stdout(out):
                main()
            self.assertIn("build/gate/trial/capture_cycles.txt", out.getvalue().splitlines())

    def test_clock_only_stages_one_sensor_sdf_per_corner(self):
        script = Path(__file__).with_name("vcs.py")
        files = subprocess.check_output(
            ["python3", script, "wave-autoclock", "probe", "--sources"], text=True)
        expected = ["cells.v", "sensor.v", "controller.sv", "autoclock_tb.sv"]
        expected.extend(tag + ".sdf" for tag in CORNERS)
        self.assertCountEqual(files.splitlines(), ["build/autoclock/probe/" + name for name in expected])

    def test_oscillator_stages_only_the_dut_and_checks_the_burst(self):
        script = Path(__file__).with_name("vcs.py")
        files = subprocess.check_output(
            ["python3", script, "wave-oscillator", "burst", "--sources"], text=True)
        names = ["cells.v", "routed.v", "oscillator_tb.sv", "tt.sdf", "ff.sdf", "ss.sdf"]
        self.assertCountEqual(files.splitlines(), ["build/oscillator/burst/" + name for name in names])
        log = ('SDF file: "../oscillator/burst/tt.sdf"\nAnnotation scope: oscillator_tb.dut\n'
               'MTM selection: "MAXIMUM"\nTotal errors: 0\nTotal warnings: 0\n')
        with tempfile.TemporaryDirectory() as root, redirect_stdout(io.StringIO()), \
                patch("vcs.run", side_effect=[log, "PASS oscillator_tb"]) as runner:
            folder = Path(root)
            (folder / "tt_events.log").write_text("events")
            run_gates(folder, ["vcs"], "oscillator_tb", Path("build/oscillator/burst"),
                      [("tt", None, None)], False)
            self.assertEqual(runner.call_args.args[2:], ("./simv_tt", "-exitstatus", "+sdfverbose"))

    def test_clock_only_rejects_missing_trace_and_keeps_other_corners(self):
        def output(folder, name, *args):
            if name.startswith("compile_"):
                corner = name.removeprefix("compile_")
                self.assertIn("+define+CORNER_" + corner.upper(), args)
                self.assertIn("+maxdelays", args)
                return (f'SDF file: "../autoclock/probe/{corner}.sdf"\n'
                        'Annotation scope: autoclock_tb.sensor\nMTM selection: "MAXIMUM"\n'
                        'Total errors: 0\nTotal warnings: 0\n')
            self.assertEqual(args, ("./simv_" + name, "-exitstatus", "+sdfverbose"))
            return "PASS autoclock_tb\n"

        cases = [(tag, None, None) for tag in CORNERS]
        with tempfile.TemporaryDirectory() as root, patch("vcs.run", side_effect=output) as runner, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            folder = Path(root)
            args = (folder, ["vcs"], "autoclock_tb", Path("build/autoclock/probe"), cases, False)
            for corner in ("ff", "ss"):
                (folder / (corner + "_clock.log")).write_text("events")
            with self.assertRaises(SystemExit):
                run_gates(*args)
            self.assertIn("missing clock trace tt_clock.log", errors.getvalue())
            self.assertEqual(runner.call_count, 6)
            (folder / "tt_clock.log").write_text("events")
            run_gates(*args)

    def test_requires_both_annotations_at_matching_corner(self):
        expected = self.annotations("tt")
        log = self.log("tt")
        check_annotation(log, expected)
        for bad in (log.split('SDF file: "../gate/trial/sensor')[0],
                    log.replace("sensor_tt", "sensor_ff"),
                    log.replace("gate_tb.sensor", "gate_tb.dut"),
                    log.replace("MAXIMUM", "MINIMUM", 1),
                    log.replace("warnings: 0", "warnings: 1", 1),
                    log.replace("errors: 0", "errors: 1", 1)):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                check_annotation(bad, expected)

    def test_mapped_controller_requires_a_third_clean_annotation(self):
        tag = "tt_025C_1v80"
        log = self.log(tag)
        control = (f'SDF file: "../gate/trial/control_{tag}.sdf"\n'
                   'Annotation scope: gate_tb.control\nMTM selection: "MAXIMUM"\n'
                   'Total errors: 0\nTotal warnings: 0\n')
        args = (".", ["vcs"], "gate_tb", Path("build/gate/trial"), [(tag, None, 2)], True)
        result = "PASS gate_tb period_ps=3200 expect_cycles=2 checked=10000"
        with patch("vcs.run", side_effect=[log, log + control, result]), \
                redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                run_gates(*args, control=True)
            run_gates(*args, control=True)

    def test_measurement_selects_period(self):
        output = "PASS gate_tb period_ps=3200 expect_cycles=2 checked=10000"
        with patch("vcs.run", return_value=output) as runner, redirect_stdout(io.StringIO()):
            gate_run(".", "simv_tt", "gate_tb", "tt", None, 2)
            runner.assert_called_once_with(".", "tt", "./simv_tt", "-exitstatus", "+sdfverbose",
                                           "+trace=tt_events.log")
            with self.assertRaises(ValueError):
                gate_run(".", "simv_tt", "gate_tb", "tt", 3199, 2)
            for bad in (output.replace("=3200", "=0"), output.replace("cycles=2", "cycles=1"),
                        output.replace("10000", "9999"), output + "\n" + output):
                runner.return_value = bad
                with self.subTest(output=bad), self.assertRaises(ValueError):
                    gate_run(".", "simv_tt", "gate_tb", "tt", None, 2)

    def test_first_failure_survives_later_corners(self):
        cases = [(tag, None, 2) for tag in CORNERS]
        results = [self.log("tt"), SystemExit(3), self.log("ff"), SystemExit(7),
                   self.log("ss"), "PASS gate_tb period_ps=12000 expect_cycles=2 checked=10000"]
        with patch("vcs.run", side_effect=results) as runner, redirect_stdout(io.StringIO()), \
                redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as failed:
            run_gates(".", ["vcs"], "gate_tb", Path("build/gate/trial"), cases, True)
        self.assertEqual(failed.exception.code, 3)
        self.assertEqual([call.args[1] for call in runner.call_args_list],
                         ["compile_tt", "tt", "compile_ff", "ff", "compile_ss", "ss"])
