"""Check the selected gate move and its measured timing margins offline."""

from collections import Counter
import csv
import unittest

import analyze


def table(name):
    with (analyze.HERE / name).open(newline="") as stream:
        return list(csv.DictReader(stream))


class RetimingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.designs, cls.trials = analyze.load()

    def test_gate_move(self):
        cuts = list(analyze.cut_rows(self.designs))
        banks = list(analyze.bank_rows(self.designs, self.trials))
        for name, rows in (("cuts.csv", cuts), ("banks.csv", banks)):
            self.assertEqual(table(name), [{k: str(v) for k, v in row.items()} for row in rows])
        self.assertEqual(len(cuts), 238)
        changes = [row for row in cuts if row["compact_stage"] != row["retimed_stage"]]
        self.assertEqual([row["gate"] for row in changes], ["g269"])
        self.assertEqual(changes[0]["retimed_relays"], "l3_269")
        before, after = (self.trials[period]["balance"]["edits"] for period in (1390, 1260))
        self.assertEqual(before, after[:-1])
        self.assertEqual((after[-1]["sink"], after[-1]["count"]), ("g269/A", 1))
        for layout in self.designs:
            relays = Counter(relay.split("_")[0] for row in cuts
                             for relay in row[f"{layout}_relays"].split())
            self.assertEqual([relays[f"l{i}"] for i in range(5)],
                             [b["relays"] for b in banks if b["layout"] == layout])

    def test_fresh_pins(self):
        rows = table("pins.csv")
        keys = {(int(r["period_ps"]), int(r["word"]), r["relay"]) for r in rows}
        expected = {(period, word, relay) for period in self.trials for word in range(12)
                    for relay in analyze.PINS if period != 1390 or relay != "l3_269"}
        self.assertEqual(keys, expected)
        self.assertEqual(len(rows), len(expected))
        failures = []
        for row in rows:
            period, word = int(row["period_ps"]), int(row["word"])
            result = self.trials[period]["fresh"]
            self.assertEqual(int(row["sum"]), result["observed_words"][word])
            setup = float(row["e_open_ps"]) - float(row["d_start_ps"])
            hold = float(row["d_end_ps"]) - float(row["e_close_ps"])
            self.assertAlmostEqual(setup, float(row["setup_ps"]), places=3)
            self.assertAlmostEqual(hold, float(row["hold_ps"]), places=3)
            self.assertEqual(int(row["guard_ps"]), result["guard_ps"])
            self.assertEqual(int(row["pass_guard"]), min(setup, hold) >= result["guard_ps"])
            if row["pass_guard"] == "0":
                failures.append((period, word, row["relay"]))
            if row["bit"] == "1":
                self.assertLess(float(row["x_rise_ps"]), float(row["fast_fall_ps"]))
                self.assertLess(float(row["fast_fall_ps"]), float(row["x_fall_ps"]))
            else:
                self.assertEqual((row["x_rise_ps"], row["x_fall_ps"]), ("", ""))
        self.assertEqual(failures, [(1280, 1, "l3_269"), (1280, 9, "l3_269")])
        for period, pin, column, stage in ((1390, "l4_42", "setup_ps", 4),
                                          (1260, "l3_269", "hold_ps", 3)):
            margin = min(float(r[column]) for r in rows
                         if r["relay"] == pin and int(r["period_ps"]) == period)
            self.assertEqual(margin, self.trials[period]["fresh"]["stages"][stage]["min_d_margin_ps"])
