"""Check the saved TT driver cuts against independent walks from each D bank."""

from collections import defaultdict
import unittest

import analyze
import frontier


class FrontierTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sources = analyze.read(analyze.HERE / "sources.json")
        cls.snapshots = analyze.load_snapshot("pins.json.gz", sources)
        cls.layouts = sources["layouts"]
        cls.rows = frontier.build()
        cls.cuts = {(r["design"], r["stage"], r["depth"]): r for r in cls.rows
                    if r["point"] == "frontier"}

    def test_export(self):
        self.assertEqual(frontier.export(), (analyze.HERE / "frontier.csv").read_bytes())
        self.assertEqual((len(self.snapshots), len(self.cuts), len(self.rows)), (20, 306, 370))

    def test_diamond(self):
        def pin(role, *sources):
            return [role, "", "", [(None, src, None) for src in sources], [1, 1, 2, 2]]

        # Keep both the direct branch of a and the shared end of its delay chain.
        nodes = frontier.graph({
            "q": pin("launch_Q"),
            "a": pin("logic", "q"),
            "d0": pin("padding", "a"),
            "d1": pin("padding", "d0"),
            "left": pin("logic", "d1", "a"),
            "right": pin("logic", "d1", "q"),
            "join": pin("logic", "left", "right"),
            "sum": pin("output_D", "join"),
            "direct": pin("output_D", "q"),
        })
        self.assertEqual(frontier.frontiers(nodes), {
            (0, 0): {"q"}, (0, 1): {"q", "a", "d1"},
            (0, 2): {"q", "left", "right"}, (0, 3): {"q", "join"},
        })

    def test_all_paths(self):
        for design, snapshot in self.snapshots.items():
            nodes = frontier.graph(snapshot)
            banks = defaultdict(set)
            for pin, node in nodes.items():
                if node["role"].endswith("_D"):
                    banks[node["stage"]].add(pin)
            cuts = frontier.frontiers(nodes)
            for stage, bank in banks.items():
                for depth in range(max(nodes[p]["depth"] for p in bank) + 1):
                    # Walk from the sinks to the first processed pin on each branch.
                    pending = list(bank)
                    seen, expected = set(), set()
                    while pending:
                        pin = pending.pop()
                        if pin in seen:
                            continue
                        seen.add(pin)
                        node = nodes[pin]
                        if pin in bank or node["depth"] > depth:
                            pending.extend(node["inputs"])
                        else:
                            expected.add(pin)
                    key = design, stage, depth
                    self.assertEqual(cuts[stage, depth], expected, key)
                    row = self.cuts[key]
                    self.assertEqual(row["pins"], len(expected), key)
                    self.assertEqual(row["span_ps"], max(nodes[p]["hi"] for p in expected)
                                     - min(nodes[p]["lo"] for p in expected), key)

    def test_banks_and_bypasses(self):
        cut = frontier.frontiers(frontier.graph(self.snapshots["cut"]))
        direct = {f"_{i}_/Q" for i in range(661, 665)}
        for depth in range(10):
            self.assertTrue(direct <= cut[1, depth])
            self.assertTrue(direct.isdisjoint(cut[0, depth]))
        spans = {r["point"]: r["span_ps"] for r in self.rows if r["design"] == "cut"}
        self.assertEqual((spans["cut_D"], spans["cut_Q"], spans["output_D"]), (2789, 90, 2592))
        self.assertEqual(self.cuts["cut", 1, 9]["early_ps"], 4206)
        first = self.cuts["b1", 0, 0]
        self.assertEqual((first["level_pins"], first["pins"], first["delay_drivers"]), (32, 33, 1))
        last = self.cuts["original", 0, 14]
        self.assertEqual((last["early_pin"], last["late_pin"], last["bypass_drivers"]),
                         ("_551_/Y", "_548_/X", 7))
        self.assertEqual((last["level_span_ps"], last["span_ps"]), (3542, 4079))

    def test_peak_before_final_drivers(self):
        excess = {}
        for design, layout in self.layouts.items():
            if layout["bits"][2]:
                continue
            spans = [r["span_ps"] for (name, _, _), r in self.cuts.items() if name == design]
            excess[design] = max(spans[:-1]) - spans[-1]
            self.assertEqual(excess[design] > 0, layout["delay_cells"] > 0, design)
        earlier = [v for v in excess.values() if v > 0]
        self.assertEqual((len(excess), len(earlier), min(earlier), max(earlier)), (18, 15, 361, 2989))
        for depth in (8, 9):
            peak = self.cuts["csa5", 0, depth]
            self.assertEqual((peak["early_ps"], peak["late_ps"]), (1498, 6266))
            self.assertEqual((peak["early_pin"], peak["late_pin"]),
                             ("wp_delay_22_0/X", "wp_delay_30_11/X"))
        self.assertEqual(self.cuts["mix3", 0, 13]["delta_ps"], -168)


if __name__ == "__main__":
    unittest.main()
