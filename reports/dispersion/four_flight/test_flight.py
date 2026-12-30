"""Check capture alignment, polarity bounds and the saved four-word witness."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from analyze import FIRST, HERE, T, WORDS, midpoint_bounds, receiver_events, summary


def read(name):
    with (HERE / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


class FlightTests(unittest.TestCase):
    def test_capture_windows(self):
        first = FIRST + 4 * T + 750_000
        times = [first - T - 1, first - T + 1, first - 1, first + 1, first + (WORDS - 1) * T + 1]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.log"
            path.write_text("".join(f"D {t} 0\n" for t in times))
            self.assertEqual(receiver_events(path, first),
                             [(3 * T + 750_001, 0), (4 * T + 749_999, 0), (3 * T + 750_001, 1)])
            path.write_text(f"D {first} 1\n")
            with self.assertRaisesRegex(ValueError, "edge collision"):
                receiver_events(path, first)

    def test_unknown_polarity(self):
        bounds = midpoint_bounds(752_016, 136_765, 297_351, [(57_000, 6_000), (100_000, 0)])
        self.assertEqual((bounds["earliest_lo_fs"], bounds["earliest_hi_fs"]), (2_549_367, 2_555_367))
        self.assertEqual((bounds["latest_lo_fs"], bounds["latest_hi_fs"]), (3_515_251, 3_558_251))
        self.assertIsNone(bounds["first_word"])
        self.assertIsNone(bounds["last_word"])
        with self.assertRaisesRegex(ValueError, "inconsistent midpoint"):
            midpoint_bounds(750_000, T, T, [(0, 0), (0, 0)])

    def test_unique_nets_and_aggregate_windows(self):
        pins = read("pins")
        windows = read("summary")
        self.assertEqual(len(pins), 584)
        for layout, count in (("fw4_mid21", 188), ("fw4_direct", 104)):
            for stream in ("standard", "stress"):
                rows = [r for r in pins if (r["layout"], r["stream"]) == (layout, stream)]
                self.assertEqual(len(rows), count)
                self.assertEqual(len({r["net"] for r in rows}), count)
                for row in rows:
                    for key in ("earliest_lo_fs", "earliest_hi_fs", "latest_lo_fs", "latest_hi_fs"):
                        row[key] = int(row[key])
                expected = [r for r in windows if (r["layout"], r["stream"]) == (layout, stream)]
                self.assertEqual([{k: str(v) for k, v in row.items()} for row in summary(rows)], expected)

    def test_four_word_overlap(self):
        witness = read("witness")
        self.assertEqual(len(witness), 16)
        for layout, expected in (("fw4_mid21", 876_735), ("fw4_direct", 773_311)):
            for stream in ("standard", "stress"):
                rows = [r for r in witness if (r["layout"], r["stream"]) == (layout, stream)]
                self.assertEqual([int(r["source_fs"]) for r in rows], [FIRST + n * T for n in range(4)])
                last_q = int(rows[3]["launch_q_last_fs"])
                first_clock = int(rows[0]["out_clock_first_fs"])
                self.assertLess(int(rows[0]["out_d_first_fs"]), last_q)
                self.assertLess(last_q, int(rows[0]["out_d_last_fs"]))
                self.assertEqual(first_clock - last_q, expected)
                self.assertEqual(int(rows[3]["overlap_fs"]), expected)
                if layout == "fw4_mid21":
                    self.assertLess(int(rows[0]["mid_clock_last_fs"]), last_q)


if __name__ == "__main__":
    unittest.main()
