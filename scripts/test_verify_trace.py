import unittest

from verify_trace import inspect


class TraceTest(unittest.TestCase):
    def check(self, text):
        return inspect(text.splitlines(), {"0": (60, 10), "1": (30, 5)}, 1, 2)

    def test_absolute_time_beyond_32_bits(self):
        r = self.check("D 4294967296 0\nC 4294967396 0 0\nD 4294967426 1\nC 4294968396 1 1\nE 4294968406")
        self.assertEqual(r["captures"], 2)

    def test_irregular_clock_requires_exact_edges_and_setup(self):
        rows = ["D 0 0", "C 100 0 0", "D 500 1", "C 1100 1 1", "C 2143 2 1", "E 2200"]
        margins = {"0": (60, 10), "1": (30, 5)}
        edges = [100, 1100, 2143]
        result = inspect(rows, margins, None, 3, expected_edges_fs=edges)
        self.assertEqual(result["last_capture_fs"], 2143)
        for schedule in (None, edges[:2], [100, 100, 2143], [100, 1100, 2143.0],
                         [101, 1100, 2143], [100, 1101, 2143], [100, 1100, 2142]):
            with self.subTest(schedule=schedule), self.assertRaises(ValueError):
                inspect(rows, margins, None, 3, expected_edges_fs=schedule)
        with self.assertRaises(ValueError):
            inspect(rows, margins, 1, 3, expected_edges_fs=edges)
        rows[2] = "D 1099 1"
        with self.assertRaisesRegex(ValueError, "D changed"):
            inspect(rows, margins, None, 3, expected_edges_fs=edges)

    def test_errors_cannot_hide_behind_correct_bit(self):
        valid = "D 0 0\nC 100 0 0\nD 500 1\nC 1100 1 1\nE 1200"
        for bad in (valid.replace("C 100", "D 80 1\nD 90 0\nC 100"),
                    valid.replace("D 500", "D 100"), valid.replace("D 500", "D 104"),
                    valid.replace("D 500 1", "D 500 x"), valid.replace("1 1\nE", "0 1\nE"),
                    valid.replace("E 1200", "E 1102"), valid.replace("C 1100", "C 1101")):
            with self.subTest(trace=bad), self.assertRaises(ValueError):
                self.check(bad)
