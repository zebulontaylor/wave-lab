"""Cross-check the archived calibration experiments without layout or simulation tools."""

from collections import Counter
import unittest

if __package__:
    from . import check_pvt as pvt
else:
    import check_pvt as pvt


class CalibrationTest(unittest.TestCase):
    def setUp(self):
        self.libs = pvt.read(pvt.PVT / "lib/manifest.json")["corners"]
        self.tile = pvt.read(pvt.TILE)
        self.sensor = pvt.read(pvt.TAPS)
        self.table = pvt.read(pvt.TABLE)

    def compare(self):
        return pvt.compare(self.libs, self.tile, self.sensor, self.table)

    def test_aliases(self):
        rows = pvt.verify(gate=False)
        extra = [r for r in rows.values() if r["in_range"] and not r["anchor"]]
        self.assertEqual(Counter(r["status"] for r in extra),
                         {"inside": 3, "outside": 7, "unresolved": 1})
        cold = [n for n, v in self.libs.items() if not v["anchor"] and v["in_range"]
                and v["temperature_c"] == -40]
        self.assertEqual(len(cold), 6)
        self.assertEqual([n for n in cold if rows[n]["status"] == "inside"], ["ff_n40C_1v56"])
        for a, b in (("tt_025C_1v80", "ss_n40C_1v60"), ("ss_n40C_1v40", "ss_n40C_1v44")):
            self.assertEqual(rows[a]["period_ps"], rows[b]["period_ps"])
            self.assertTrue(set(rows[a]["grid_ps"]).isdisjoint(rows[b]["grid_ps"]))

    def test_uncertain_is_distinct_from_fault(self):
        rows = self.compare()
        for name, outcome in (("ff_n40C_1v76", "unresolved"), ("ss_n40C_1v35", "fault")):
            self.assertEqual(rows[name]["status"], outcome)
            self.assertIsNone(rows[name]["period_ps"])

    def test_cannot_drop_a_point(self):
        self.tile["corners"].pop("ss_n40C_1v44")
        with self.assertRaisesRegex(ValueError, "different points"):
            self.compare()

    def test_mismatched_liberty(self):
        self.sensor["corners"]["ff_n40C_1v76"]["lib_sha256"] = self.libs["ff_n40C_1v65"]["sha256"]
        with self.assertRaisesRegex(ValueError, "different cell libraries"):
            self.compare()

    def test_wrong_polarity(self):
        self.sensor["corners"]["ss_n40C_1v60"]["fall"] = 1
        with self.assertRaisesRegex(ValueError, "controller decoding"):
            self.compare()

    def test_grid_uses_exact_codes(self):
        self.tile["corners"]["tt_100C_1v80"]["grid_ps"].remove(3200)
        self.assertEqual(self.compare()["tt_100C_1v80"]["status"], "outside")

    def test_timing_and_receiver_outcomes(self):
        rows = pvt.verify()
        original = {name: run for name, row in rows.items() for run in row["vcs"]
                    if run["preset"] == "nominal"}
        self.assertEqual(Counter(r["outcome"] for r in original.values()),
                         {"pass": 7, "wrong_q": 7, "fault": 2})
        # A finite stream can pass even when the guarded hold bound fails.
        self.assertEqual(rows["ff_n40C_1v65"]["status"], "outside")
        self.assertEqual(original["ff_n40C_1v65"]["outcome"], "pass")
        for run in original.values():
            if run["outcome"] == "wrong_q":
                bad = run.get("post_startup_bad_launch", run["first_bad_launch"])
                self.assertEqual(bad["observed"], 1 - bad["expected"])

    def test_sensor_and_tile_sdf_must_match_the_run(self):
        vcs = pvt.read(pvt.PVT / "gate/results.json")
        for field in ("sensor_sdf_sha256", "sdf_sha256"):
            with self.subTest(field=field):
                first, *others = vcs["cases"]
                changed = dict(first, **{field: "0" * 64})
                with self.assertRaisesRegex(ValueError, "different timing"):
                    pvt.add_runs(self.compare(), self.tile, self.sensor,
                                 dict(vcs, cases=[changed, *others]))

    def test_four_tap_request_must_match_the_history(self):
        rows = self.compare()
        table = pvt.read(pvt.SOLVER / "table.json")
        runs = pvt.read(pvt.PVT / "closedloop/results.json")["corners"]
        pvt.check_four_taps(rows, table, runs)
        # This other code is valid at a different point, even after both
        # directions settle by the end of the measurement.
        runs["ss_n40C_1v44"]["counts"] = [3, 3, 4, 4]
        with self.assertRaisesRegex(ValueError, "measured counts"):
            pvt.check_four_taps(rows, table, runs)

    def test_four_tap_stop_must_precede_every_launch(self):
        table = pvt.read(pvt.SOLVER / "table.json")
        runs = pvt.read(pvt.PVT / "closedloop/results.json")["corners"]
        runs["ss_n40C_1v35"]["checked"] = 1
        with self.assertRaisesRegex(ValueError, "no clock request"):
            pvt.check_four_taps(self.compare(), table, runs)

    def test_same_readings_different_data_margins(self):
        designs = pvt.compare_designs()
        self.assertEqual({name: (r["passed_5pct"], r["limit_ppm"]) for name, r in designs.items()},
                         {"tile_cm3100": (8, 39116), "tile_r3": (12, 34242), "binary_dot": (9, 29021)})

    def test_routed_stop_depends_on_control_timing(self):
        rtl = pvt.read(pvt.PVT / "closedloop/results.json")["corners"]
        excluded = pvt.read(pvt.PVT / "closedloop/routed_tile_cm3100.json")["excluded"]
        timing = pvt.read(pvt.PVT / "control/results.json")["corners"]
        self.assertEqual({n: r["outcome"] for n, r in excluded.items()},
                         {"ss_n40C_1v28": "stalled", "ss_n40C_1v35": "stopped"})
        timing["ss_n40C_1v35"]["0"]["controller"]["setup_ps"] = 0
        with self.assertRaisesRegex(ValueError, "setup evidence"):
            pvt.check_stops(rtl, excluded, timing)
