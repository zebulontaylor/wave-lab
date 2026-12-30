import unittest
from unittest.mock import call, patch

from compare import compare, read, report, WORKSPACE


def point(early, late):
    return {"name": "D", "early_ps": early, "late_ps": late, "setup_ps": 0, "hold_ps": 0}


class ComparisonTest(unittest.TestCase):
    @patch("compare.load_top")
    def test_compact_original_and_matched_cuts(self, load):
        root = WORKSPACE / "wave-lab/reports"
        wave = root / "calibration/tile_cm2700"
        cut = root / "calibration/compact_cut15"
        original = root / "arithmetic"
        for base, folder, minimum in ((None, original, 3968), ("tiledcompact", cut, 2974)):
            with self.subTest(base=base):
                pipe = ((read(cut / "timing.json"), read(cut / "summary.json")) if base else
                        (read(original / "tiled_pipe.json"), read(original / "results.json")["layouts"]["tiled_pipe"]))
                load.reset_mock()
                load.side_effect = [pipe, (read(wave / "timing.json"), read(wave / "summary.json"))]
                result = report("tiledcompact", True, wave, base, folder)
                self.assertEqual(load.call_args_list, [call(base or "tiled", "pipe", True, folder),
                                                       call("tiledcompact", "wave", True, wave)])
                tt, = [s for s in result["scenarios"] if s["corner"].startswith("tt_")]
                self.assertEqual(tt["pulse"]["baseline_ps"], minimum)

    def test_compact_requires_a_matching_registered_reference(self):
        for design, baseline in (("dot4compact", "tiled"), ("tiledcompact", "dot4cut")):
            with self.subTest(design=design), self.assertRaisesRegex(ValueError, "same function"):
                report(design, True, baseline_design=baseline)

    def test_separate_feasible_windows_can_have_empty_intersection(self):
        wave = {"uncertainty_ps": 0, "corners": [
            {"name": "fast", "endpoints": [point(5, 8)]},
            {"name": "slow", "endpoints": [point(9, 16)]}
        ]}
        for corner in ("fast", "slow"):
            row = compare(wave, wave, corner)
            self.assertTrue(row["wave_midpoint"]["feasible"])
            self.assertFalse(row["wave_at_baseline"]["feasible"])
        row = compare(wave, wave, "all")
        self.assertIsNone(row["wave_midpoint"])
        self.assertEqual(row["wave_at_baseline"]["min_period_any_phase_ps"], 11)

    def test_internal_collision_even_at_matched_rate(self):
        fixture = WORKSPACE / "wave-eda/timing/examples/collision.json"
        wave = read(fixture)
        pipe = {"uncertainty_ps": 0, "corners": [
            {"name": c["name"], "endpoints": [point(10, 525)]} for c in wave["corners"]]}
        result = compare(pipe, wave, "all")["wave_at_baseline"]
        self.assertEqual(result["worst_check"], "internal")
        self.assertEqual(result["checks"]["internal"]["slack_ps"], -35)

    def test_invalid_baseline_fails(self):
        bad = {"uncertainty_ps": 20, "corners": [
            {"name": "fast", "endpoints": [point(5, 8)]}]}
        with self.assertRaisesRegex(ValueError, "baseline fails hold"):
            compare(bad, bad, "all")

    def test_pulse_can_close_a_data_window(self):
        data = {"uncertainty_ps": 0, "corners": [
            {"name": "tt", "endpoints": [point(5, 8)]}]}
        pipe = {"corners": {"tt": {"pulse": {"min_period_ps": 9}}}}
        wave = {"corners": {"tt": {"pulse": {"min_period_ps": 6}}}}
        row = compare(data, data, "tt", pipe, wave)
        self.assertTrue(row["wave_at_baseline"]["window_feasible"])
        pulse = row["pulse"]
        self.assertFalse(pulse["feasible"])
        self.assertEqual((pulse["lower_ps"], pulse["upper_ps"]), (6, 5))
        self.assertEqual(pulse["baseline_ps"], 9)
        self.assertEqual(pulse["wave_at_baseline"]["evaluated_period_ps"], 9)
