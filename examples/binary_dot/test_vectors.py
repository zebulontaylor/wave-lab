import unittest

from vectors import lines


class BinaryDotVectors(unittest.TestCase):
    def test_words(self):
        rows = list(lines())
        self.assertEqual(rows, list(lines()))
        self.assertEqual(rows[:2], ["launch a:8 b:8 bias:3", "capture result:4"])
        self.assertEqual(len(rows[2:]), 10_000)
        self.assertEqual([row.split()[1] for row in rows[2:6]], ["0", "f", "7", "8"])

        coverage = set()
        for row in rows[2:]:
            self.assertRegex(row, r"^[0-7][0-9a-f]{4} [0-9a-f]$")
            word, result = (int(field, 16) for field in row.split())
            a, b, bias = word & 255, (word >> 8) & 255, word >> 16
            count = sum((a >> i & 1) == (b >> i & 1) for i in range(8))
            self.assertEqual(result, count + bias, row)
            coverage.add((count, bias))
        self.assertEqual(len(coverage), 9 * 8)
