"""Reconstruct checked traces and verify the comparison tables offline."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import analyze


class Measurements(unittest.TestCase):
    def test_words(self):
        stream = analyze.stream()
        self.assertEqual(len(stream), 10_000)
        self.assertEqual(stream[1], (0xffffffff, 900))
        self.assertEqual(stream[129], (0x3c9ca0db, 279))
        masks = [a[1] ^ b[1] for a, b in zip(stream, stream[1:])]
        self.assertEqual(sum(mask.bit_count() for mask in masks), 44_392)
        self.assertEqual(Counter(mask.bit_count() for mask in masks),
                         {0: 78, 1: 202, 2: 794, 3: 1620, 4: 2438, 5: 2386,
                          6: 1551, 7: 710, 8: 196, 9: 24})

    def test_glitch_counts(self):
        groups = [[], [1000], [1000, 1500], [1100, 1400, 1800]]
        self.assertEqual(analyze.activity(groups),
                         dict(intervals=4, changed=2, multi_intervals=2, multi_fraction=0.5,
                              changed_multi=1, unchanged_multi=1))

    def test_interpolation(self):
        values = analyze.quantiles([10_000, 1_000, 2_000, 5_000])
        self.assertEqual(values["p50_ps"], 3.5)
        self.assertEqual(values["p95_ps"], 9.25)


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = analyze.load(analyze.HERE)
        cls.tables = analyze.tables(cls.cases)

    def test_summaries(self):
        with TemporaryDirectory() as temp:
            for name, rows in self.tables.items():
                if name == "words":
                    continue
                file = Path(temp) / f"{name}.csv"
                analyze.write_csv(file, rows)
                self.assertEqual(file.read_bytes(), (analyze.HERE / file.name).read_bytes(), name)

    def test_population(self):
        matched = [r for r in self.tables["cases"] if r["period_ps"] == 3444]
        self.assertEqual(len(matched), 9)
        for row in matched:
            self.assertEqual((row["intervals"], row["changed"], row["words"]), (99990, 44392, 9719))
            self.assertLessEqual(row["max_pin_span_ps"], row["span_ps"])
            self.assertLessEqual(row["worst_word_ps"], row["span_ps"])
        nine = [r for r in self.tables["nine"] if r["design"] == "compact_mix2"]
        self.assertEqual(Counter(r["missing_bit"] for r in nine), {2: 1, 6: 1, 8: 2, 9: 20})
        self.assertEqual(len(self.tables["nine"]), 9 * len(nine))

    def test_period_dependence(self):
        rows = self.tables["period_bits"]
        compact = [r for r in rows if r["design"] == "compact_mix2"]
        self.assertEqual(sum(r["identical"] for r in compact), 44392)
        low = [r for r in rows if r["design"] == "csax_low"]
        self.assertEqual([r["min_delta_ps"] for r in low], [244] * 4 + [0] * 6)
        self.assertEqual([r["max_delta_ps"] for r in low], [244] * 4 + [0] * 6)

    def test_tampered_event(self):
        case = next(c for c in self.cases if c["design"] == "compact_mix2")
        pin = next(p for p in case["report"]["pins"].values() if p["bit"] == 0)
        sums = [value for _, value in analyze.stream()]
        group = next(g for g in case["transitions"][0][1:] if g)
        group[-1] += 1
        try:
            with self.assertRaisesRegex(ValueError, "changed D or capture record"):
                analyze.check_pin(case, 0, pin, sums)
        finally:
            group[-1] -= 1


if __name__ == "__main__":
    unittest.main()
