"""Exercise frontier semantics and the joins on archived tile evidence."""

import json
import unittest

from build import (DOT, HERE, LEAN_TILE, NEAR_NS, OPTIMIZED_DOTS, SHARED_TILES, SINGLE_RAIL, SPLIT_TILE,
                   SURFING, Sources, clocked_tile, collect, dot_frontiers, dot_projections, relative,
                   single_rail_dots, snapshot)
from frontier import frontier, point


class Dominance(unittest.TestCase):
    def test_new_run_at_an_existing_period_keeps_lean_marker(self):
        records = json.loads(SINGLE_RAIL.read_bytes())
        optimized = json.loads(OPTIMIZED_DOTS.read_bytes())
        dot = dict(cohorts={}, parts={}, folded_reference=dict(id="folded", period=720, read=1500, cell_area=3000))
        single_rail_dots(dot, records, optimized)
        original = dot_projections(dot)
        first = next(iter(optimized.values()))
        name = f"Single rail · Balanced test · {first['training']['period_ps']} ps"
        single_rail_dots(dot, records, {**optimized, name: first})
        projections = dot_projections(dot)
        self.assertEqual(projections[:-1], original)
        self.assertEqual(projections[-1]["design"], name)

    def test_saved_marker_cannot_shift_to_a_different_projection(self):
        records = json.loads(SINGLE_RAIL.read_bytes())
        optimized = json.loads(OPTIMIZED_DOTS.read_bytes())
        dot = dict(cohorts={}, parts={}, folded_reference=dict(id="folded", period=720, read=1500, cell_area=3000))
        single_rail_dots(dot, records, optimized)
        projections = dot_projections(dot)
        projections[-1]["dot"]["marker"] = len(projections) + 1
        with self.assertRaisesRegex(ValueError, "wrong projection number"):
            dot_projections(dot)

    def test_balanced_dot_shares_period_but_keeps_original_projection_numbers(self):
        records = json.loads(SINGLE_RAIL.read_bytes())
        circuit = dict(records["Single rail · FAST"])
        dot = dict(cohorts={}, parts={}, folded_reference=dict(id="folded", period=720, read=1500, cell_area=3000))
        single_rail_dots(dot, records)
        original = dot_projections(dot)
        circuit["schedule"] = dict(period_ps=2460, guard_ps=30)
        name = "Single rail · Balanced test"
        single_rail_dots(dot, records, {name: circuit})
        projections = dot_projections(dot)
        self.assertEqual(projections[:-1], original)
        balanced = projections[-1]
        self.assertEqual(balanced["dot"]["id"], name)
        self.assertEqual(balanced["source"], relative(OPTIMIZED_DOTS))
        self.assertNotIn("sta_min_period_ps", balanced["dot"])
        self.assertEqual(balanced["area"], 4 * circuit["route"]["cell_area_um2"])
        self.assertEqual(balanced["dot"]["area"], circuit["route"]["core_area_um2"])
        for key, value in (("read_ps", 1), ("verdict", "fail"), ("margin_ps", [19, 25])):
            bad = dict(circuit, challenge=dict(circuit["challenge"], **{key: value}))
            with self.assertRaisesRegex(ValueError, "unverified balanced dot"):
                single_rail_dots(dot, records, {name: bad})
        for changes in (dict(guard_ps=10), dict(supply_v=1.95), dict(step_ps=10),
                        dict(interconnect={"coupling_caps": 0})):
            bad = dict(circuit, challenge=circuit["challenge"] | changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "unverified balanced dot"):
                single_rail_dots(dot, records, {name: bad})

    def test_timing_repair_requires_independent_holdout(self):
        optimized = json.loads(OPTIMIZED_DOTS.read_bytes())
        name, circuit = next((name, row) for name, row in optimized.items() if "repair_from" in row)
        holdout = circuit["holdout"]
        dot = dict(cohorts={}, parts={})
        single_rail_dots(dot, {}, {name: circuit})
        point = next(iter(dot["cohorts"].values()))["points"][0]
        self.assertEqual(point["repair_from"], circuit["repair_from"])
        self.assertEqual(point["d_margin_ps"], min(s["min_d_margin_ps"]
                         for role in ("training", "fresh", "challenge", "holdout")
                         for s in circuit[role]["stages"]))
        stages = [dict(holdout["stages"][0], min_d_margin_ps=29.9), *holdout["stages"][1:]]
        with self.assertRaisesRegex(ValueError, "unverified balanced dot"):
            single_rail_dots(dot, {}, {name: dict(circuit, holdout=dict(holdout, stages=stages))})

        missing = dict(circuit)
        del missing["holdout"]
        with self.assertRaisesRegex(ValueError, "missing independent holdout"):
            single_rail_dots(dot, {}, {name: missing})
        for changes in ({"fixed_read": False}, {"launches": 5}, {"read_ps": holdout["read_ps"] + 1}):
            bad = dict(circuit, holdout=holdout | changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "missing independent holdout"):
                single_rail_dots(dot, {}, {name: bad})
        failed = dict(circuit, holdout=dict(holdout, verdict="fail"))
        with self.assertRaisesRegex(ValueError, "unverified balanced dot"):
            single_rail_dots(dot, {}, {name: failed})

    def test_narrow_pulses_require_qualified_leaf_measurements(self):
        records = json.loads(OPTIMIZED_DOTS.read_bytes())
        narrow = [(name, row) for name, row in records.items() if row["schedule"]["eval_width_ps"] < 180]
        for name, circuit in narrow:
            dot = dict(cohorts={}, parts={})
            single_rail_dots(dot, {}, {name: circuit})
            point = next(iter(dot["cohorts"].values()))["points"][0]
            measurements = circuit["leaf_measurements"]
            self.assertEqual(point["leaf_measurements"]["min_fast_lead_ps"],
                             min(m["min_fast_lead_ps"] for rows in measurements.values() for m in rows))
            missing = dict(circuit)
            del missing["leaf_measurements"]
            with self.assertRaisesRegex(ValueError, "missing pulse measurements"):
                single_rail_dots(dot, {}, {name: missing})
            for key, value in (("min_e_leaf_ps", 0), ("min_e_peak_v", 1.6), ("min_fast_lead_ps", 19)):
                stage = measurements["holdout"][0] | {key: value}
                bad = measurements | {"holdout": [stage, *measurements["holdout"][1:]]}
                with self.subTest(name=name, key=key), self.assertRaisesRegex(ValueError, "invalid leaf pulses"):
                    single_rail_dots(dot, {}, {name: dict(circuit, leaf_measurements=bad)})

    def test_single_rail_holdout_and_failed_training(self):
        dot = dict(cohorts={}, parts={})
        route = dict(routed=True, drc=0, antennas=0, coupling_ff=81, cells=60,
                     cell_area_um2=600, core_area_um2=2000)
        parts = dict(logic=dict(cells=42, area_um2=420), latches=dict(cells=14, area_um2=140),
                     clock=dict(cells=4, area_um2=40))
        train = dict(verdict="pass", errors={}, period_ps=840, launches=8, fixed_read=False,
                     read_ps=1680, margin_ps=[50, 55])
        fresh = dict(train, fixed_read=True, launches=12, occupied_start=2, occupied_pj=8.4,
                     occupied_mw=10, energy_fj_per_word=9700)
        report = {"Single rail · 3 banks": dict(route=route, parts=parts, training=train, fresh=fresh),
                  "Single rail · 2 banks": dict(route=route, parts=parts,
                                                 training=dict(train, verdict="fail", errors={"read": 1}))}
        single_rail_dots(dot, report)
        passing = dot["cohorts"]["sr_latches_840_12"]["points"]
        self.assertEqual(len(passing), 1)
        self.assertEqual(passing[0]["energy"], 9.7)
        self.assertEqual(passing[0]["area"], 2000)
        self.assertEqual(passing[0]["cell_area"], 600)
        self.assertEqual(dot["cohorts"]["sr_latches_840_training"]["fronts"]["power"], [])
        self.assertEqual(dot["cohorts"]["sr_latches_840_training"]["failures"][0]["id"], "Single rail · 2 banks")
        pulse = dict(logic=parts["logic"], clock=parts["clock"], pulse=dict(cells=10, area_um2=100),
                     padding=dict(cells=4, area_um2=40))
        schedule = dict(calibration=dict(sta_min_period_ps=2808))
        report["FAST"] = dict(route=route, parts=pulse, training=train, fresh=fresh, schedule=schedule)
        report["FAST failed"] = dict(route=route, parts=pulse, training=train,
                                     fresh=dict(fresh, verdict="fail", errors={"read": 1}))
        single_rail_dots(dot, report)
        cohort = dot["cohorts"]["sr_pulse_840_12"]
        self.assertEqual(cohort["fronts"]["power"], ["FAST"])
        self.assertEqual(cohort["points"][0]["sta_min_period_ps"], 2808)
        self.assertEqual(cohort["failures"], [dict(id="FAST failed", role="fresh", launches=12)])
        self.assertEqual([p["label"] for p in dot["parts"]["FAST"]],
                         ["Logic", "FAST relays", "Path padding", "Clock distribution"])
        fresh["read_ps"] = 1660
        with self.assertRaisesRegex(ValueError, "unverified single-rail read"):
            single_rail_dots(dot, report)

    def test_routed_dot_excludes_failed_burst(self):
        report = json.loads(DOT.read_bytes())
        # Use existing passing metrics to exercise the report reader without an OpenROAD build.
        fresh = report["repaired"]["placement"]["fresh"]
        training = dict(verdict="pass", errors={}, launches=8, read_ps=fresh["read_ps"])
        routed = dict(repaired=dict(verdict="pass", period_ps=720, gates=214,
                                    placed_core_area_um2=fresh["placed_core_area_um2"],
                                    cell_area_um2=fresh["cell_area_um2"], training=training,
                                    fresh=dict(fresh, verdict="pass", errors={})),
                      weak=dict(verdict="fail", period_ps=720,
                                training=dict(training, verdict="fail", errors={"q": 1})))
        cohort = dot_frontiers(report, routed)["cohorts"]["routed_720"]
        self.assertEqual(cohort["fronts"]["power"], ["repaired"])
        self.assertEqual(cohort["failures"], [dict(id="weak", role="training", launches=8)])
        routed["repaired"]["fresh"]["errors"] = {"receiver": 1}
        with self.assertRaisesRegex(ValueError, "unverified routed dot"):
            dot_frontiers(report, routed)

    def test_dot_holdouts_rank_only_within_one_wire_model(self):
        report = json.loads(DOT.read_bytes())
        dot = dot_frontiers(report)
        placement = dot["cohorts"]["placement"]
        lumped = dot["cohorts"]["default"]
        self.assertEqual([p["id"] for p in placement["points"]], ["weak", "repaired"])
        self.assertEqual([p["id"] for p in lumped["points"]], ["folded", "weak", "select", "compact"])
        self.assertEqual(placement["fronts"]["power"], ["repaired"])
        self.assertEqual(lumped["fronts"]["power"], ["compact"])
        self.assertEqual(dot["rejected"]["pin"], "t276")
        for p in placement["points"]:
            self.assertEqual(p["intervals"], 9)
            self.assertAlmostEqual(p["density"], 1e9 / (720 * p["area"]), places=5)
        report["weak"]["placement"]["fresh"]["launches"] = 6
        with self.assertRaisesRegex(ValueError, "inconsistent dot measurement"):
            dot_frontiers(report)

    def test_clocked_dot_cannot_represent_a_tile(self):
        dot = json.loads(SURFING.read_bytes())["registered_dot"]
        self.assertEqual(dot["stored_bits"], 10*dot["launches"])
        with self.assertRaisesRegex(ValueError, "full 2×2"):
            clocked_tile(Sources(), dot)

    def test_strict_dominance_preserves_ties_and_excludes_rejects(self):
        a = dict(id="a", area=2, period=3, latency=6)
        tied = dict(a, id="b")
        smaller = dict(a, id="c", area=1, period=4)
        faster = dict(a, id="d", area=3, period=2, latency=4)
        slower = dict(a, id="e", period=4)
        reject = dict(a, id="x", period=None)
        rows = [a, tied, smaller, faster, slower, reject]
        self.assertEqual(frontier(rows, "area"), ["a", "b", "c", "d"])
        self.assertEqual(frontier(rows, "latency"), ["d"])

    def test_offset_at_femtosecond_precision(self):
        row = dict(design="wave", k=2, register_depth=1, family="wave", period_ps=1000,
                   max_period_ps=2000, phase_mode="free", grid_ps=1, reason="setup")
        for phase, count in ((-.001, 2), (0, 2), (.001, 3)):
            r = dict(row, capture_phase_ps=phase, latency_ps=2000+phase)
            p = point(r, {"area_um2": 1}, {1000: dict(passed=True, words=10000)}, "free")
            self.assertEqual((p["waves"], p["words"]), (count, 10000 if phase == 0 else 0))

    def test_exact_simulation_match_avoids_gaps_in_period_windows(self):
        row = dict(design="wave", k=2, register_depth=1, family="wave", period_ps=1000,
                   max_period_ps=2000, phase_mode="fixed", grid_ps=100, reason="setup",
                   intervals_ps=[[1000, 1100], [1400, 2000]], latency_ps=2000, capture_phase_ps=0)
        probes = {t: dict(passed=t != 1000, words=10000) for t in [1000, 1050, 1300, 1500]}
        self.assertIsNone(point(row, {"area_um2": 1}, probes, "fixed")["period"])
        p = point(row, {"area_um2": 1}, probes, "sdf")
        self.assertEqual((p["period"], p["latency"]), (1500, 3000))


