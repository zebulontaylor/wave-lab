"""Check matched events, range definitions and rejection of damaged traces."""

import unittest

import analyze


class Dispersion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = analyze.tables()

    def test_adder_phase_and_flight_time(self):
        for fast, expected in (("on", (4.6149, 14.5473, 67.9208)), ("off", (59.9312, 82.2852, 22.4394))):
            rows = [r for r in self.tables["adder"] if r["corner"] == "tt" and r["fast"] == fast]
            self.assertEqual(len(rows), 21)
            pair = [r for r in rows if r["launch"] in (2, 5)]
            self.assertEqual({r["phase_ps"] for r in pair}, {20, 80})
            shifts = []
            for bit in ("s0", "s1", "s2"):
                early, late = [r for r in pair if r["bit"] == bit]
                shift = late["arrival_ps"] - early["arrival_ps"]
                self.assertAlmostEqual(late["latency_ps"] - early["latency_ps"], shift - 60)
                shifts.append(shift)
            arrival = analyze.span([r["arrival_ps"] for r in pair])
            flight = analyze.span([r["latency_ps"] for r in pair])
            self.assertEqual((round(max(shifts), 4), arrival, flight), expected)

    def test_majority_split_survives_matching_output_polarity(self):
        for corner in ("tt", "ff", "ss"):
            rows = [r for r in self.tables["votes"] if r["corner"] == corner]
            self.assertEqual({(r["a"], r["b"]) for r in rows}, {(a, b) for a in range(4) for b in range(4)})
            for r in rows:
                a, b = r["a"], r["b"]
                count = (a >> 1) + (b >> 1) + (a & b & 1)
                self.assertEqual((r["votes"], r["carry"]), (max(count, 3 - count), (a + b) >> 2))
                self.assertAlmostEqual(r["ready_ps"] + r["delay_ps"], r["gen_ps"])
            for carry in (0, 1):
                unanimous = [r["delay_ps"] for r in rows if r["carry"] == carry and r["votes"] == 3]
                split = [r["delay_ps"] for r in rows if r["carry"] == carry and r["votes"] == 2]
                self.assertLess(max(unanimous), min(split))
            stage = next(r for r in self.tables["levels"] if r["corner"] == corner and r["level"] == 9)
            self.assertEqual(stage["max_node_span_ps"], analyze.span([r["gen_ps"] for r in rows]))

    def test_routed_contraction_and_growth(self):
        for fast, expected in (("on", (15.5608, 6.3764, 33.5605, 61.8541)),
                               ("off", (15.4076, 18.2622, 32.359, 83.4097))):
            rows = [r for r in self.tables["macro"] if r["fast"] == fast]
            self.assertEqual(len(rows), 92)
            shifts, ranges = [], []
            for level in (0, 5):
                stage = [r for r in rows if r["level"] == level]
                shifts.append(max(abs(r["shift_ps"]) for r in stage))
                ranges.append(analyze.span([r[k] for r in stage for k in ("early_ps", "late_ps")]))
            self.assertEqual((*shifts, *ranges), expected)
            self.assertGreater(ranges[1] - ranges[0], 4 * 4)

    def test_tile_pairs_and_scope(self):
        for fast, expected in (("on", (2.517, 2.916)), ("off", (52.623, 52.864))):
            rows = [r for r in self.tables["tile"] if r["fast"] == fast]
            self.assertEqual(len(rows), 176)
            for r in rows:
                self.assertAlmostEqual(r["loaded_ps"] - r["reference_ps"], r["gap_ps"])
                self.assertAlmostEqual(r["gap_ps"] - r["tap_gap_ps"], r["relative_gap_ps"])
            outputs = [r for r in rows if r["level"] == 16]
            self.assertEqual({r["launch"] for r in outputs}, set(range(4)))
            self.assertEqual({(r["loaded_node"], r["reference_node"]) for r in outputs}, {(1964, 1991)})
            gaps = [r["gap_ps"] for r in outputs]
            self.assertEqual((min(gaps), max(gaps)), expected)
        stages = [r for r in self.tables["tile_levels"] if r["corner"] == "tt"]
        self.assertEqual(sum(r["cells"] for r in stages), 2000)
        self.assertEqual((stages[-1]["root_span_ps"], stages[-1]["local_span_ps"]), (65.392, 61.57))

    def test_missing_or_bad_pulse_is_not_silently_reassigned(self):
        report = analyze.read("review/phase_tile_grouped.json")
        case = report["cases"]["off_loaded"]
        samples = analyze.read("review/tile_samples.json")
        case["failure"]["wrong_rails"]["1964"] = [0, 1, 0]
        with self.assertRaisesRegex(ValueError, "failed pulse"):
            list(analyze.tile_rows(report, samples))
        trace = analyze.read("tile/grouped/tile.json")
        trace["edges"]["t1964"]["rise_ps"].pop()
        with self.assertRaises(ValueError):
            list(analyze.tile_levels("tt", trace))


if __name__ == "__main__":
    unittest.main()
