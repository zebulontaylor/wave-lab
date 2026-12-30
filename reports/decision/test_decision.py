import unittest

import check as audit


class DecisionTest(unittest.TestCase):
    def test_archive(self):
        result = audit.report()
        self.assertEqual(result, audit.read(audit.HERE / "comparison.json"))
        self.assertEqual(result["core_um2"][audit.PIPE], result["core_um2"][audit.WAVE])
        self.assertLess(result["fastest"]["tt"]["spare_um2"], 0)
        self.assertGreater(result["fastest"]["ss"]["spare_um2"], 0)
        self.assertEqual(result["grouped"]["fast"]["rate"]["wins"], 9)
        self.assertEqual(result["grouped"]["margin"]["rate"]["wins"], 6)

    def test_different_route(self):
        rows = audit.read(audit.HERE / "rows.json")
        with self.assertRaisesRegex(ValueError, "another route"):
            audit.core(rows[audit.WAVE], rows[audit.REJECT])

    def test_unequal_skew_budget(self):
        data = audit.read(audit.VALID / audit.WAVE / "bounds.json")
        data["clock"]["skew_ps"] = 0
        with self.assertRaisesRegex(ValueError, "variation policy"):
            audit.guarded_grid(data, {}, 2)

    def test_strict_break_even(self):
        # Two copies exactly pay for the common monitor. The third earns a gain.
        self.assertEqual(audit.sharing(10, 12, 14, 10, 0, 4, 0)["break_even_n"], 3)
        self.assertIsNone(audit.sharing(10, 12, 12, 10, 0, 4, 0)["break_even_n"])
        self.assertEqual(audit.sharing(10453, 11184, 13500, 12700, 8712, 2869, 164)["break_even_n"], 10)
