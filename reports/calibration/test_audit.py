"""Tampering with a run should fail even if the pin summary hash is refreshed."""

from copy import deepcopy
import unittest

import audit
from audit import FIRST, HERE, SENSOR, gate_run, measured, read


class TestArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = audit.audit()
        cls.folder = HERE / cls.results["selected"]
        cls.feedback = read(cls.folder / "measured.json")
        cls.table = read(cls.folder / "table.json")
        cls.timing = read(cls.folder / "timing.json")
        cls.sensor = read(SENSOR)

    def test_evidence_classes(self):
        first = self.results["layouts"][FIRST]
        self.assertIn("fixed", first)
        self.assertIn("measured", first)
        self.assertFalse(first["windows"]["all"]["feasible"])
        self.assertEqual(set(self.feedback["cases"]), {"tt", "ff", "ss"})
        self.assertEqual({c["calibration"]["clk_code"] for c in self.feedback["cases"].values()}, {1, 2, 3})
        self.assertEqual([self.results["registered"][c]["grid_ps"] for c in measured.TAGS], [4000, 2400, 18300])

    def test_rejected_window(self):
        folder = HERE / "tile_mix2x2"
        layout = self.results["layouts"][folder.name]
        self.assertTrue(all(layout["windows"][c]["feasible"] for c in audit.CORNERS))
        self.assertEqual(read(folder / "table.json")["entries"], [])

    def test_wrong_plan_or_proof(self):
        ref = read(audit.ARITHMETIC / "results.json")["layouts"]
        bad = deepcopy(self.results["layouts"][FIRST])
        bad["proofs"]["edit"]["equivalent"] = False
        with self.assertRaisesRegex(ValueError, "edit proof"):
            audit.audit_layout(HERE, FIRST, bad, ref)
        bad["sha256"]["plan.json"] = "1" * 64
        with self.assertRaisesRegex(ValueError, "changed plan"):
            audit.audit_layout(HERE, FIRST, bad, ref)

    def reject(self, mutate):
        run = deepcopy(self.feedback)
        mutate(run["cases"]["tt"])
        run["evidence"]["pin_checks.json"] = gate_run.json_digest(run["cases"])
        with self.assertRaises(ValueError):
            measured.verify(run, self.folder, self.timing, self.sensor, self.table)

    def test_wrong_clock(self):
        self.reject(lambda case: case["calibration"].update(period_ps=4000))
        self.reject(lambda case: case["calibration"].update(clk_code=1))
        self.reject(lambda case: case["calibration"].update(lock_fs=0))
        self.reject(lambda case: case["calibration"].update(drain_cycles=2))

    def test_wrong_probe(self):
        self.reject(lambda case: case["calibration"]["samples"][1].update(taps=0))
        self.reject(lambda case: case["calibration"]["samples"].pop())
        self.reject(lambda case: case["sensor_pins"]["sample1"].update(first_capture_fs=0))

    def test_wrong_launch(self):
        self.reject(lambda case: case.update(words=9999))
        self.reject(lambda case: case.update(other_epoch_mismatches=0))
        self.reject(lambda case: case.update(expected_latency=1))
        self.reject(lambda case: next(iter(case["pins"].values())).update(first_capture_fs=0))
        self.reject(lambda case: next(iter(case["pins"].values()))["margins_fs"].update({"1": [0, 0]}))

    def test_wrong_delay_file(self):
        self.reject(lambda case: case["sha256"].update({"sensor_tt.sdf": "0" * 64}))

    def test_matching_kernel_in_compact_cut(self):
        cut = self.results[audit.CUT]
        self.assertEqual(cut["tile_map"]["kernel_sha256"],
                         self.results["layouts"]["tile_cm3100"]["tile_map"]["kernel_sha256"])
        self.assertEqual(cut["flops"], 164)
        self.assertEqual([cut["periods"][tag]["grid_ps"] for tag in measured.TAGS], [3000, 1900, 12800])
        cases = read(HERE / audit.CUT / "fixed.json")["cases"]
        self.assertTrue(all(len(case["pins"]) == 40 for case in cases.values()))

    def test_bridge_pulse_is_independent_of_full_period(self):
        blocks = read(audit.CLOCKS)
        row = self.table["scenarios"]["ss"]
        p = row["point"]
        floor = 2 * p["short_half_ps"] + 1
        self.assertLess(floor, p["short_ps"])
        blocks["wave_clock_bridge"]["corners"][row["corner"]]["0"]["pulse_floor_ps"] = floor
        with self.assertRaisesRegex(ValueError, "wave_clock_bridge"):
            audit.check_clock_periods(self.table, blocks)

    def test_variant_tables_cannot_be_interchanged(self):
        folder = HERE / "tile_cm3100"
        table = read(folder / "ocv/table.json")
        self.assertEqual(table["ocv_ppm"], 50000)
        self.assertEqual(table["skew_ps"], 20)
        nominal = read(folder / "table.json")
        self.assertEqual(table["sha256"]["routed.v"], nominal["sha256"]["routed.v"])
        self.assertNotEqual(table["entries"], nominal["entries"])
        with self.assertRaises(ValueError):
            measured.verify(read(folder / "ocv/measured.json"), folder, read(folder / "timing.json"),
                            self.sensor, nominal)

    def test_nominal_launch_hold_failure_disqualifies_table(self):
        skew = self.results["layouts"]["tile_cskew2"]
        self.assertNotIn("table", skew)
        folder = HERE / "tile_cskew2"
        bad = dict(skew, table=skew["launch_rejection"])
        with self.assertRaisesRegex(ValueError, "launch result"):
            audit.verify_inputs(folder, bad, read(folder / "table.json"))

    def test_preserved_comparisons(self):
        captured = self.results["layouts"]
        self.assertEqual({name for name, row in captured.items() if "measured" in row},
                         {"tile_joint2", "tile_clone_robust", "tile_cm2700", "tile_cm3100", "tile_cskew1"})
        self.assertEqual(set(self.results["dots"]), {"mix4", "compact_mix1"})
        self.assertIn("fixed", captured["tile_area52"])
        self.assertIn("fixed", captured["tile_cskew2"])
        self.assertTrue(all(c["expected_latency"] == 1 for c in
                            read(HERE / "tile_cm3100/fallback.json")["cases"].values()))
