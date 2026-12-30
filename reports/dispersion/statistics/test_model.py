import csv
from math import sqrt
import unittest

import model


class TimingNoise(unittest.TestCase):
    def test_operating_point(self):
        self.assertAlmostEqual(model.STABLE, -27.4229554363)
        self.assertAlmostEqual(model.PULSE.hop, 53.8385813335)
        self.assertAlmostEqual(model.GAIN, 0.4981)

    def test_common_shift(self):
        for gain in (1, model.GAIN):
            for length in (1, 6, 36):
                self.assertEqual(model.deviation(length, gain, 1, 1, 1),
                                 (length, 0, 0))
                self.assertEqual(model.deviation(length, gain, 1, 1, 0),
                                 (sqrt(length), 0, 0))

    def test_crossover(self):
        for length in (2, 6, 36):
            for rho in (-1, 0, 1):
                for coherence in (0, 0.5, 1):
                    limit = model.crossover(length, rho, coherence)
                    wave = model.deviation(length, 1, limit, rho, coherence)[0]
                    below, at, above = (
                        model.deviation(length, model.GAIN, ratio, rho, coherence)[0]
                        for ratio in (limit - 0.01, limit, limit + 0.01)
                    )
                    self.assertLess(below, wave)
                    self.assertAlmostEqual(at, wave)
                    self.assertGreater(above, wave)

    def test_sampled_curves(self):
        with (model.HERE / "curves.csv").open() as source:
            rows = list(csv.DictReader(source))
        self.assertEqual(len(rows), len(model.CASES) * len(model.ARCHITECTURES) * model.STAGES)
        for row in rows:
            name = row["architecture"]
            gain, section = model.ARCHITECTURES[name]
            length = 1 + (int(row["stage"]) - 1) % section
            self.assertEqual(length, int(row["section_hops"]))
            case = tuple(float(row[key]) for key in ("hop_rms_ps", "rho", "coherence"))
            expected = model.deviation(length, gain, *case)
            for metric, theory in zip(model.METRICS, expected):
                if metric == "phase" and name == "registered":
                    self.assertEqual(row["phase_sd_ps"], "")
                    self.assertEqual(row["phase_mc_ps"], "")
                    continue
                self.assertAlmostEqual(float(row[f"{metric}_sd_ps"]), theory, places=6)
                self.assertAlmostEqual(float(row[f"{metric}_mc_ps"]), theory,
                                       delta=0.015 * theory)

    def test_interpolated_endpoint(self):
        with (model.HERE / "nonlinear.csv").open() as source:
            rows = list(csv.DictReader(source))
        self.assertEqual(len(rows), len(model.CASES))
        for row, case in zip(rows, model.CASES):
            expected = model.deviation(model.STAGES, model.GAIN, *case)
            for metric, theory in zip(("arrival", "phase"), expected):
                self.assertAlmostEqual(float(row[f"{metric}_sd_ps"]), theory,
                                       delta=0.015 * theory)


if __name__ == "__main__":
    unittest.main()
