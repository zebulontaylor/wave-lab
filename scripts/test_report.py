from hashlib import sha256
import unittest

from compare import LAB, compare, read, solve


class RoutedEvidenceTest(unittest.TestCase):
    def test_frozen_inputs_reproduce_every_row(self):
        directory = LAB / "reports/sky130"
        for block in read(directory / "routed.json"):
            inputs = {}
            for variant in ("pipe", "wave"):
                path = directory / (block[variant]["top"] + ".json")
                self.assertEqual(sha256(path.read_bytes()).hexdigest(),
                                 block[variant]["sha256"]["timing.json"])
                inputs[variant] = read(path)
            for row in block["scenarios"]:
                corner = row["corner"]
                with self.subTest(design=block["design"], scenario=corner):
                    self.assertEqual(compare(inputs["pipe"], inputs["wave"], corner), row)
                    data = inputs["wave"]
                    if corner != "all":
                        data = {**data, "corners": [c for c in data["corners"] if c["name"] == corner]}
                    result = row["wave_at_baseline"]
                    low = result["min_period_ps"]
                    high = result["max_period_ps"]
                    for period in (low - 1, low, high, high + 1):
                        self.assertEqual(solve(data, 2, period_ps=period)["feasible"],
                                         low <= period <= high)
