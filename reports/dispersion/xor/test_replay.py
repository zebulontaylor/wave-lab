"""Check witness alignment and the matched shifts without running ngspice."""

import csv
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay as r


class Witness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = r.sources()
        cls.baseline = list(r.reference(cls.data))

    def test_missing_outputs_do_not_shift_later_launches(self):
        fails = [(row["replay_id"], row["launch"], row["peak_v"], row["q_read"])
                 for row in self.baseline if row["status"] != "pass"]
        self.assertEqual(fails, [(104, 2, .873861, 1), (3552, 6, .604049, 1)])
        for row in self.baseline:
            if row["status"] == "pass":
                self.assertEqual(row["q_read"], row["expected"])

    def test_deck_keeps_cell_and_latch(self):
        deck = r.deck(self.data, r.Case("original_original"), 1.25)
        for line in ("Xg474 t464 n464 t466 n466 f474 t474 n474 vdd sxor",
                     "Xrx8 t474 n474 clear q8 vdd surf_rx", "Cq8 q8 0 6f",
                     "Cwiret474 t474 0 3f", "Cwiren474 n474 0 3f",
                     "Vclear clear 0 PWL(0 1.8 100p 1.8 130p 0)"):
            self.assertEqual(deck.splitlines().count(line), 1)
        self.assertEqual(deck.count("PWL("), 6)

    def test_translated_rails_keep_slew_width_and_height(self):
        shifts = {(pin, case.advance(pin)) for case in r.cases() for pin in r.WIRES}
        data = self.data[r.ORIGINAL]
        time = data["time_ps"]
        for pin, advance in shifts:
            old = r.edges(time, data[pin], .9)
            t, volts = zip(*r.shifted(time, data[pin], advance))
            new = r.edges(t, volts, .9)
            self.assertEqual((t[0], t[-1]), (0, r.STOP))
            self.assertEqual(old["peak_v"], new["peak_v"])
            self.assertEqual(r.widths(old), r.widths(new))
            for a, b in zip(old["rise_ps"], new["rise_ps"], strict=True):
                self.assertAlmostEqual(a-b, advance, places=3)
            self.assertEqual([(x-advance, y) for x, y in zip(time, data[pin])
                              if 0 < x-advance < r.STOP], list(zip(t, volts))[1:-1])

    def test_grid_changes_overlap_and_phase_independently(self):
        grid = {(c.advance_466, c.advance_fast-c.advance_466)
                for c in r.cases() if c.name.startswith("shift_") or c.name == "original_original"}
        self.assertEqual(grid, {(a, b) for a in range(0, 61, 10) for b in range(-25, 101, 25)})
        for i in (2, 6):
            row = self.baseline[i]
            self.assertGreater(row["skew_ps"], 60)
            self.assertLess(row["overlap_ps"]+60, row["width_b_ps"])


class Results(unittest.TestCase):
    def test_report(self):
        events = r.HERE / "events.csv"
        if not events.exists():
            self.skipTest("run the physical sweep first")
        result = json.loads((r.HERE / "results.json").read_text())
        self.assertEqual(result["events_sha256"], r.digest(events))
        self.assertEqual(result["source_sha256"], r.digest(r.MANIFEST))
        with events.open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 8*(len(result["runs"])+2))
        self.assertEqual(set(result["convergence"]), {c.name for c in r.cases()})
        for pair in result["convergence"].values():
            self.assertEqual(pair["changed_launches"], [])
            self.assertLess(pair["max_abs"]["peak_v"], .001)
        controls = [row for row in rows if row["case"] in ("original_original", "repair_repair")]
        for row in controls:
            miss = row["case"] == "original_original" and row["launch"] in ("2", "6")
            self.assertEqual(row["status"], "missing" if miss else "pass")
            self.assertEqual(row["q_read"], "1" if miss else row["expected"])
        for row in rows:
            if row["case"] in ("repair_off", "repair_original", "data_only"):
                self.assertEqual(row["status"], "pass")
                self.assertEqual(row["q_read"], row["expected"])
            if row["case"] in ("fast_only", "original_repair") and row["launch"] in ("2", "6"):
                self.assertEqual(row["q_read"], "1")
            if row["case"].startswith("shift_") and int(row["advance_466_ps"]) >= 20:
                self.assertEqual(row["status"], "pass")
                self.assertEqual(row["q_read"], row["expected"])
            if row["case"].startswith("shift_") and row["launch"] in ("2", "6"):
                base = rows[int(row["launch"])]
                adv = int(row["advance_466_ps"])
                phase_shift = adv-int(row["advance_fast_ps"])
                self.assertAlmostEqual(float(row["overlap_ps"]), float(base["overlap_ps"])+adv, places=2)
                self.assertAlmostEqual(float(row["phase_ps"]), float(base["phase_ps"])+phase_shift, places=2)


if __name__ == "__main__":
    unittest.main()
