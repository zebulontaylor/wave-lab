"""Check the routed arrivals and their links to the compiler's register chains."""

import csv
import unittest

import analyze


def rows(folder, name):
    with (folder / name).open() as stream:
        return list(csv.DictReader(stream))


class PipelineTimingTest(unittest.TestCase):
    def test_exports(self):
        for name, contents in analyze.exports():
            with self.subTest(name=name):
                self.assertEqual((analyze.HERE / name).read_text(), contents)

    def test_register_names_and_ages(self):
        compiler = analyze.HERE.parent / "compiler"
        bits = {row["node"]: row["bit"] for row in rows(compiler, "nodes.csv")}
        expected = {}
        for assignment in rows(compiler, "assignments.csv"):
            node = assignment["node"]
            for bank, reg in enumerate(assignment["registers"].split(), int(assignment["stage"])):
                expected[assignment["variant"], reg + "/D"] = node, bits[node], bank
        actual = {(p["design"], p["pin"]): (p["node"], p["bit"], int(p["bank"]))
                  for p in rows(analyze.HERE, "pins.csv")
                  if p["corner"] == "tt" and p["dot"] == "d00" and not p["result"]}
        self.assertEqual(actual, expected)

    def test_shared_and_forwarded_bits(self):
        pins = {p["pin"]: p for p in rows(analyze.HERE, "pins.csv")
                if p["design"] == "pipe3" and p["corner"] == "tt"}
        shared = pins["m1_49/D"]
        self.assertEqual(shared["loads"], "d00_74_/A d00_76_/B1")
        self.assertEqual((shared["early_ps"], shared["late_ps"]), ("1000", "1842"))
        chain = [pins[pin] for pin in ("m1_33/D", "m2_15/D", "d00_212_/D")]
        self.assertEqual({p["bit"] for p in chain}, {"223"})
        self.assertEqual([p["span_ps"] for p in chain], ["486", "11", "10"])
        self.assertEqual([p["driver"] for p in chain], ["d00_31_/X", "m1_33/Q", "m2_15/Q"])
        self.assertEqual(chain[-1]["result"], "sums[0]")

    def test_incomplete_or_repeated_edges(self):
        pins = {"m1_0/D": {"bank": 1}}
        rise = dict(name="m1_0/D:rise", early_ps=10, late_ps=100)
        with self.assertRaisesRegex(ValueError, "missing or extra"):
            list(analyze.arrivals(dict(name="tt", endpoints=[rise]), pins, [], 20))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            list(analyze.arrivals(dict(name="tt", endpoints=[rise, rise]), pins, [], 20))


if __name__ == "__main__":
    unittest.main()
