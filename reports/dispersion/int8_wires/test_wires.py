"""Verify the reduced wire comparison and the unchanged original pulse stream."""

import csv
from hashlib import sha256
import unittest

import measure
import wires


def rows(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


class WireTest(unittest.TestCase):
    def test_wire_inventory(self):
        saved = rows(wires.HERE / "wires.csv")
        for expected, actual in zip(saved, wires.inventory(), strict=True):
            self.assertEqual({k: str(v) for k, v in actual.items()}, {k: expected[k] for k in actual})
            self.assertAlmostEqual(float(expected["deck_ground_ff"]) + float(expected["live_coupling_ff"]),
                                   actual["wire_ff"], places=6)
        self.assertEqual([r["diode_count"] for r in saved if r["pe"] == "1"],
                         ["1", "1", "0", "1", "1", "0"])

    def test_evidence(self):
        evidence = wires.read(wires.HERE / "evidence.json")
        source = wires.read(wires.INT8 / "array_evidence.json")
        self.assertEqual(evidence["source"], source["route_sha256"])
        self.assertEqual(evidence["fixed_read_ps"], source["read_ps"])
        self.assertEqual(evidence["other_pes_sha256"], wires.digest(wires.INT8 / "array_pulses.csv"))
        self.assertEqual(evidence["wire_table_sha256"], wires.digest(wires.HERE / "wires.csv"))
        for name, digest in evidence["csv_sha256"].items():
            self.assertEqual(sha256((wires.HERE / name).read_bytes()).hexdigest(), digest)
        base, c, rc = evidence["cuts"]
        self.assertEqual(base["samples_sha256"], source["cuts"][1]["samples_sha256"])
        self.assertEqual(base["deck_sha256"], source["cuts"][1]["deck_sha256"])
        self.assertEqual(base["read_margin_ps"], source["cuts"][1]["read_margin_ps"])
        self.assertEqual([r["products"] for r in (base, c, rc)], [source["cuts"][1]["products"]] * 3)
        self.assertEqual([len(r["changed_elements"]) for r in (base, c, rc)], [0, 32, 55])
        self.assertEqual({s for s in rc["changed_elements"] if s.startswith("C")}, set(c["changed_elements"]))
        self.assertEqual(set(c["changed_elements"]) & {"Crc1718", "Crc1725", "Crc1726"},
                         {"Crc1718", "Crc1725", "Crc1726"})
        self.assertFalse(set(c["changed_elements"]) & {"Crc493", "Crc504", "Crc1719"})
        self.assertTrue(all(min(cut["read_margin_ps"]) >= 20 for cut in evidence["cuts"]))
        nets = {(int(row["pe"]), int(row["bit"])): row for row in rows(wires.HERE / "wires.csv")}
        for cut in (base, c, rc):
            self.assertEqual([r["bit"] for r in cut["wire_totals"]], list(wires.BITS))
            for wire in cut["wire_totals"]:
                bit = wire["bit"]
                target_c = nets[1 if cut is base else 3, bit]
                target_r = nets[3 if cut is rc else 1, bit]
                self.assertAlmostEqual(wire["wire_ff"], float(target_c["wire_ff"]), places=6)
                self.assertAlmostEqual(wire["resistance_ohm"], float(target_r["resistance_ohm"]), places=6)
                self.assertLessEqual(wire["live_ff"], wire["wire_ff"])

    def test_slots(self):
        data = rows(wires.HERE / "slots.csv")
        for row in data:
            for key in row.keys() - {"variant", "relay", "bit"}:
                row[key] = float(row[key]) if row[key] else None
            for key in ("stage", "launch", "high"):
                row[key] = int(row[key])
        self.assertEqual(len(data), 936)
        reference = {(r["relay"], int(r["launch"])): r for r in rows(wires.INT8 / "array_pulses.csv")
                     if r["pe"] == "1"}
        for variant in ("original", "c", "rc"):
            slots = [s for s in data if s["variant"] == variant]
            self.assertEqual(len(slots), 312)
            self.assertEqual(len({(s["relay"], s["launch"]) for s in slots}), 312)
            for row in slots:
                key = row["relay"], row["launch"]
                self.assertEqual(bool(row["high"]), key in reference)
                self.assertGreaterEqual(row["d_guard_ps"], 30)
                if row["stage"]:
                    self.assertGreaterEqual(min(row["read_left_ps"], row["read_right_ps"]), 20)
                if row["high"]:
                    self.assertLess(row["e50_ps"], row["x50_ps"])
                    self.assertLess(row["x50_ps"], row["x90_ps"])
                    self.assertLess(row["x90_ps"], row["fast_fall50_ps"])
                    self.assertGreater(row["width50_ps"], 0)
                    if variant == "original":
                        for field in ("e50_ps", "x50_ps", "x90_ps", "width50_ps", "receiver50_ps"):
                            self.assertEqual(row[field], float(reference[key][field])
                                             if reference[key][field] else None)
        summarized = [{k: str(v) for k, v in row.items()} for row in measure.summarize(data)]
        self.assertEqual(summarized, rows(wires.HERE / "summary.csv"))
        output = [r for r in summarized if r["group"] == "all"]
        self.assertEqual(output[0]["x50_span_ps"], "82.973")
        self.assertEqual(output[1]["x50_span_ps"], "28.42")


if __name__ == "__main__":
    unittest.main()
