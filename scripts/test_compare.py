import unittest

from compare import compare, read, WORKSPACE


def point(early, late):
    return {"name": "D", "early_ps": early, "late_ps": late, "setup_ps": 0, "hold_ps": 0}


class ComparisonTest(unittest.TestCase):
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
