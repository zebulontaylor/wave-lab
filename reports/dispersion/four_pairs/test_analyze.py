"""Verify both receiver metrics from the archived intervals."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

import analyze


class ReceiverSpreads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = analyze.load()

    def test_nearest_rank(self):
        q = analyze.quantiles(np.arange(1, 1001)[::-1])
        self.assertEqual([q[p] for p in (1, 50, 99, 99.9, 100)], [10, 500, 990, 999, 1000])

    def test_matched_dots(self):
        for stream, sample in self.data.items():
            changes = analyze.changed(sample)
            eligible = np.sum(changes, axis=2) >= 2
            measured = analyze.spreads(sample)
            for layout in analyze.LAYOUTS:
                trace = sample[layout]
                final = measured[layout]["final_fs"]
                activity = measured[layout]["activity_fs"]
                self.assertTrue(np.all(activity >= final))
                # Cross-check every eligible dot against its individual receiver intervals.
                for index, (launch, dot) in enumerate(zip(*np.nonzero(eligible))):
                    last = trace["last_fs"][launch, dot]
                    arrivals = last[changes[launch, dot]]
                    first = trace["first_fs"][launch, dot]
                    self.assertEqual(final[index], arrivals.max() - arrivals.min(), (stream, layout, launch, dot))
                    self.assertEqual(activity[index], last.max() - first[first > 0].min())

    def test_pulse_on_unchanged_bits(self):
        sample = self.data["standard"]
        index, dot = 8454, 2
        self.assertEqual(sample["sums"][index:index + 2, dot].tolist(), [278, 258])
        self.assertEqual(sample["mid21"]["count"][index, dot].tolist(), [0, 0, 1, 0, 1, 2, 2, 2, 2, 0])
        eligible = analyze.changed(sample).sum(axis=2) >= 2
        offset = np.count_nonzero(eligible[:index]) + np.count_nonzero(eligible[index, :dot])
        measured = analyze.spreads(sample)["mid21"]
        self.assertEqual(measured["final_fs"][offset], 22866)
        self.assertEqual(measured["activity_fs"][offset], 1034548)

    def test_tables(self):
        # Export also checks the four exact published summaries.
        with TemporaryDirectory() as temp:
            out = Path(temp)
            analyze.export(out)
            for path in out.glob("*.csv"):
                self.assertEqual(path.read_bytes(), (analyze.HERE / path.name).read_bytes(), path.name)


if __name__ == "__main__":
    unittest.main()
