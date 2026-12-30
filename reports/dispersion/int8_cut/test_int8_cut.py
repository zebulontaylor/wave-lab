"""Check the saved compiler decision and physical bank wiring without EDA tools."""

from collections import Counter
import csv
from importlib.util import find_spec
import io
import json
import unittest

import analyze
import recover


class TestInt8Cut(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = dict(analyze.exports())
        cls.rows = {name: list(csv.DictReader(io.StringIO(content)))
                    for name, content in cls.tables.items()}

    def test_exports(self):
        for name, content in self.tables.items():
            with self.subTest(name=name):
                self.assertEqual((analyze.HERE / name).read_text(), content)

    def test_rank_and_depth(self):
        trials = self.rows["trials.csv"]
        seeds = self.rows["cuts.csv"]
        self.assertEqual(len(trials), 80)
        self.assertEqual([row["width"] for row in seeds], ["36", "36", "29", "29", "25", "25", "23", "23"])
        self.assertEqual([row["trial"] for row in trials[:3]], ["72", "73", "56"])
        fastest = min(trials, key=lambda t: int(t["period_ps"]))
        self.assertEqual((fastest["trial"], fastest["period_ps"]), ("69", "1959"))
        self.assertEqual(trials[0]["period_ps"], "1967")
        nodes = self.rows["nodes.csv"]
        self.assertEqual(Counter(r["stage"] for r in nodes if r["net"].startswith("n")),
                         {"0": 436, "1": 39})
        self.assertEqual(sum(int(r["straight"]) for r in nodes), 30)
        self.assertEqual(sum(int(r["straight"]) for r in self.rows["selected.csv"]), 16)
        sweep = self.rows["horizontal.csv"]
        self.assertEqual(len(sweep), 26)
        self.assertEqual([r["level"] for r in sweep if max(int(r["depth0"]), int(r["depth1"])) <= 14],
                         ["13", "14"])

    def test_crossing_branches(self):
        edges = self.rows["edges.csv"]
        self.assertEqual(sum(int(r["crossing"]) for r in edges), 39)
        self.assertEqual({r["target"]: r["crossing"] for r in edges if r["source"] == "n62"},
                         {"n18": "1", "n63": "0"})
        selected = {r["net"]: r for r in self.rows["selected.csv"]}
        self.assertEqual(len(selected), 23)
        self.assertEqual(selected["n62"]["outputs"], "0")
        self.assertEqual({n for n, r in selected.items() if r["bypass"] == "1"},
                         {f"n{i}" for i in range(19, 26)})
        self.assertEqual({n for n, r in selected.items() if "8" in r["outputs"].split()},
                         {"n217", "n218", "n263"})
        self.assertEqual(sum(n != row["relay_d"] for n, row in selected.items()), 16)
        self.assertEqual(self.rows["selected.csv"][-1]["net"], "n492")

    def test_equal_width_cuts(self):
        banks = {}
        for row in self.rows["assignments.csv"]:
            banks.setdefault(row["cut"], set()).add(row["net"])
        self.assertEqual(len(set(map(frozenset, banks.values()))), 8)
        self.assertEqual(len(set.union(*banks.values())), 73)
        self.assertEqual(set.intersection(*banks.values()), {"n62", "n19", "n20", "n21", "n22"})
        self.assertEqual(banks["area_2339_2339ps"], {r["net"] for r in self.rows["selected.csv"]})
        pairs = self.rows["pairs.csv"]
        self.assertEqual([int(r["replaced"]) for r in pairs], [10, 4, 2, 2])
        self.assertEqual([len(r["moved_before"].split()) for r in pairs], [13, 5, 3, 3])
        for row in pairs[-2:]:
            self.assertEqual((row["area_only"], row["spread_only"]), ("n428 n452", "n453 n454"))
            self.assertEqual(row["moved_before"], "g429 g453 g454")

    @unittest.skipUnless(find_spec("networkx"), "compiler graph assembly needs NetworkX")
    def test_reassemble_from_saved_assignments(self):
        search = recover.saved("search.json")
        netlist = recover.mapping(search)
        records = analyze.assignments()
        cuts = [(r["cut"], {n: int(n in r["stage1"]) for n in netlist[0]}) for r in records]
        self.assertEqual(recover.checked(search, netlist, cuts), records)

    def test_routed_pins(self):
        with (analyze.HERE.parent / "int8/pins.csv").open() as stream:
            pins = {(p["design"], p["pin"]): p for p in csv.DictReader(stream)
                    if p["point"] in {"cut_D", "internal_D"}}
        rows = self.rows["routed.csv"]
        self.assertEqual(len(pins), 184)
        self.assertEqual(pins.keys(), {(r["design"], r["instance"] + "/D") for r in rows})
        depths = {s["net"]: s["depth"] for s in self.rows["selected.csv"]}
        for row in rows:
            pin = pins[row["design"], row["instance"] + "/D"]
            self.assertEqual(pin["depth"], depths[row["net"]])
            self.assertEqual(pin["label"], "q0_" + row["net"][1:])

    def test_reject_wrong_raw_branch(self):
        design = json.loads(analyze.read_inputs()["kernel/design.json"])
        inv = next(c for c in design["cells"] if c["name"] == "g18")
        inv["pins"]["A"] = "n62"
        with self.assertRaisesRegex(ValueError, "bad bypass g18/A"):
            analyze.Graph(design)


if __name__ == "__main__":
    unittest.main()
