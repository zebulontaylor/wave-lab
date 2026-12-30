import csv
from importlib.util import find_spec
import re
from tempfile import TemporaryDirectory
import unittest

from analyze import Graph, HERE, MANUAL, ROOT, RTL, analyze, inputs, replicate, words


class CompilerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kernel, cls.maps, cls.specs = inputs()
        cls.graph = Graph(cls.kernel)

    def test_tables(self):
        build = ROOT / "wave-lab/build"
        build.mkdir(exist_ok=True)
        with TemporaryDirectory(prefix="dispersion-compiler-", dir=build) as tmp:
            folder = build / tmp
            analyze(folder)
            for table in ("nodes", "edges", "assignments", "horizontal", "summary",
                          "moves", "critical"):
                filename = table + ".csv"
                self.assertEqual((folder / filename).read_bytes(), (HERE / filename).read_bytes())

    def test_complete_cuts(self):
        g = self.graph
        rows = list(g.sweep([2, 3]))
        self.assertEqual(len(rows), 14 + 91)
        for row in rows:
            cuts = tuple(map(int, row["cuts"].split()))
            banks, periods, _, _ = g.measure(g.horizontal(cuts))
            self.assertEqual((words(banks), words(periods)), (row["banks"], row["stage_ps"]))
        with (HERE / "summary.csv").open() as f:
            for row in csv.DictReader(f):
                if row["method"] == "horizontal":
                    stage = g.horizontal(tuple(map(int, row["cuts"].split())))
                    banks, periods, _, _ = g.measure(stage)
                    self.assertEqual((sum(banks), max(periods)),
                                     (int(row["flops"]), int(row["period_ps"])))

    def test_rtl_operands(self):
        g = self.graph
        operands = {key: pins.split(", ")[:3]
                    for key, pins in re.findall(r"\b(add\d+_\d+) \(([^;]+)\);", RTL.read_text())}
        self.assertEqual(len(operands), 60)
        for n, cell in self.kernel["cells"].items():
            if "hdlname" not in cell["attributes"]:
                continue
            key, gate = cell["attributes"]["hdlname"].split()
            a, b, c = operands[key]
            pair = key + ".full_add.x"
            if gate.startswith("half_add") or gate.endswith("pair_xor"):
                expected = [a, b]
            elif gate.endswith("high"):
                expected = [a, b, pair, c]
            else:
                expected = [pair, c]
            self.assertEqual([g.names[u] for u in g.pred[n]], expected)

    def test_four_moved_gates(self):
        g = self.graph
        self.assertEqual(len(set(g.names.values())), 280)
        self.assertEqual(len(g.edges), 594)
        self.assertEqual(g.levels, 15)
        actual = g.schedule("pipe2d", self.maps["pipe2d"])
        flat = g.horizontal((7,))
        self.assertEqual({g.names[n] for n in g.order if actual[n] != flat[n]},
                         {"s6[4]", "c6[4]", "add5_7.full_add.x", "add7_1.full_add.x"})
        self.assertEqual(g.measure(actual)[:2], ([21], [2590, 2395]))
        self.assertEqual(g.measure(flat)[:2], ([25], [2590, 2285]))
        moves = {r["signals"]: r["flops"] for r in g.moves(flat, actual)}
        self.assertEqual(len(moves), 16)
        self.assertEqual([moves[k] for k in ("s6[4]", "c6[4]", "s6[4] c6[4]")], [26, 24, 23])
        actual["_187_"] = 2
        actual["_194_"] = 1
        with self.assertRaisesRegex(ValueError, "illegal stage"):
            g.measure(actual)

    def test_shared_direct_and_delayed_uses(self):
        g = self.graph
        for name, count in (("pipe3", 4), ("pipe3a", 2)):
            stage = g.schedule(name, self.maps[name])
            _, _, last, _ = g.measure(stage)
            group = ("_158_", "_187_", "_162_", "_194_", "_191_", "_193_")
            self.assertEqual(sum(last[n] - stage[n] for n in group), count)
            self.assertEqual(last["_31_"] - stage["_31_"], 2)
            self.assertEqual(stage["_158_"], stage["_194_"])
            self.assertEqual(stage["_193_"], 3 if name == "pipe3" else 2)

    @unittest.skipUnless(find_spec("scipy"), "the pipeline inserter imports SciPy")
    def test_physical_inserters(self):
        from compact_cut import insert_cut
        import cuts

        g = self.graph
        for name, mapping in self.maps.items():
            tile = replicate(self.kernel)
            if name == MANUAL:
                insert_cut(tile, 60)
            else:
                cuts.insert(tile, mapping["logic_stage"], mapping["pipeline_cycles"])
            stage = g.schedule(name, mapping)
            _, _, last, arrival = g.measure(stage)
            for row in g.assignments(name, stage, last, arrival):
                n = row["node"]
                if g.role[n] != "logic":
                    continue
                net = tile["netnames"][f"d00_n{g.bit[n]}"]["bits"]
                chain = [net]
                for register in row["registers"].split():
                    pins = tile["cells"][register]["connections"]
                    self.assertEqual(pins["D"], chain[-1])
                    chain.append(pins["Q"])
                for v in g.succ[n]:
                    self.assertIn(chain[stage[v] - stage[n]],
                                  tile["cells"]["d00" + v]["connections"].values())


if __name__ == "__main__":
    unittest.main()
