"""Check the routed pin inventory and transistor translation offline."""

from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cells
from cells import hd
import wiring


class CellTests(unittest.TestCase):
    def test_route_coverage(self):
        geometry, hashes = cells.inventory()
        design = wiring.inventory(wiring.inputs()[0])
        self.assertEqual(len(design), 303)
        self.assertEqual(len(hashes), 66)
        used = {kind for kind, _ in design.values()}
        self.assertEqual(geometry.keys() - used, {"dlxtn_1", "dlygate4sd3_1", "clkdlybuf4s25_1"})
        open_pins = set()
        for inst, (kind, pins) in design.items():
            expected = set(geometry[kind]["pins"]) - {"VGND", "VNB", "VPB", "VPWR"}
            self.assertFalse(pins.keys() - expected, inst)
            open_pins.update(f"{inst}:{pin}" for pin in expected - pins.keys())
        self.assertEqual(open_pins, set(wiring.OPEN_OUTPUTS))
        self.assertEqual(geometry["dlxtn_1"]["pins"], "D GATE_N VGND VNB VPB VPWR Q".split())
        self.assertEqual(geometry["dfxtp_1"]["pins"], "CLK D VGND VNB VPB VPWR Q".split())
        self.assertEqual(sum(count for entry in geometry.values() for pol in "np"
                             for _, _, count in entry[pol]), 300)
        self.assertEqual(sum(count for kind, _ in design.values() for pol in "np"
                             for _, _, count in geometry[kind][pol]), 3605)

    def test_pass_devices(self):
        special = hd.PR + "special_nfet_01v8"
        source = (f"X11 n g s VNB {special} w=360000u l=150000u\n"
                  f"X16 s h n VNB {special} w=360000u l=150000u\n")
        cells.BUILD.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=cells.BUILD) as tmp, patch.object(cells, "CACHE", Path(tmp)):
            path = cells.CACHE / (hd.PREFIX + "dlxtn_1.spice")
            path.write_text(source)
            self.assertEqual(cells.latch_source(), source.replace(special, hd.PR + "nfet_01v8"))
            self.assertEqual(path.read_text(), source)
            path.write_text(source.replace("360000u", "420000u", 1))
            with self.assertRaisesRegex(ValueError, "pass devices"):
                cells.latch_source()

    def test_changed_source(self):
        cells.BUILD.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=cells.BUILD) as tmp, patch.object(cells, "CACHE", Path(tmp)):
            path = cells.CACHE / "cell.spice"
            digest = sha256(b"expected").hexdigest()
            with self.assertRaisesRegex(ValueError, "unexpected SKY130 source"):
                cells.store(path, b"changed", digest)
            self.assertFalse(path.exists())
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "unexpected SKY130 source"):
                cells.source(path.name, digest)

    def test_gate_sizes(self):
        name = "clkdlybuf4s25_1"
        entry = cells.inventory()[0][name]
        pins = entry["pins"]
        body = "\n".join(
            f"M{i} d g s b {hd.PR}{model}__model w={w/1000} l={length/1000}"
            for pol, model in (("n", "nfet_01v8"), ("p", "pfet_01v8_hvt"))
            for w, length, count in entry[pol] for i in range(count))
        cells.validate(name, pins, body, entry)
        with self.assertRaisesRegex(ValueError, "pin order"):
            cells.validate(name, pins[::-1], body, entry)
        # Exchanging channel lengths preserves the width totals and length sets.
        swapped = body.replace("w=0.42 l=0.15", "w=0.42 l=0.25")
        swapped = swapped.replace("w=0.65 l=0.25", "w=0.65 l=0.15")
        with self.assertRaisesRegex(ValueError, "gate mismatch"):
            cells.validate(name, pins, swapped, entry)

    def test_cached_translation(self):
        geometry, hashes = cells.inventory()
        paths = [cells.CACHE / name for name in hashes if name.endswith(".spice")]
        for manifest, cache in ((hd.sweep.HERE / "models.sha256", cells.BUILD / "models"),
                                (hd.HERE / "models.sha256", cells.CACHE)):
            paths.extend(cache / Path(line.split()[1]).name
                         for line in manifest.read_text().splitlines())
        if any(not path.is_file() for path in paths):
            self.skipTest("stage the pinned cell models once to check all translations offline")
        with TemporaryDirectory(dir=cells.BUILD) as tmp:
            dest = Path(tmp)
            ports = cells.stage(dest)
            text = (dest / "hd.spice").read_text()
            headers = re.findall(r"^\.subckt (\S+) (.+)$", text, re.M)
            self.assertEqual(len(headers), len(ports))
            self.assertEqual({name: pins.split() for name, pins in headers}, ports)
            for name, entry in geometry.items():
                self.assertEqual(ports[name], entry["pins"])
            self.assertNotIn("special_nfet", text)
            for name, count in (("dfxtp_1", 4), ("dlxtn_1", 2)):
                body = text.split(f".subckt {name} ", 1)[1].split(".ends", 1)[0]
                self.assertEqual(body.count("nfet_01v8__model w=0.36 l=0.15 "), count)
            self.assertIn("Cj DIODE VNB 0.68f", text)


if __name__ == "__main__":
    unittest.main()
