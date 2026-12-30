"""Cross-check the tables from the saved timing, gate and event evidence."""
import unittest

from compare_bits import FIX, HERE, MAIN, MIXED, WITNESS, arrivals, build, encode, load, phase, quantiles, window


class StorageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = build()
        cls.snapshot, cls.layouts = load()

    def test_exports(self):
        for name, rows in self.tables.items():
            self.assertEqual(encode(rows), (HERE / f"{name}.csv").read_text(), name)

    def test_same_capture_index(self):
        for variant, count in MAIN.items():
            rows = [r for r in self.tables["paths"] if r["variant"] == variant]
            self.assertEqual(len(rows), 10 + count)
            for row in rows:
                output = row["stage"] == "output"
                self.assertEqual(row["launch_cycle"], int(output and row["bit"] < count))
                edge = (2 if output else 1) * 3200
                self.assertEqual(edge - row["earliest_capture_ps"], row["setup_slack_ps"])
                self.assertEqual(row["latest_capture_ps"] - edge, row["hold_slack_ps"])
        low = next(r for r in self.tables["paths"] if r["variant"] == "csax_low" and
                   r["stage"] == "output" and r["bit"] == 3)
        self.assertEqual((low["early_ps"], low["late_ps"]), (3952, 3963))

    def test_fixed_hold_cannot_be_repaired_by_changing_the_period(self):
        key = "csax_low"
        paths = [r.copy() for r in self.tables["paths"] if r["variant"] == key]
        paths[0]["hold_slack_ps"] = -1
        result = window(key, "tt", paths, self.layouts[key], self.snapshot[key]["tt"])
        self.assertFalse(result["feasible"])

    def test_windows_and_gate_settings(self):
        rows = self.tables["windows"] + [p for p in self.tables["phase"] if p["duty_pct"] == 50]
        index = {(r["variant"], r["corner"]): r for r in rows}
        slow = index["csax_low", "ss"]
        self.assertEqual((slow["min_period_ps"], slow["max_period_ps"]), (13338, 12977))
        self.assertEqual((slow["setup_pin"], slow["hold_pin"]), ("store_3/D", "_509_/D"))
        passed = [(r["variant"], r["corner"]) for r in self.tables["gates"] if r["passed"]]
        self.assertCountEqual(passed, [k for k, r in index.items() if r["feasible"]])
        for gate in self.tables["gates"]:
            row = index[gate["variant"], gate["corner"]]
            self.assertTrue(row["feasible"])
            self.assertLessEqual(row["min_period_ps"], gate["period_ps"])
            self.assertGreaterEqual(row["max_period_ps"], gate["period_ps"])
            if gate["passed"]:
                self.assertEqual((gate["words"], gate["pins"], gate["cycles"]), (10000, 10, 2))
            else:
                self.assertEqual((gate["variant"], gate["corner"], gate["first_bad_bit"]),
                                 ("csax_latchleanpad", "ss", 4))

    def test_duplicate_check_cannot_replace_missing_edge(self):
        corner = self.snapshot[FIX]["corners"]["ss"]
        rows = corner["checks"]
        bad = dict(corner, checks=rows[:-1] + [rows[0]])
        with self.assertRaisesRegex(ValueError, "incomplete storage checks"):
            list(phase(FIX, self.layouts[FIX], {"ss": bad}))

    def test_signed_hold_and_ideal_latch(self):
        first, second, last = self.snapshot["csax_latchleanpad"]["witness"]
        self.assertEqual(first["words"], second["words"])
        self.assertEqual([int(row[2], 16) >> 4 & 1 for row in first["words"]], [0, 1])
        self.assertEqual([int(row[2], 16) >> 4 & 1 for row in last["words"]], [0, 0])
        self.assertEqual([r["rise_from_close_ps"] for r in self.tables["slack"]],
                         [169.801, -30.199, -122.618])
        rows = [r for r in self.tables["witness"] if r["period_ps"] == 14700]
        rising = {r["signal"]: r["time_fs"] for r in rows if r["value"]}
        self.assertEqual(rising["store_4/Q"] - rising["store_4/D"], 1368251)
        self.assertEqual(rising["_506_/D"] - rising["store_4/Q"], 63)
        self.assertEqual(rising["_506_/CLK"] - rising["_506_/D"], 6132639)
        for row in self.tables["slack"]:
            self.assertGreater(row["hold_slack_ps"], 0)
            self.assertLess(row["zero_hold_slack_ps"], 0)

    def test_same_slow_launch_after_reroute(self):
        old = self.snapshot[WITNESS]["witness"][1]
        new, = self.snapshot[FIX]["witness"]
        for key in ("period_ps", "words", "launch"):
            self.assertEqual(old[key], new[key])
        self.assertNotEqual(old["sdf_sha256"], new["sdf_sha256"])
        self.assertEqual(self.layouts[WITNESS]["area_um2"], self.layouts[FIX]["area_um2"])
        repaired, = self.tables["fixed_slack"]
        self.assertEqual(repaired["rise_from_close_ps"], 952.676)
        self.assertEqual((repaired["hold_slack_ps"], repaired["zero_hold_slack_ps"]), (1344, 544))
        self.assertEqual([r["value"] for r in self.tables["fixed_witness"] if r["signal"] == "_506_/D"], [0])

    def test_negative_check_clamp(self):
        bounds = {(r["variant"], r["corner"], r["duty_pct"]): r for r in self.tables["digital"]}
        for row in self.tables["phase"]:
            digital = bounds[row["variant"], row["corner"], row["duty_pct"]]
            self.assertGreaterEqual(digital["min_period_ps"], row["min_period_ps"])
            self.assertLessEqual(digital["max_period_ps"], row["max_period_ps"])
        failing = bounds["csax_latchleanpad", "ss", 50]
        self.assertEqual((failing["min_period_ps"], failing["max_period_ps"]), (14200, 13762))
        self.assertFalse(failing["feasible"])
        fixed = bounds[FIX, "ss", 50]
        self.assertEqual((fixed["min_period_ps"], fixed["max_period_ps"]), (14142, 14900))
        self.assertFalse(bounds[FIX, "ss", 55]["feasible"])

    def test_event_histograms(self):
        for variant in (*MAIN, *MIXED):
            data = self.snapshot[variant]["events"]
            events = list(arrivals(variant, data))
            values = [q["arrival_ps"] for q in quantiles(variant, data)]
            self.assertEqual(len(values), 101)
            self.assertEqual(values, sorted(values))
            self.assertEqual((values[0], values[-1]), (events[7]["early_ps"], events[7]["late_ps"]))
            self.assertEqual(events[7]["changed_words"], 4931)
            if variant.startswith("csax_fall"):
                self.assertTrue(all(p["multi_transition_words"] == 0 for p in events))
            if variant in MAIN:
                for row in self.tables["paths"]:
                    if row["variant"] == variant and row["stage"] == "output":
                        obs = events[row["bit"]]
                        self.assertLessEqual(row["early_ps"], obs["early_ps"])
                        self.assertGreaterEqual(row["late_ps"], obs["late_ps"])

    def test_quantile_interpolation(self):
        measured = {"histograms": [[[1, 1000, 1], [1, 2500, 1], [0, None, 10]]]}
        q = list(quantiles("sample", measured, 0))
        self.assertEqual(q[25]["arrival_ps"], 1.375)
