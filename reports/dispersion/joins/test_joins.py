"""Check the path counts, the enabling-set calculation and both skew endpoints."""

from collections import Counter
import csv
from fractions import Fraction
from itertools import combinations
import unittest

import fitted
from joins import A, B, DOT, GATE, HERE, OUTPUT, WITNESS, cases, paths, patterns, settle, shifts


class JoinTests(unittest.TestCase):
    def test_placement(self):
        self.assertEqual(OUTPUT, 474)
        self.assertEqual(GATE[OUTPUT]["args"], [464, 466])
        self.assertEqual(GATE[453]["args"], [442, 443, 440])
        loads = Counter(i for gate in GATE.values() for i in gate["args"])
        for i in (430, 433):
            self.assertEqual((GATE[i]["op"], GATE[i]["level"], loads[i]), ("sbuf", 11, 1))
        for mask, expected in ((A, [0, 2006, 0]), (B, [182, 1642, 182])):
            counts = paths(mask)
            self.assertEqual(sum(counts.values()), 2006)
            self.assertEqual([sum(counts[i, k] for i in DOT["inputs"]) for k in range(3)], expected)
            for i in DOT["inputs"]:
                self.assertEqual(counts[i, 0], counts[i, 2])

    def test_enabling_sets(self):
        # Check direct sorting of signed offsets against the assist-count recurrence.
        a = Fraction(2, 3)
        votes = set()
        for word in [WITNESS, *patterns.directed("dot4")]:
            bits = settle(word)
            vote = tuple(bits[i] for i in GATE[453]["args"])
            votes.add(vote)
            for mask in (A, B):
                for sign in (-1, 1):
                    outer, inner = (max, min) if sign > 0 else (min, max)
                    depth = [0] * 32
                    for node, gate in GATE.items():
                        pins = gate["args"]
                        sets = [pins]
                        if gate["op"] == "smaj":
                            sets = combinations([i for i in pins if bits[i] == bits[node]], 2)
                        depth.append((node in mask) + outer(inner(depth[i] for i in s) for s in sets))
                    self.assertEqual(shifts(bits, mask, [sign] * 32, a),
                                     [sign * a**h for h in depth])
                    exposed = vote[0] == bits[453] and len(set(vote)) > 1
                    expected = 1
                    if mask == B:
                        expected = 2 if sign < 0 else int(not exposed)
                    self.assertEqual(depth[OUTPUT], expected)
        self.assertEqual(len(votes), 8)
        self.assertEqual((HERE / "cases.csv").read_text(), cases())

    def test_shared_inputs(self):
        bits = settle(WITNESS)
        self.assertEqual([bits[i] for i in GATE[453]["args"]], [1, 0, 1])
        bit2_late = [1 if j == 2 else -1 for j in DOT["inputs"]]
        t = shifts(bits, set(), bit2_late, 1)
        self.assertEqual((t[442], t[455], t[456]), (1, -1, -1))
        for mask in (A, B):
            a = Fraction(2, 3)
            for i in DOT["inputs"]:
                late = [int(j == i) for j in DOT["inputs"]]
                self.assertEqual(shifts(bits, mask, late, a)[440], a)
            bounds = (0, 2 * a) if mask == A else (-a * (1 - a), 1 + a**2)
            for offsets, bound in zip(([-1] * 32, bit2_late), bounds):
                t = shifts(bits, mask, offsets, a)
                self.assertEqual(t[466] - t[464], bound)

    def test_fitted(self):
        self.assertEqual(len(fitted.dense(A)), 441)
        self.assertEqual(fitted.dense(A) ^ fitted.dense(B), {430, 433})
        data = fitted.table()
        self.assertEqual((HERE / "fitted.csv").read_text(), data)
        rows = list(csv.DictReader(data.splitlines()))
        self.assertEqual(len(rows), 48)
        self.assertEqual({r["launch"] for r in rows if r["clipped_nodes"]}, {"3", "7"})
        for row in rows:
            x, y = (float(row[f"rise_{i}_ps"]) for i in (464, 466))
            u, v = (float(row[f"width_{i}_ps"]) for i in (464, 466))
            self.assertAlmostEqual(float(row["skew_466_minus_464_ps"]), y - x, places=5)
            self.assertAlmostEqual(float(row["overlap_474_ps"]),
                                   min(x + u, y + v) - max(x, y), places=5)


if __name__ == "__main__":
    unittest.main()
