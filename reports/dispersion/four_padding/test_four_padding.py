"""Check the TT delay sums and the saved VCS probe matches."""

from collections import Counter
import json
import unittest

import analyze
from extract import receiver


class PaddingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.delays = analyze.build()

    def test_paths(self):
        self.assertEqual(analyze.as_csv(self.delays), (analyze.HERE / "delays.csv").read_text())
        self.assertEqual(analyze.maximum("0.025000:0.027000:0.029123"), 29123)
        for r in self.delays:
            if r["style"] == "registered":
                self.assertEqual(r["delay_cells"], 0)
                self.assertEqual(r["rise_fs"], r["wire_rise_fs"])
                self.assertEqual(r["fall_fs"], r["wire_fall_fs"])
        hybrid = {r["dot"]: r for r in self.delays if r["style"] == "hybrid" and r["bit"] == 8}
        self.assertEqual(hybrid["10"]["rise_fs"] - hybrid["11"]["rise_fs"], 182607)
        self.assertEqual(hybrid["10"]["fall_fs"] - hybrid["11"]["fall_fs"], 176095)

    def test_matching(self):
        rows = analyze.verify(self.delays)
        counts = Counter()
        for r in rows:
            counts[r["style"]] += int(r["rises"]) + int(r["falls"])
        self.assertEqual(counts, Counter({style: 708732 for style in analyze.CONFIG}))
        self.assertEqual(sum(int(r["d_events"]) for r in rows), 2752840)

    def test_probe_failures(self):
        event = "D 110 0\nC 200 0 0\nE 290\n"
        row = dict(driver="u/X", rise_fs=5, fall_fs=10)
        for probes in ({101: "0"}, {100: "1"}):
            with self.assertRaisesRegex(ValueError, "missing transition"):
                receiver(event, probes, row, 100)

    def test_rejected_guard(self):
        runs = json.loads((analyze.HERE / "sources.json").read_text())["runs"]
        bad, = [r for r in runs if r["status"]]
        self.assertEqual((bad["style"], bad["source"]), ("direct", 2))
        self.assertEqual(bad["errors"], ["d01_180_/D: launch 9304: D changed to 1 at capture -41231 fs"])


if __name__ == "__main__":
    unittest.main()
