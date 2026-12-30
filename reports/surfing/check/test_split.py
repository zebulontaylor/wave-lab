"""Exercise clock depth and launch assignment checks on the registered tile."""

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check import verify
from check.spice import check_chain
from surfing.sync import registered


class SplitTree(unittest.TestCase):
    def test_two_waves(self):
        data = json.loads((verify.PHYSICAL / "sync/split/tile_tt.json").read_bytes())
        row = verify.verify_sync(data, "tile", "tt", split=True)
        self.assertEqual((row["launches"], row["drain_clocks"], row["peak_inflight"]), (6, 2, 2))
        self.assertAlmostEqual(row["min_capture_skew_ps"], 275.152)
        for i in range(1, row["launches"]):
            latest = max(data["inputs"][i]["rise_ps"])
            earliest = min(data["outputs"][i-1]["rise_ps"])
            self.assertLess(latest, earliest)
        data["capture"][2]["capture_root_ps"] += row["period_ps"]
        with self.assertRaisesRegex(ValueError, "wrong stored word or edge"):
            verify.verify_sync(data, "tile", "tt", split=True)

    def test_launch_depth(self):
        model = registered.design("tile", "tt", 1000, split=True)
        deck, tree = model["deck"], model["clock"]
        check_chain(deck, model["pins"], tree, split=True)
        with self.assertRaisesRegex(ValueError, "clock tree lost its root"):
            check_chain(deck, model["pins"], tree)
        for bank in ("launch", "capture"):
            leaf = tree[bank][0]
            cell = next(line for line in tree["cells_and_wires"]
                        if line.endswith(f" {leaf} clkbuf_4"))
            old, new = " clk ", " clknet_0_clk "
            if bank == "capture":
                old, new = new, old
            altered = deck.replace(cell, cell.replace(old, new))
            with self.assertRaisesRegex(ValueError, "wrong split clock depth"):
                check_chain(altered, model["pins"], tree, split=True)

    def test_original_cannot_substitute(self):
        data = json.loads((verify.PHYSICAL / "sync/tile_tt.json").read_bytes())
        with self.assertRaisesRegex(ValueError, "different circuit or operating point"):
            verify.verify_sync(data, "tile", "tt", split=True)


if __name__ == "__main__":
    unittest.main()
