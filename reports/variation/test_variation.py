"""Exercise the period and signed phase grids on synthetic timing constraints."""

import unittest

from audit import fastest, probe, requirements


class ClockTest(unittest.TestCase):
    def test_strict_pulse_boundary(self):
        row = dict(early_fs=50000, late_fs=50000, offset_fs=1000)
        self.assertEqual(requirements({"internal": [row], "directional": [row]}),
                         {"internal": 24, "directional": 25})

    def test_recover_hold(self):
        limits = dict(setup=1810, hold=-950, pulse=700)
        self.assertIsNone(fastest(limits, 2, ceiling=1000))
        self.assertEqual(fastest(limits, 2, phase=True), (1000, -100, -100))
        self.assertEqual(fastest(limits, 1), (1900, 0, 0))

    def test_phase_cannot_separate_waves(self):
        limits = dict(setup=1810, hold=-950, pulse=700, internal=995)
        self.assertIsNone(fastest(limits, 2, phase=True, ceiling=1000))

    def test_one_cycle_hold(self):
        self.assertIsNone(fastest(dict(setup=0, hold=1, pulse=0), 1))

    def test_pulse_width(self):
        self.assertEqual(fastest(dict(setup=0, hold=0, pulse=889), 1), (1000, 0, 0))

    def test_probe_across_an_aperture(self):
        def pin(index, start, end):
            return dict(name=f"sample{index}/D:rise", early_ps=start, late_ps=end,
                        setup_ps=10, hold_ps=10)

        view = dict(endpoints=[pin(0, 500, 600), pin(1, 990, 1010)])
        sensor = dict(reference_ps=1000, uncertainty_ps=20, hold_cycles=8, corners={"tt": view})
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            probe(sensor, "tt", 95, 105)
        self.assertEqual(probe(sensor, "tt", 83, 83), [1, 1])
