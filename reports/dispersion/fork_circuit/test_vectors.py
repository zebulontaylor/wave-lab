"""Verify the operand sequence, settled pin references and directed paths."""

import csv
import gzip
import runpy
import unittest

import vectors
import wiring


class Vectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (vectors.HERE / "vectors.csv").open() as stream:
            cls.rows = list(csv.DictReader(stream))
        cls.words = vectors.words()

    def test_archive(self):
        expected = [{pin: str(value) for pin, value in row.items()} for row in vectors.rows()]
        self.assertEqual(self.rows, expected)
        self.assertEqual(len(self.words), 32)
        self.assertEqual(self.words[:3], (0, 0xffffffff, 0))
        stream = runpy.run_path(str(vectors.HERE.parent / "matched/analyze.py"))["stream"]()
        self.assertEqual(self.words[28:], tuple(word for word, _ in stream[96:100]))

    def test_joins(self):
        for row in self.rows:
            f, x, z = (int(row[p]) for p in ("_493_/Y", "_492_/X", "_491_/Y"))
            self.assertEqual(int(row["_510_/D"]), f ^ x ^ z)
            self.assertEqual(int(row["_511_/D"]), int((1 - f) + x + (1 - z) >= 2))
            self.assertEqual(int(row["_495_/Y"]), 1 - (x & (1 - f)))
            self.assertEqual(int(row["_496_/Y"]), int(x == f))
            self.assertEqual(int(row["_497_/Y"]), 1 - ((1 - z) & int(x == f)))

    def test_transitions(self):
        # Each tuple names the arriving launch, the flipped operand bit, and
        # all changing outputs at the joins and receivers.
        cases = [
            ((4, 5), 3, (493, 494, 495, 496, 498, 501, 510, 511)),
            ((7,), 3, (493, 494, 496, 498, 510)),
            ((9,), 11, (493, 494, 496, 498, 510)),
            ((11, 12), 11, (493, 494, 496, 497, 498, 501, 510, 511)),
            ((14, 15, 17, 18), 19, (493, 494, 495, 496, 498, 501, 510, 511)),
            ((20, 21), 15, (492, 496, 498, 510)),
            ((23,), 15, (491, 497, 498, 501, 510, 511)),
            ((25,), 3, (492, 493, 494)),
            ((27,), 3, (491, 492, 493, 494, 497, 498, 501, 510, 511)),
        ]
        outputs = {int(pin[1:4]): pin for pin in self.rows[0]
                   if pin.endswith(("/X", "/Y", "/D")) and int(pin[1:4]) >= 491}
        for launches, bit, expected in cases:
            for i in launches:
                with self.subTest(launch=i):
                    self.assertEqual(self.words[i] ^ self.words[i - 1], 1 << bit)
                    before, after = self.rows[i - 1:i + 1]
                    changed = tuple(n for n, pin in outputs.items() if before[pin] != after[pin])
                    self.assertEqual(changed, expected)

    def test_path_witnesses(self):
        # The zero-offset rows of the saturation sweep give the actual TT
        # path pins. Check the launch, every gate output and the final edge.
        cases = {
            ("_493_/Y", "min", "fall"): (4, set()),
            ("_493_/Y", "min", "rise"): (9, set()),
            ("_493_/Y", "max", "rise"): (14, {"_446_/Y", "_448_/Y"}),
            ("_493_/Y", "max", "fall"): (17, {"_446_/Y", "_447_/Y"}),
            ("_492_/X", "min", "rise"): (20, set()),
        }
        cells = wiring.inventory(wiring.inputs()[0])
        drivers = {net: f"{inst}/{pin}" for inst, (_, pins) in cells.items()
                   for pin, net in pins.items() if pin in ("X", "Y", "Q")}
        archive = vectors.HERE.parent / "saturation/paths.csv.gz"
        with gzip.open(archive, "rt") as stream:
            for row in csv.DictReader(stream):
                if (row["mode"], row["d493_ps"], row["d492_ps"]) != ("fixed", "0", "0"):
                    break
                key = row["pin"], row["sense"], row["edge"]
                if key not in cases:
                    continue
                i, side_changes = cases.pop(key)
                before, after = self.rows[i - 1:i + 1]
                launch, *outputs = row["path"].split()[::2]
                bit = (self.words[i] ^ self.words[i - 1]).bit_length() - 1
                self.assertEqual(launch, f"_{512 + bit}_/Q")
                changed = set()
                for pin in outputs:
                    self.assertNotEqual(before[pin], after[pin], pin)
                    inst = pin.split("/")[0]
                    for net in cells[inst][1].values():
                        driver = drivers[net]
                        if driver not in outputs and not driver.endswith("/Q"):
                            if before[driver] != after[driver]:
                                changed.add(driver)
                self.assertEqual(changed, side_changes, i)
                self.assertEqual(after[row["pin"]], "1" if row["edge"] == "rise" else "0")
        self.assertFalse(cases)


if __name__ == "__main__":
    unittest.main()