class Records(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = collect()

    def test_projections_are_outside_tile_schedules(self):
        projections = dot_projections(self.data["dot"])
        baseline = [p for p in projections if p["model"] in ("default", "placement", "routed_folded")]
        self.assertEqual(len(baseline), 7)
        self.assertEqual(len({p["id"] for p in projections}), len(projections))
        for p in projections:
            self.assertEqual(p["area"], 4*p["dot"]["cell_area"])
            self.assertEqual(p["latency"], p["dot"]["read"])
            self.assertNotIn(p["id"], self.data["demo"])
            self.assertIn(p["source"], self.data["sources"])
        self.assertEqual(projections[14]["design"], "Single rail · Balanced lean 2-bank · 1480 ps")
        optimized = json.loads(OPTIMIZED_DOTS.read_bytes())
        historical = projections[9:9+len(optimized)]
        self.assertEqual([p["dot"]["id"] for p in historical], list(optimized))
        for p in historical:
            fresh = optimized[p["dot"]["id"]]["fresh"]
            self.assertEqual(p["dot"]["occupied_pj"], fresh["occupied_pj"])
            self.assertEqual(p["dot"]["energy"], fresh["energy_fj_per_word"]/1000)

    def test_lean_comparison_uses_matched_bursts_and_unrounded_values(self):
        dot = self.data["dot"]
        comparison = dot["lean_comparison"]
        self.assertEqual(comparison["weak_ps"], 820)
        self.assertIn(comparison["inputs"], self.data["sources"])
        reference, *variants = comparison["trials"]
        projections = dot_projections(dot)
        self.assertEqual(reference["id"], projections[14]["dot"]["id"])
        self.assertEqual([v["id"] for v in variants], [p["dot"]["id"] for p in projections[16:]])
        for v, p in zip(variants, projections[16:]):
            measured = p["dot"]
            self.assertEqual(v["gap"], measured["period"] - 820)
            self.assertEqual(v["occupied_pj"], measured["occupied_pj"])
            self.assertEqual(v["burst_pj"], measured["energy"])
            self.assertAlmostEqual(v["core_density"], measured["density"])
            self.assertAlmostEqual(v["cell_density"]/4, 1e9/(p["period"]*p["area"]))
            self.assertEqual(v["energy_ok"], v["occupied_pj"] <= reference["occupied_pj"])
            self.assertEqual(v["density_ok"], v["core_density"] >= reference["core_density"]
                             and v["cell_density"] >= reference["cell_density"])

    def test_new_markers_require_all_four_bursts_and_exclude_stress_failures(self):
        dot = self.data["dot"]
        projections = dot_projections(dot)
        comparison = {t["id"]: t for t in dot["lean_comparison"]["trials"]}
        markers = set()
        for path in NEAR_NS.glob("*.json"):
            circuit = json.loads(path.read_bytes())
            if circuit["verdict"] != "pass":
                self.assertNotIn(relative(path), [p["source"] for p in projections])
                trial, = (t for t in dot["incomplete_trials"] if t["source"] == relative(path))
                self.assertEqual(trial["verdict"], circuit["verdict"])
                roles = [k for k in ("training", "fresh", "challenge", "holdout") if k in circuit]
                self.assertEqual(trial["launches"], sum(circuit[k]["launches"] for k in roles))
                self.assertEqual(trial["matched"], sum(
                    a == b for k in roles for a, b in zip(circuit[k]["expected_words"], circuit[k]["observed_words"])))
                self.assertNotIn("density", trial)
                continue
            marker = circuit["marker"]
            markers.add(marker)
            projection = projections[marker - 1]
            point, cohort = projection["dot"], dot["cohorts"][projection["model"]]
            self.assertEqual(point["marker"], marker)
            self.assertEqual(point["stress_source"], relative(path))
            self.assertEqual(point["source"], relative(OPTIMIZED_DOTS if marker == 24 else path))
            self.assertEqual(point["occupied_pj"], circuit["fresh"]["occupied_pj"])
            self.assertEqual(point["d_margin_ps"], circuit["min_d_margin_ps"])
            self.assertTrue(point["has_holdout"])
            self.assertEqual(sum(circuit[k]["launches"] for k in ("training", "fresh", "challenge", "holdout")), 32)
            self.assertEqual(projection["words"], 12)
            self.assertEqual(comparison[point["id"]]["gap"], circuit["schedule"]["period_ps"] - 820)
            self.assertEqual([s["label"] for s in point["stress"]], list(circuit["stress"]))
            for stress in point["stress"]:
                burst = circuit["stress"][stress["label"]]
                self.assertEqual(stress["errors"], burst["errors"])
                self.assertEqual(stress["d_failures"], burst["d_failures"][:2])
                traces = circuit["schedule"].get("calibration", {}).get("traces", {})
                self.assertEqual(stress["calibration"], stress["label"] in traces)
                if stress["verdict"] == "fail":
                    self.assertFalse(comparison[point["id"]]["stress_ok"])
                    for members in cohort["fronts"].values():
                        self.assertNotIn(point["id"], members)
        self.assertEqual(markers, {p["dot"]["marker"] for p in projections if "marker" in p["dot"]})

    @unittest.skipUnless(LEAN_TILE.is_file(), "shared tile evidence not installed")
    def test_full_tile_uses_its_own_route_and_read(self):
        circuit = json.loads(LEAN_TILE.read_bytes())
        tile = self.data["demo"]["p15_tile_tt"]
        self.assertEqual(tile["source"], relative(LEAN_TILE))
        self.assertEqual((tile["period"], tile["latency"], tile["area"], tile["core"]),
                         (circuit["schedule"]["period_ps"], circuit["read_ps"],
                          circuit["route"]["cell_area_um2"], circuit["route"]["core_area_um2"]))
        self.assertEqual(tile["checks"], [8, 12, 6, 6])
        self.assertEqual(tile["occupied_pj"], circuit["fresh"]["occupied_pj"])
        self.assertEqual(tile["intervals"], circuit["fresh"]["occupied_periods"])
        self.assertEqual(tile["pj"], circuit["fresh"]["energy_fj_per_word"]/1000)
        self.assertAlmostEqual(1e9/(tile["area"]*tile["period"]), circuit["gtiles_s_mm2_cell"])
        self.assertAlmostEqual(tile["core_density"], 1e9/(tile["core"]*tile["period"]))
        footprint = self.data["areas"][tile["group"]]
        self.assertEqual(footprint["parts"][3], 0)
        self.assertAlmostEqual(sum(footprint["parts"]), tile["area"])
        self.assertNotIn("p15_tile_tt", [p["id"] for p in dot_projections(self.data["dot"])])
        self.assertTrue(all("p15_tile_tt" not in {p["id"] for p in case["points"]}
                            for case in self.data["combined"].values()))
        fronts = snapshot(self.data)["mixed_default"]
        if "p24_tile_tt" not in self.data["demo"]:
            self.assertIn("p15_tile_tt", fronts["tt"]["efficiency"])
        self.assertTrue(all("p15_tile_tt" not in ids for tag in ("ff", "ss") for ids in fronts[tag].values()))

    @unittest.skipUnless(SPLIT_TILE.is_file(), "split tile evidence not installed")
    def test_shared_split_tile_uses_measured_routing_and_latency(self):
        projection = dot_projections(self.data["dot"])[23]
        for path, group in SHARED_TILES.items():
            if path == LEAN_TILE or not path.is_file():
                continue
            circuit = json.loads(path.read_bytes())
            tile = self.data["demo"][f"{group}_tt"]
            self.assertEqual((tile["source"], tile["period"], tile["latency"]),
                             (relative(path), circuit["schedule"]["period_ps"], circuit["read_ps"]))
            self.assertEqual(tile["area"], circuit["route"]["cell_area_um2"])
            self.assertEqual(tile["checks"], [8, 12, 6, 6])
            self.assertEqual(tile["occupied_pj"], circuit["fresh"]["occupied_pj"])
            self.assertEqual(tile["intervals"], circuit["fresh"]["occupied_periods"])
            self.assertEqual(self.data["areas"][group]["total"], tile["area"])
            self.assertNotEqual(projection["period"], tile["period"])
        self.assertNotIn(projection["id"], snapshot(self.data)["mixed_default"]["tt"]["area"])

    def test_repaired_footprint(self):
        groups = self.data["dot"]["parts"]
        weak, repaired = ({row["label"]: row["cells"] for row in groups[name]}
                          for name in ("weak", "repaired"))
        self.assertEqual(repaired["Static AND"], 64)
        self.assertEqual(repaired["Static relays"], 22)
        self.assertEqual(repaired["Timed relays"], 8)
        self.assertEqual(weak["Timed relays"] - repaired["Static relays"] - repaired["Timed relays"], 28)
        self.assertEqual(weak["Timing distribution"] - repaired["Timing distribution"], 16)
        self.assertAlmostEqual(sum(row["area"] for row in groups["repaired"]), 9721.824)

    def test_boundaries_and_coverage(self):
        self.assertEqual(len(self.data["cases"]), 36)
        for key, case in self.data["combined"].items():
            corner, guard, step, mode = key.split("/")
            for p in case["points"]:
                if not p["period"]:
                    self.assertTrue(p["reason"])
                    continue
                t = p["period"]
                self.assertEqual(t % int(step), 0)
                if mode != "free" or p["depth"] > 1:
                    self.assertEqual(p["phase"], 0)
                    floors = self.data["limits"][f"{p['design']}/{corner}/{guard}"]
                    self.assertGreaterEqual(t, max(floors.values()))
                if p["depth"] > 1:
                    self.assertIsNone(p["waves"])
                    self.assertEqual(p["latency"], p["depth"]*t)
                if mode == "sdf" or p["words"]:
                    self.assertGreaterEqual(p["words"], 10000)
                    self.assertEqual(p["phase"], 0)
                    probes = self.data["gates"][f"{p['design']}/{corner}/{p['k']}"]
                    self.assertTrue(probes[t]["passed"])

    def test_joint_frontier(self):
        saved = snapshot(self.data)
        for key, case in self.data["cases"].items():
            members = set(saved["cases"][key]["settings"])
            for axis in ("area", "latency"):
                # A pairwise tie can still lose on the third coordinate.
                for name in case["fronts"][axis]:
                    p = next(q for q in case["points"] if q["id"] == name)
                    self.assertTrue(any(q["id"] in members and q[axis] == p[axis] and
                                        q["period"] == p["period"] for q in case["points"]))

    def test_launch_clock_experiments_are_opt_in(self):
        names = set(self.data["alternate"])
        self.assertIn("tile_k3phase", names)
        for key, case in self.data["combined"].items():
            original = self.data["cases"][key]["points"]
            self.assertFalse(any(p["design"] in names for p in original))
            self.assertEqual([p for p in case["points"] if p["design"] not in names], original)
        fine = self.data["cases"]["tt/0/1/fixed"]["points"]
        k3d = next(p for p in fine if p["id"] == "tile_k3d/3")
        self.assertEqual((k3d["windows"], k3d["latency"]), ([[1591, 1593]], 4773))
        self.assertNotIn("tile_k3d/tt/4", self.data["gates"])

    def test_shifted_counterexample(self):
        pair = [r for r in self.data["observed"] if r["design"] == "tile_k3d" and r["period"] == 1336]
        good, = [p for p in pair if p["passed"]]
        bad, = [p for p in pair if p["directed"]]
        self.assertEqual((good["phase"], good["drive"], good["high"], good["k"]), (-653, "launch0", 742, 4))
        for key in ("sdf", "phase", "drive", "high", "k"):
            self.assertEqual(good[key], bad[key])
        self.assertEqual((good["matched"], bad["matched"], bad["failure"]["bit"]), (10000, 16, 35))
        self.assertEqual(bad["failure"]["time_fs"]-bad["failure"]["last_change_fs"], 3236)

    def test_surfing_burst_evidence(self):
        demo = self.data["demo"]
        tx = demo["fanout_tt_480"]
        self.assertEqual((tx["latency"], tx["launches"], tx["period"]), (1560, 6, 480))
        self.assertEqual(tx["area"], self.data["areas"]["fanout"]["total"])
        relay = demo["pruned_psbuf_tt_480"]
        self.assertEqual((relay["area"], relay["latency"], relay["fall10"]), (98643.3568, 1440, -12.384))
        self.assertEqual(self.data["areas"]["cut2_inset"]["total"], 54030.5696)
        self.assertEqual(self.data["areas"]["cut2_inset"]["tested"], 520)
        self.assertEqual(self.data["areas"]["tail3_inset"]["tested"], 480)
        centered = demo["fanout_d41_tt_460"]
        self.assertEqual((centered["drive"], centered["clear"], centered["fall10"]), (41, True, 106.621))
        for name, latency in (("inset_gds_tt_520", 1500), ("inset_gds_w095_tt_480", 1540),
                              ("inset_gds_w095_ff_330", 950)):
            self.assertEqual((demo[name]["clear"], demo[name]["latency"]), (True, latency))
        strong, static = demo["strong_gds_tt_480"], demo["cut2_psbuf_tt_480"]
        self.assertEqual((strong["area"], strong["drive"], strong["latency"], strong["clear"]),
                         (61297.5392, 70, 1460, True))
        self.assertEqual((static["area"], static["fall10"], static["clear"]), (95890.7168, -12.384, False))
        self.assertEqual(demo["fanout_tt_460"]["fall10"], -25.898)
        self.assertEqual(demo["fanout_tt_450"]["fall50"], -2.615)
        for key, r in self.data["areas"].items():
            periods = [p["period"] for p in demo.values() if p.get("group") == key and
                       p["corner"] == "tt" and p["accepted"] is not False]
            self.assertEqual(min(periods, default=None), r["tested"])
        self.assertEqual([round(r["saving"], 2) for r in self.data["energy"]], [17.40, 10.04])

    def test_default_mixed_fronts(self):
        tt = snapshot(self.data)["mixed_default"]["tt"]
        for kind in ("area", "latency", "joint"):
            self.assertIn("fanout_d70_tt_400", tt[kind])
            self.assertNotIn("pipe6/6", tt[kind])
            self.assertNotIn("inset_gds_w095_tt_440", tt[kind])
            self.assertNotIn("inset_gds_w095_tt_460", tt[kind])
            self.assertNotIn("cut2_psbuf_tt_480", tt[kind])
        # Same footprint and period tie for area. A later read loses on latency.
        self.assertIn("inset_gds_w095_tt_520", tt["area"])
        self.assertIn("inset_gds_tt_520", tt["area"])
        self.assertNotIn("inset_gds_w095_tt_520", tt["joint"])
        self.assertIn("inset_gds_w095_tt_480", tt["efficiency"])
        self.assertIn("inset_gds_w095_tt_480", tt["area"])
        self.assertEqual(self.data["demo"]["inset_gds_w095_tt_480"]["latency"], 1540)

    def test_mixed_comparison_uses_the_same_corner_and_strict_dominance(self):
        for tag, fronts in snapshot(self.data)["mixed_default"].items():
            rows = {p["id"]: p for p in self.data["cases"][f"{tag}/0/1/fixed"]["points"]
                    if p["period"] and p["kind"] != "wave"
                    and (tag,p["design"],p["period"]) != ("tt","pipe6",1379)}
            rows.update({k: p for k, p in self.data["demo"].items()
                         if p.get("corner") == tag and p.get("clear", True) and p["accepted"] is not False})
            for axis in ("area", "latency", "joint", "efficiency"):
                def cost(p):
                    t, a, l = p["period"], p["area"], p["latency"]
                    return {"area": (t,a), "latency": (t,l), "joint": (t,a,l), "efficiency": (t*a,l)}[axis]
                costs = {name: cost(p) for name, p in rows.items()}
                winners = [key for key, c in costs.items() if not any(
                    d != c and all(x <= y for x, y in zip(d, c)) for d in costs.values())]
                self.assertCountEqual(fronts[axis], winners, (tag, axis))

    def test_circuit_scope_and_readouts(self):
        points = self.data["demo"]
        loaded, routed = points["loaded_tt_480"], points["wire_tt_960"]
        self.assertEqual((loaded["area"], loaded["latency"], loaded["peak"]), (54891.3952, 2120, 2))
        self.assertAlmostEqual(sum(self.data["areas"]["loaded"]["parts"]), loaded["area"])
        self.assertEqual((routed["area"], routed["latency"], routed["peak"]), (61297.5392, 2130, 1))
        self.assertGreater(routed["core"], routed["area"])
        for p in (routed, loaded):
            self.assertGreater(min(p["before"], p["after"]), 20)
        failed = points["inset_gds_w095_tt_440"]
        self.assertTrue(failed["short_pass"] and not failed["accepted"])
        self.assertIn(failed["witness"], self.data["sources"])
        split, = (r for r in self.data["splits"] if r["name"] == "tail3_w095" and r["period"] == 480)
        self.assertEqual((split["read"], split["margin"]), (1540, [87.5, 42.5]))

    def test_routing_reset_controls(self):
        routing, points = self.data["routing"], self.data["demo"]
        for key, pin in (("carry700", "n1202"), ("tile640_coupled", "n574")):
            self.assertEqual(routing[key]["reset"]["pin"], pin)
            self.assertEqual(routing[key]["errors"], {"data_overlap":1, "sink_overlap":2})
            self.assertFalse(routing[key]["passed"])
            self.assertNotIn(key, points)
        self.assertNotIn("split700", points)
        self.assertNotIn("trimcarry700", points)
        self.assertEqual(points["trim700"]["controls"], [routing["trimcarry700"]["source"]])
        self.assertIn(routing["tile680_heldout"]["source"], points["tile680_coupled"]["controls"])
        self.assertIn(routing["tile680_directed"]["source"], points["tile680_coupled"]["controls"])
        self.assertEqual(routing["tile680_directed"]["bits"], 1160)
        self.assertTrue(points["guide660_coupled"]["accepted"])
        self.assertEqual(points["guide660_coupled"]["probes"][0]["launches"], 9)
        self.assertIn(routing["guide660_extended"]["source"], points["guide660_coupled"]["controls"])
        self.assertFalse(routing["guide640_directed"]["passed"])
        self.assertIn(routing["guide640_heldout"]["source"], points["guide640_coupled"]["controls"])
        for key in ("guide640_coupled", "guide640_heldout"):
            self.assertEqual(routing[key]["products"], 256)
        probes = points["tile680_coupled"]["probes"]
        self.assertEqual([p["launches"] for p in probes], [7, 9])
        self.assertEqual(probes[1]["reset"]["volts"], .177)
        self.assertEqual(points["tile650_coupled"]["probes"][0]["reset"]["volts"], .17761)
        self.assertFalse(points["tile650_coupled"]["accepted"])
        self.assertEqual(routing["tile650_coupled"]["counterexample"]["reset"]["volts"], .34281)
        self.assertEqual(self.data["areas"]["cut2_tx2"]["tested"], 680)
        self.assertEqual(points["guide640_coupled"]["probes"][0]["launches"], 7)
        self.assertFalse(points["guide640_coupled"]["accepted"])
        self.assertEqual(routing["guide640_coupled"]["counterexample"]["reset"]["pin"], "n331")
        self.assertEqual(points["tile650_coupled"]["forecast"]["warnings"]["reset"], 985)
        self.assertEqual(points["guide640_coupled"]["forecast"]["warnings"]["storage"], 106)
        self.assertEqual(routing["tile680_coupled"]["nets"], 2946)
        self.assertEqual(routing["tile680_coupled"]["caps"], 28367)
        self.assertTrue(all(not k.startswith(("dot","tight")) for k in points))

    def test_clocked_port_reads_do_not_override_hold(self):
        primary = self.data["demo"]["registered_tile"]
        self.assertEqual((primary["period"], primary["capture"], primary["latency"]), (624, 1872, 2656))
        self.assertEqual((primary["matching"], primary["slots"], primary["launches"]), (240, 9, 6))
        self.assertEqual(primary["slack"]["hold"], 8.241)
        self.assertEqual(primary["area"], self.data["areas"]["tile_reg"]["total"])
        self.assertFalse(primary["accepted"])
        self.assertIn("n379", primary["rejected"])
        self.assertIn(primary["witness"], self.data["sources"])
        key = "registered_tile_640"
        point = self.data["demo"][key]
        self.assertEqual((point["matching"], point["hold_bit"]), (240, 30))
        self.assertEqual((point["hold"], point["budget"]), (18.368, 38))
        self.assertFalse(point["accepted"])
        for members in snapshot(self.data)["mixed_default"]["tt"].values():
            self.assertNotIn(key, members)
            self.assertNotIn("registered_tile", members)
            self.assertNotIn("loaded_pvt_tt", members)

    def test_projected_area_and_loaded_clock_points_are_distinct(self):
        demo = self.data["demo"]
        target = self.data["experiments"]["stream_comparison"]["placement"]
        self.assertEqual(target["status"], "placement_only")
        self.assertAlmostEqual(target["density_crossover_ps"], 560.990, places=3)
        self.assertNotIn(target["area_um2"], [point["area"] for point in demo.values()])
        self.assertEqual(demo["weak_rc_tt"]["area"], 48396.416)
        self.assertEqual(demo["weak_rc_tt"]["accepted"], self.data["experiments"]["weak_power"]["passed"])
        for corner,spacing,peak in (("tt",624,2), ("ff",595,1), ("ss",3290,1)):
            point = demo["loaded_pvt_"+corner]
            self.assertEqual((point["period"], point["peak"], point["accepted"]), (spacing,peak,corner!="tt"))
            self.assertEqual(point["area"], 57885.5168)

    def test_coupled_corners_and_row_splits(self):
        points = self.data["demo"]
        self.assertFalse(self.data["routing"]["pvt_ff_auto"]["passed"])
        self.assertNotIn("pvt_ff_auto", points)
        for name, corner, read in (("ss","ss",6170), ("guide_ss","ss",6140),
                                   ("ff","ff",1250), ("guide_ff","ff",1230)):
            row = points["pvt_"+name]
            self.assertEqual((row["corner"], row["latency"]), (corner, read))
            self.assertGreaterEqual(min(row["before"], row["after"]), 20)
        for name in ("tile680_coupled", "guide640_coupled"):
            split = points[name]["split"]
            self.assertEqual(split["read"], points[name]["latency"])
            self.assertIn(split["source"], self.data["sources"])
        self.assertEqual(points["guide640_coupled"]["differential"]["read"], 1920)

    def test_off_grid_and_empirical_rates_are_kept_separate(self):
        def gated(group, grid, name):
            case = self.data[group][f"tt/0/{grid}/sdf"]
            return next(q for q in case["points"] if q["id"] == name)["period"]
        self.assertEqual(gated("cases", 1, "pipe8/8"), 1360)
        self.assertEqual(gated("cases", 1, "tile_k3d/3"), 1591)
        self.assertIsNone(gated("cases", 100, "tile_k3d/3"))
        self.assertEqual(gated("combined", 100, "tile_k3phase/2"), 2100)
        for design in ("tile_k3f", "tile_k3h", "tile_k3phase"):
            self.assertIsNone(gated("combined", 1, design+"/3"))
        hybrid = next(r for r in self.data["mixed"] if r["name"] == "hybrid3b")
        self.assertEqual((hybrid["period"], hybrid["matched"], hybrid["span"]), (1690, 10000, []))

    def test_three_wave_control(self):
        trials = self.data["gates"]["tile_k3/tt/3"]
        self.assertEqual((trials[2028]["failed"], trials[2030]["passed"]), (1931, True))
        self.assertEqual((trials[2028]["pulse"]["margin_fs"], trials[2030]["pulse"]["margin_fs"]),
                         (-1543, 457))
        for mode in ("fixed", "sdf"):
            case = self.data["cases"]["tt/0/1/"+mode]
            p = next(q for q in case["points"] if q["id"] == "tile_k3/3")
            self.assertIsNone(p["period"])
            self.assertEqual(p["reason"], "directional>hold")

    def test_every_gate_setting_uses_actual_edge_and_window(self):
        for key, case in self.data["combined"].items():
            corner, guard, step, mode = key.split("/")
            if mode != "sdf":
                continue
            static = self.data["combined"][f"{corner}/{guard}/{step}/fixed"]
            lookup = {q["id"]: q["windows"] for q in static["points"]}
            for p in case["points"]:
                probes = self.data["gates"].get(f"{p['design']}/{corner}/{p['k']}", {})
                eligible = [t for t, r in probes.items()
                            if r["passed"] and t % int(step) == 0 and
                            any(a <= t and (b is None or t <= b) for a, b in lookup[p["id"]])]
                self.assertEqual(p["period"], min(eligible, default=None), (key, p["id"]))
        saved = self.data["gates"]["tile_k3b/tt/3"]
        self.assertTrue(saved[1812]["passed"] and saved[1819]["passed"])
        fine = self.data["cases"]["tt/0/1/sdf"]
        chosen = next(p for p in fine["points"] if p["id"] == "tile_k3b/3")
        self.assertEqual(chosen["period"], 1819)

    def test_readme_clock_and_cost_table(self):
        def settings(guard):
            return {p["id"]: p for p in self.data["cases"][f"tt/{guard}/100/fixed"]["points"]}

        nominal, stressed = settings(0), settings(50000)
        rows = [s for s in (HERE/"README.md").read_text().splitlines() if s.startswith("| `")]
        self.assertGreaterEqual(len(rows), 8)
        for line in rows:
            name, label, *values = [s.strip() for s in line.strip("|").split("|")]
            edge = 1 if label == "One cycle" else int(label[1:])
            index = f"{name.strip('`')}/{edge}"
            point, guard = nominal[index], stressed[index]
            self.assertEqual(values, [f"{point['area']:,.0f}", f"{point['period']:,}",
                                      f"{1e6/point['period']:.2f}", f"{point['latency']:,}",
                                      f"{guard['period']:,}" if guard["period"] else "No window"])
