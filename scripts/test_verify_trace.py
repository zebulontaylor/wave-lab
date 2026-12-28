import unittest

from verify_trace import inspect


class TraceTest(unittest.TestCase):
    def check(self, text):
        return inspect(text.splitlines(), {"0": (60, 10), "1": (30, 5)}, 1, 2)

    def test_absolute_time_beyond_32_bits(self):
        r = self.check("D 4294967296 0\nC 4294967396 0 0\nD 4294967426 1\nC 4294968396 1 1\nE 4294968406")
        self.assertEqual(r["captures"], 2)

    def test_errors_cannot_hide_behind_correct_bit(self):
        valid = "D 0 0\nC 100 0 0\nD 500 1\nC 1100 1 1\nE 1200"
        for bad in (valid.replace("C 100", "D 80 1\nD 90 0\nC 100"),
                    valid.replace("D 500", "D 100"), valid.replace("D 500", "D 104"),
                    valid.replace("D 500 1", "D 500 x"), valid.replace("1 1\nE", "0 1\nE"),
                    valid.replace("E 1200", "E 1102"), valid.replace("C 1100", "C 1101")):
            with self.subTest(trace=bad), self.assertRaises(ValueError):
                self.check(bad)
