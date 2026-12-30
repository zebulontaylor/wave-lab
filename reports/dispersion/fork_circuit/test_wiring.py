"""Check the emitted SPICE network against the csa1 route and cell interfaces."""

from collections import Counter, defaultdict
from decimal import Decimal
import json
import unittest

import wiring


class Wiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cells, cls.names, lines = wiring.circuit()
        cls.elements = [row.split() for row in lines]

    def test_cell_ports(self):
        geometry = json.loads((wiring.HERE / "cell_geometry.json").read_text())
        power = {"VGND", "VNB", "VPB", "VPWR"}
        ports = {"clk"} | {f"{p}[{i}]" for p, n in (("a", 16), ("b", 16), ("sum", 10))
                           for i in range(n)}
        self.assertEqual({name for name in self.names if ":" not in name}, ports)
        self.assertEqual(len(self.cells), 303)
        self.assertEqual(sum(k == "dfxtp_1" for k, _ in self.cells.values()), 42)
        self.assertEqual(self.cells["ANTENNA_1"], ("diode_2", {"DIODE": "clk"}))
        missing = set()
        for inst, (kind, pins) in self.cells.items():
            signals = set(geometry[kind]["pins"]) - power
            self.assertLessEqual(pins.keys(), signals)
            for pin in signals:
                self.assertIn(f"{inst}:{pin}", self.names)
                if pin not in pins:
                    missing.add(f"{inst}:{pin}")
        self.assertEqual(missing, {"clkload0:X", "clkload1:Y", "clkload2:Y"})
        wired = {node for _, a, b, _ in self.elements for node in (a, b)} - {"0"}
        self.assertEqual(wired, {node for pin, node in self.names.items() if pin not in missing})
        self.assertEqual(len(wired), 1471)
        self.assertEqual(len(set(self.names.values())), len(self.names))

    def test_resistive_components(self):
        # Trace the SPICE resistor graph without the SPEF parser's node ownership map.
        expected = defaultdict(set)
        for inst, (_, pins) in self.cells.items():
            for pin, net in pins.items():
                expected[net].add(self.names[f"{inst}:{pin}"])
        for port, node in self.names.items():
            if ":" not in port:
                expected[port].add(node)
        self.assertEqual(len(expected), 332)
        terminals = set().union(*expected.values())
        graph = defaultdict(set)
        for part, a, b, _ in self.elements:
            if part.startswith("R"):
                graph[a].add(b)
                graph[b].add(a)
        for net, nodes in expected.items():
            seen, todo = set(), [next(iter(nodes))]
            while todo:
                pin = todo.pop()
                if pin not in seen:
                    seen.add(pin)
                    todo.extend(graph.pop(pin))
            self.assertEqual(seen & terminals, nodes, net)
        self.assertFalse(graph)

    def test_element_totals(self):
        counts, totals = Counter(), Counter()
        self.assertEqual(len({part.lower() for part, *_ in self.elements}), len(self.elements))
        for part, a, b, value in self.elements:
            kind = "R" if part.startswith("R") else "ground" if b == "0" else "mutual"
            self.assertNotEqual(a, b)
            self.assertGreater(Decimal(value), 0)
            counts[kind] += 1
            totals[kind] += Decimal(value)
        self.assertEqual(counts, {"R": 1139, "ground": 1287, "mutual": 1068})
        self.assertEqual(totals, {"R": Decimal("22879.494714"),
                                  "ground": Decimal("723.20875125e-15"),
                                  "mutual": Decimal("154.614486256e-15")})

    def test_fork(self):
        self.assertEqual(self.cells["_493_"][1]["Y"], "_181_")
        center = self.names["_181_:8"]
        neighbors = {b if a == center else a: Decimal(value)
                     for part, a, b, value in self.elements if center in (a, b) and part[0] == "R"}
        self.assertEqual(neighbors, {self.names["_493_:Y"]: Decimal("28.454"),
                                     self.names["_494_:A"]: Decimal("15.0271"),
                                     self.names["_496_:B"]: Decimal("17.9655")})
        caps = [Decimal(c) for part, a, b, c in self.elements
                if part[0] == "C" and {a, b} == {center, self.names["_493_:A1"]}]
        self.assertEqual(caps, [Decimal("0.0190335e-15")])

    def test_reject_bad_annotation(self):
        _, spef = wiring.inputs()
        for old, new, reason in [
            ("*R_UNIT 1 OHM", "*R_UNIT 1 KOHM", "expected ohms"),
            ("*I *578:Y O", "*I *578:Y I", "Verilog and SPEF disagree"),
            ("*91:8 *579:A 15.0271", "*91:8 *91:9 15.0271", "pin missing"),
            ("*1:10 *102:8 0.000148002", "*1:10 *102:6 0.000148002", "coupling records"),
            ("*D_NET *91 0.00187488", "*D_NET *91 0.0187488", "capacitance total"),
        ]:
            with self.subTest(old=old), self.assertRaisesRegex(ValueError, reason):
                wiring.network(self.cells, spef.replace(old, new, 1))


if __name__ == "__main__":
    unittest.main()
