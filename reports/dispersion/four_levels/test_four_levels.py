"""Check storage ages and routed TT pin envelopes on all four dots."""

from collections import Counter
import csv
import unittest

import analyze


def table(name):
    with (analyze.HERE / name).open() as stream:
        return list(csv.DictReader(stream))


class FourLevelsTest(unittest.TestCase):
    def test_exports(self):
        for name, contents in analyze.exports():
            with self.subTest(name=name):
                self.assertEqual((analyze.HERE / name).read_text(), contents)

    def test_cuts(self):
        rows = table("levels.csv")
        for design, widths in (("fw4_direct", []), ("fw4_mid21", [84]), ("pipe4", [188, 88, 60])):
            groups = [r for r in rows if r["design"] == design]
            step = 4 // (len(widths) + 1)
            for suffix, start in (("D", 0), ("Q", step)):
                banks = [r for r in groups if r["role"] in ("cut_" + suffix, "output_" + suffix)]
                self.assertEqual([int(r["pins"]) for r in banks], widths + [40])
                self.assertEqual([int(r["cycle"]) for r in banks], list(range(start, start + 4, step)))
            logic = [r for r in groups if r["role"] == "logic"]
            self.assertEqual(sum(int(r["pins"]) for r in logic), 4 * 238)
            self.assertEqual({int(r["depth"]) for r in logic}, set(range(1, 16)))
            for r in logic:
                self.assertEqual(int(r["cycle"]), step * (int(r["stage"]) - 1))

    def test_waves(self):
        groups = {(r["design"], r["stage"], r["role"], r["depth"]): r for r in table("levels.csv")}
        direct = groups["fw4_direct", "1", "logic", "10"]
        self.assertEqual((direct["span_ps"], direct["max_pin_span_ps"]), ("1728", "1296"))
        hybrid = {k[1:]: v for k, v in groups.items() if k[0] == "fw4_mid21"}
        for stage, counts in (("1", [52, 8]), ("2", [8, 20])):
            self.assertEqual([int(hybrid[stage, "logic", d]["pins"]) for d in ("7", "8")], counts)
        self.assertEqual([int(hybrid["1", role, ""]["span_ps"]) for role in ("cut_D", "cut_Q")],
                         [1200, 135])

    def test_padding_and_drives(self):
        pins = {(p["design"], p["pin"]): p for p in table("pins.csv")}
        strong = Counter(d for (d, _), p in pins.items()
                         if p["role"] == "logic" and p["kind"].endswith("_2"))
        self.assertEqual(strong, {"fw4_direct": 220})
        counts = Counter()
        for (design, pin), row in pins.items():
            if pin.endswith("/D"):
                src = pins[design, row["driver"]]
                self.assertEqual((src["cycle"], src["depth"]), (row["cycle"], row["depth"]))
                counts[design, row["role"]] += int(row["delay_cells"])
        self.assertEqual(counts, Counter({("fw4_direct", "output_D"): 760,
                                         ("fw4_mid21", "cut_D"): 376, ("fw4_mid21", "output_D"): 221}))
        bit0 = pins["fw4_direct", "d00_212_/D"]
        self.assertEqual((bit0["driver"], bit0["depth"], bit0["delay_cells"]),
                         ("d00_31_/X", "3", "14"))

    def test_missing_transition(self):
        data = {"internal.tsv": "q/Q 0.9 0.8 0.9 0.8\n",
                "paths.tsv": "pin\tsense\tedge\tlaunch\tarrival_ps\nd/D\tmin\trise\tq/Q\t1120\n"}
        pins = {"q/Q": dict(cycle=0), "d/D": dict(cycle=0)}
        with self.assertRaisesRegex(ValueError, "incomplete path coverage"):
            list(analyze.arrivals(pins, data))


if __name__ == "__main__":
    unittest.main()
