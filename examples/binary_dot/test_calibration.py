"""Replay the saved route and clock decisions without OpenROAD or VCS."""

from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from vectors import lines

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
sys.path.insert(0, str(HERE.parents[1] / "reports/calibration"))
from audit import CLOCKS, PHYSICAL, SENSOR, WORKSPACE, autotune, check_clock_periods, digest, measured, read
from gate import custom

sys.path.insert(0, str(PHYSICAL / "scripts"))
from scripts.trial import windows


def clock_table(folder):
    return autotune.audit(folder / "table.json", folder / "timing.json", folder / "summary.json",
                          folder / "directional.json", SENSOR, folder / "manifest.json",
                          launch_inputs=folder / "launch_inputs.json")


class BinaryDotCalibration(unittest.TestCase):
    def test_balance(self):
        original = RESULTS / "original"
        rejected = clock_table(original)
        self.assertFalse(rejected["feasible"])
        self.assertEqual(rejected["entries"], [])
        for folder in (original, RESULTS):
            trial = read(folder / "trial.json")
            hashes = trial["sha256"]
            self.assertEqual(trial["bits"], [19, 4, 0])
            self.assertEqual(hashes["binary_dot.sv"], digest(HERE / "binary_dot.sv"))
            for name in ("summary.json", "timing.json", "equivalence.json"):
                self.assertEqual(hashes[name], digest(folder / name))
            proof = read(folder / "equivalence.json")
            self.assertTrue(proof["equivalent"])
            self.assertEqual(proof["base_sha256"], hashes["mapped.v"])
            self.assertEqual(proof["edited_sha256"], hashes["routed.v"])
            summary = read(folder / "summary.json")
            self.assertLessEqual(summary["sha256"].items(), hashes.items())
            bounds = windows(read(folder / "timing.json"), summary, 2)
            self.assertEqual(trial["windows"], bounds)
            self.assertFalse(bounds["all"]["feasible"])
            for corner in summary["corners"]:
                self.assertEqual(bounds[corner]["feasible"], folder == RESULTS)

        plan = read(RESULTS / "plan.json")
        edit = read(RESULTS / "edit.json")
        balanced = read(RESULTS / "trial.json")
        self.assertTrue(edit["equivalent"])
        self.assertEqual(edit["base_sha256"], read(original / "trial.json")["sha256"]["mapped.v"])
        self.assertEqual(edit["base_sha256"], plan["mapped_sha256"])
        self.assertEqual(edit["base_sha256"], balanced["sha256"]["base.v"])
        self.assertEqual(edit["edited_sha256"], balanced["sha256"]["mapped.v"])
        self.assertEqual(edit["plan_sha256"], digest(RESULTS / "plan.json"))
        self.assertEqual(edit["plan_sha256"], balanced["sha256"]["plan.json"])
        self.assertEqual(sum(e["count"] for e in plan["edits"]), balanced["delay_cells"])

    def test_closed_loop(self):
        gate = read(RESULTS / "manifest.json")
        with TemporaryDirectory() as temp:
            words = Path(temp) / "words.txt"
            words.write_text("\n".join(lines()) + "\n", encoding="ascii")
            spec, packed = custom.read(gate["top"], HERE / "binary_dot.json", words)
        self.assertEqual(spec, gate["custom"])
        self.assertEqual(sha256(packed).hexdigest(), gate["sha256"][custom.FILE])
        table = clock_table(RESULTS)
        check_clock_periods(table, read(CLOCKS))
        measured.verify(read(RESULTS / "measured.json"), RESULTS,
                        read(RESULTS / "timing.json"), read(SENSOR), table)

    def test_replay_uses_measured_traces(self):
        run = read(RESULTS / "measured.json")
        logs = run["evidence"]
        replay = read(WORKSPACE / "wave-eda/replay/results/auto_binary_dot.json")
        for tag, case in run["cases"].items():
            row = replay["cases"][tag]
            self.assertTrue(row["passed"] and row["checked_vcs"])
            self.assertEqual(row["period_ps"], case["calibration"]["period_ps"])
            self.assertEqual(row["sdf_sha256"], case["annotation"]["sdf_sha256"])
            self.assertEqual(row["packed_vectors_sha256"], case["sha256"]["vectors.hex"])
            self.assertEqual(row["alternate"]["mismatches"], case["other_epoch_mismatches"])
            self.assertEqual((row["captures"], row["restart_captures"]), (40000, 16))
            self.assertEqual(row["cpu"]["transitions"], row["cuda"]["transitions"])
            for kind in ("calibration", "q", "stimulus"):
                self.assertEqual(row[kind + "_sha256"], logs[f"{tag}_{kind}.log"])
            for pin, stats in case["pins"].items():
                self.assertEqual(row["trace_sha256"][pin], logs[f"{tag}_bit{stats['bit']}_events.log"])
