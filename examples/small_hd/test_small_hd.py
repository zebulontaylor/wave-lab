"""Recheck the mixed-cell Hamming repair against the routed registered block."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
sys.path.insert(0, str(HERE.parents[1] / "reports/calibration"))
from audit import (ARITHMETIC, CLOCKS, SENSOR, WORKSPACE, autotune, check_clock_periods,
                   digest, measured, read, reference_periods)
from gate.check import reference


class SmallHD(unittest.TestCase):
    def test_original_and_repair(self):
        original, failed = (read(RESULTS / name) for name in ("original.json", "zero_slack.json"))
        self.assertEqual(original["sha256"]["timing.json"], digest(ARITHMETIC / "hd.json"))
        for table in (original, failed):
            self.assertFalse(table["feasible"])
            self.assertEqual(table["entries"], [])
        ss = failed["scenarios"]["ss"]
        self.assertEqual(ss["rejected_by"], "directional_pulse")
        self.assertGreater(ss["directional_min_period_ps"], ss["max_period_ps"])

        trial = read(RESULTS / "trial.json")
        hashes = trial["sha256"]
        self.assertEqual(hashes["small_hd.sv"], digest(WORKSPACE / "wave-array/rtl/small_hd.sv"))
        for name in ("timing.json", "summary.json", "plan.json", "equivalence.json"):
            self.assertEqual(hashes[name], digest(RESULTS / name))
        edit = read(RESULTS / "edit.json")
        self.assertEqual(edit["plan_sha256"], hashes["plan.json"])
        for proof, before, after in [(edit, "base.v", "mapped.v"),
                                     (read(RESULTS / "equivalence.json"), "mapped.v", "routed.v")]:
            self.assertTrue(proof["equivalent"])
            self.assertEqual((proof["base_sha256"], proof["edited_sha256"]), (hashes[before], hashes[after]))
        self.assertEqual((trial["delay_cells"], trial["area_um2"]), (16, 1071))
        pipe = read(ARITHMETIC / "results.json")["layouts"]["hd_pipe"]
        self.assertEqual(pipe["sha256"]["small_hd.sv"], hashes["small_hd.sv"])
        self.assertEqual(pipe["routed_area_um2"], 1172)
        periods = reference_periods(pipe, ARITHMETIC / "hd_pipe.json")
        self.assertEqual([periods[tag]["grid_ps"] for tag in measured.TAGS], [900, 600, 4300])

    def test_calibration_and_replay(self):
        table = autotune.audit(RESULTS / "table.json", RESULTS / "timing.json", RESULTS / "summary.json",
                               RESULTS / "directional.json", SENSOR, RESULTS / "manifest.json",
                               launch_inputs=RESULTS / "launch_inputs.json")
        check_clock_periods(table, read(CLOCKS))
        self.assertEqual([table["scenarios"][t]["point"]["period_ps"] for t in measured.TAGS], [900, 600, 3500])
        run = read(RESULTS / "measured.json")
        measured.verify(run, RESULTS, read(RESULTS / "timing.json"), read(SENSOR), table)
        spec = run["manifest"]["custom"]
        self.assertEqual(spec["manifest_sha256"], digest(WORKSPACE / "wave-eda/frontend/small_hd.json"))
        words = subprocess.check_output([sys.executable, "-B", HERE / "vectors.py"])
        self.assertEqual(spec["vectors_sha256"], sha256(words).hexdigest())
        pairs = [tuple(int(s, 16) for s in line.split()) for line in words.splitlines()[2:]]
        self.assertEqual(len(pairs), 10_000)
        self.assertTrue(all(reference("small_hd_pipe", word) == answer for word, answer in pairs))
        replay = read(RESULTS / "continuous.json")
        self.assertTrue(replay["passed"])
        for tag, case in run["cases"].items():
            row = replay["cases"][tag]
            self.assertTrue(row["passed"] and row["checked_vcs"] and row["launch_clocks_checked"])
            self.assertEqual(row["period_ps"], case["calibration"]["period_ps"])
            self.assertEqual(row["sdf_sha256"], case["annotation"]["sdf_sha256"])
            self.assertEqual(row["packed_vectors_sha256"], case["sha256"]["vectors.hex"])
            self.assertEqual((row["captures"], row["restart_captures"]), (80000, 32))
            self.assertEqual(row["cpu"]["transitions"], row["cuda"]["transitions"])
            for kind in ("calibration", "q", "stimulus"):
                self.assertEqual(row[kind + "_sha256"], run["evidence"][f"{tag}_{kind}.log"])
            for pin, stats in case["pins"].items():
                self.assertEqual(row["trace_sha256"][pin], run["evidence"][f"{tag}_bit{stats['bit']}_events.log"])
