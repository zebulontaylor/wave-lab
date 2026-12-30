"""Reject stale captures and distinguish finite runs from static delay bounds."""

import json
import unittest

import audit
import tile_metrics


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = audit.controls({})

    def test_steady_state(self):
        tt = self.rows[audit.CUT]["corners"]["tt"]
        self.assertEqual(tt["capture_ps"], 6000)
        self.assertEqual(tt["million_tiles_s"], 333.333)
        self.assertEqual(tt["million_dots_s"], 1333.333)
        self.assertEqual(tt["billion_tiles_s_mm2"], 31.889)

    def test_density_accounts_for_period_and_area(self):
        control = self.rows[audit.CUT]
        same = audit.crossover(1000, 3 * control["routed_um2"], control)
        self.assertEqual(same["equal_density_period_ps"], 1000)
        self.assertEqual(same["equal_density_area_um2"], 31359)
        self.assertEqual(same["relative_density"], 1.0)

    def test_supply_interval_includes_drain(self):
        burst = audit.burst_supply(163.234106, 24200, 6)
        self.assertEqual(burst["pj_per_launch"], 27.2057)
        self.assertEqual(burst["average_mw"], 6.7452)
        with self.assertRaisesRegex(ValueError, "supply interval"):
            audit.burst_supply(1, 0, 6)

    def test_fast_read_preserves_the_phase(self):
        from check.verify import physical_case

        name = "optimized/traces/fanout_tt_tile_taper_wn1.15_480ps.json"
        summary = physical_case(name)
        run = audit.record(audit.PHYSICAL / name, {})
        ref = audit.record(audit.PHYSICAL / "reference/results/compact_cut15_tt.json", {})
        info = tile_metrics.reads(run, summary, ref)
        self.assertEqual(info["read_ps"], 1560)
        self.assertEqual(info["peak_inflight"], 2)
        self.assertLess(info["two_back_lead_ps"][1], 0)
        with self.assertRaisesRegex(ValueError, "latch schedule"):
            tile_metrics.reads(run, summary | {"capture_shift_ps": 0}, ref)

    def test_slowest_physical_copy_sets_the_lead(self):
        name = "optimized/traces/fanout_tt_tile_taper_wn1.15_800ps.json"
        run = audit.record(audit.PHYSICAL / name, {})
        # At launch 4 the last physical rise follows the 64-bit summary.
        run["overlap"][3]["input_span_ps"][1] = max(run["inputs"][4]["rise_ps"])
        with self.assertRaisesRegex(ValueError, "old-wave"):
            tile_metrics.overlap(run, 6)

    def test_correct_output_does_not_imply_clear_input(self):
        archive = audit.PHYSICAL / "compact/traces"
        for name, clear in (("tt_720", True), ("tt_480", False), ("pruned_psbuf_tt_480", False)):
            run = audit.record(archive / f"{name}.json", {})
            margins = run["input_margins"]
            guards = tile_metrics.launch_clearance(run, margins)
            self.assertGreater(guards["tx_50pct_ps"], 0)
            self.assertIs(guards["launch_guard_passed"], clear)
            # The final two launches are identical. No changed bit can limit this handoff.
            margins["tx_10pct"]["fall_to_next_ramp"]["new_word"] = 5
            with self.assertRaisesRegex(ValueError, "witness"):
                tile_metrics.launch_clearance(run, margins)

    def test_fitted_limit_is_separate_from_transistor_results(self):
        rows = audit.fast_replays({})
        self.assertTrue(rows["tt460"]["passed"])
        self.assertFalse(rows["tt450"]["passed"])
        self.assertTrue(rows["tt450"]["adjacent_passed"])
        self.assertEqual(rows["tt450"]["first_error"]["kind"], "recovery")
        self.assertEqual(rows["tt460_d41"]["lead_2"]["positive"], 10238)
        self.assertEqual(rows["tt400_d70"]["first_error"]["kind"], "recovery")
        self.assertLess(rows["tt400_d70"]["margins_ps"]["recovery"], 0)

    def test_trimmed_corner_runs_use_one_gate_library(self):
        from check.verify import physical_case

        designs = audit.record(audit.PHYSICAL / "area/dense.json", {})["designs"]
        for tag, period, read in (("tt", 520, 1510), ("ff", 330, 950), ("ss1800", 1800, 4700)):
            path = f"lean_pvt/traces/{tag}_w095.json"
            row = physical_case(path)
            run = audit.record(audit.PHYSICAL / path, {})
            cost = tile_metrics.dense_area(run, row["revision"], designs)
            self.assertIs(cost, designs["cut2_inset"])
            self.assertEqual((row["peak_inflight"], row["period_ps"], run["spine_wn_um"]), (2, period, .95))
            self.assertEqual(row["capture_cycles"] * period + row["capture_shift_ps"], read)

    def test_equal_rate_variants_remain_distinct(self):
        from check.verify import physical_case

        keys = [tile_metrics.trial_name(physical_case(f"lean_pvt/traces/{name}_w095.json"))
                for name in ("ff", "ff330_tail3")]
        self.assertEqual(keys, ["inset_gds_w095_ff_330", "tail3_inset_gds_w095_ff_330"])

    def test_routed_output_match_with_weak_transmitter(self):
        wire = audit.compact_wires({})
        self.assertFalse(wire["short_rc"]["common_q_bands_ps"])
        trial = wire["repair"]
        self.assertTrue(trial["common_q_bands_ps"])
        self.assertEqual((trial["verdict"], trial["errors"]["data_runt"]), ("fail", 1))
        self.assertTrue(wire["assisted"]["guarded_read_ps"])
        self.assertEqual(wire["assisted"]["errors"]["receiver_missing"], 1)
        self.assertEqual(wire["heavy"]["verdict"], "pass")
        self.assertLess(max(wire["heavy"]["lead_ps"]), 0)
        self.assertGreater(min(wire["heavy"]["last_lead_ps"]), 0)

    def test_extra_burst_changes_read_guard(self):
        report = audit.compact_witness({})
        readings = report["reads"]
        self.assertFalse(readings["1500"]["guarded"])
        self.assertTrue(readings["1540"]["guarded"])
        self.assertEqual(report["joint_guarded_ps"], [1515, 1562.5])
        self.assertEqual(audit.cut2_window({})["read_ps"], 1520)

    def test_extra_bursts_cover_success_and_missing_write(self):
        self.assertEqual(audit.compact_counterexample({})["failed_bit"], 18)
        self.assertEqual(audit.compact_reset({})["missed_reset"], {"sbuf": 17})
        self.assertGreater(audit.directed_tx4({})["two_back_lead_ps"][0], 0)

    def test_generated_dot_with_coupled_wires(self):
        trials = audit.compact_dots({})
        self.assertEqual(trials["auto720_coupled"]["verdict"], "pass")
        self.assertEqual(trials["auto640_coupled"]["verdict"], "fail")
        self.assertTrue(trials["auto640_coupled"]["guarded_read_ps"])
        self.assertEqual(trials["tight640_coupled"]["verdict"], "pass")
        self.assertTrue(all(x < 1.62 for x in trials["folded_tt680"]["peak_n216_v"].values()))
        self.assertIn(1920, trials["tight640_coupled"]["guarded_read_ps"])
        for stem in ("routed", "tight"):
            dot = audit.captured_dot({}, stem)
            self.assertEqual((dot["stored_bits"], dot["read_ps"]), (60, 2640))

    def test_routed_carry_reveals_reset_fault(self):
        runs = audit.compact_wires({})
        self.assertEqual((runs["split700"]["verdict"], runs["split700"]["peak_inflight"]), ("pass", 2))
        tx2 = runs["tile680_coupled"]
        self.assertEqual(runs["tile680_directed"]["combined_patterns"]["distinct"], 5136)
        self.assertEqual(runs["guide660_coupled"]["probe_bits"], 360)
        self.assertEqual(runs["guide660_extended"]["stored_bits"], 400)
        self.assertTrue(runs["guide660_extended"]["stress_passed"])
        self.assertFalse(runs["guide640_directed"]["stress_passed"])
        self.assertEqual((tx2["verdict"], tx2["peak_inflight"]), ("pass", 2))
        self.assertGreater(min(tx2["rx_lead_ps"]), 0)
        self.assertGreater(tx2["at_3t_bad_bits"], 0)
        fast = runs["tile650_coupled"]
        self.assertEqual(fast["at_3t_bad_bits"], 0)
        self.assertTrue(tx2["max_reset"]["volts"] < fast["max_reset"]["volts"] < .18)
        self.assertGreater(fast["model_warnings"]["reset"], 0)
        self.assertFalse(fast["stress_passed"])
        self.assertEqual(fast["counterexample"]["matching_bits"], 240)
        self.assertGreater(fast["counterexample"]["max_reset"]["volts"], .18)
        guide = runs["guide640_coupled"]
        self.assertEqual((guide["verdict"], guide["at_3t_bad_bits"]), ("pass", 0))
        self.assertGreater(guide["model_warnings"]["storage"], 0)
        self.assertFalse(any(tx2["model_warnings"].values()))
        self.assertGreater(tx2["probe_max_reset"]["volts"], tx2["max_reset"]["volts"])
        for first, extra in (("tile680_coupled", "tile680_heldout"), ("guide640_coupled", "guide640_heldout"),
                             ("trim700", "trimcarry700")):
            self.assertEqual(runs[first]["read_ps"], runs[extra]["read_ps"])
            for trial in (runs[first], runs[extra]):
                self.assertEqual(trial["stress_passed"], not first.startswith("guide"))
                self.assertGreater(min(trial["rx_lead_ps"]), 0)
                if first.startswith("guide"):
                    self.assertGreater(min(trial["products_rx_lead_ps"]), 0)
                    reason = trial["counterexample"]
                    self.assertEqual(reason["bad_guard_bits"], [1,0,0])
                    self.assertEqual(reason["alternate_errors"], {"data_overlap":1,"sink_overlap":2})
        for name, pin in (("carry700", "n1202"), ("tile640_coupled", "n574")):
            self.assertTrue(runs[name]["guarded_read_ps"])
            self.assertEqual((runs[name]["verdict"], runs[name]["max_reset"]["pin"]), ("fail", pin))

    def test_fully_routed_dot_detects_bad_launch_with_correct_reads(self):
        early = audit.registered_route({}, "registered-dot-early")
        final = audit.registered_route({}, "registered-dot")
        self.assertTrue(early["output_passed"] and final["passed"])
        self.assertFalse(early["passed"])
        self.assertLess(early["launch_slack_ps"]["tx_post"], 0)
        self.assertEqual(final["stored_bits"], 60)
        self.assertEqual(final["capture_ps"], 3*final["period_ps"])
        self.assertGreater(min(final["launch_slack_ps"].values()), 0)

    def test_registered_tile_hold_can_fail_despite_correct_bits(self):
        trial = audit.registered_route({}, "registered-tile-640")
        self.assertEqual((trial["matching_bits"], trial["hold_bit"]), (240, 30))
        self.assertGreater(trial["half_supply_margin_ps"]["hold"], 0)
        self.assertLess(trial["margin_ps"]["hold"], 0)
        self.assertFalse(trial["passed"])
        nominal = audit.registered_route({}, "registered-tile")
        self.assertEqual(nominal["cell_area_um2"], trial["cell_area_um2"])
        self.assertEqual(nominal["matching_bits"], 240)
        self.assertGreater(min(nominal["product_lead_ps"]), 0)
        self.assertGreater(nominal["margin_ps"]["hold"], 0)
        self.assertTrue(nominal["passed"])
        self.assertFalse(nominal["stress_passed"])
        self.assertEqual(nominal["counterexample"]["pin"], "n379")
        self.assertEqual(nominal["counterexample"]["matching_bits"], 360)
        self.assertEqual(nominal["counterexample"]["failed_gaps"], {"data_overlap":18, "sink_overlap":36})
        driver = audit.powered_driver({})
        self.assertTrue(driver["tile"]["passed"])
        self.assertFalse(driver["carry"]["passed"])
        self.assertGreater(driver["carry"]["max_reset"]["volts"], .18)

    def test_real_latches_and_flops_use_later_read(self):
        captured = audit.loaded_capture({})
        self.assertEqual((captured["stored_bits"], captured["capture_cycles"]), (240, 3))
        self.assertTrue(captured["common_ps"][0] < captured["read_ps"] < captured["common_ps"][1])
        self.assertGreater(min(captured["margin_ps"].values()), 0)

    def test_stream_cost_is_distinct_from_a_wired_operating_point(self):
        comparison = audit.stream_comparison({})
        self.assertEqual(comparison["pipe6"]["credited_results"], 0)
        self.assertEqual(comparison["placement"]["status"], "placement_only")
        cutoffs = {r["results"]: r["candidate_strict_max_ps"] for r in comparison["placement"]["bursts"]}
        self.assertEqual([cutoffs[n] for n in (6,32,256)], [894,631,582])
        weak = audit.weak_power({})
        self.assertTrue(weak["passed"])
        self.assertEqual(weak["cases"]["stress"]["bits"], 360)
        self.assertNotEqual(weak["cases"]["matched"]["area_projection_um2"],
                            comparison["placement"]["area_um2"])
        self.assertGreater(weak["ratios"]["pipe2d"]["burst_pj_per_tile"],
                           weak["ratios"]["pipe2d"]["occupied_pj_per_cycle"])

    def test_added_clock_loads_and_dot8_gate(self):
        rows = audit.loaded_corners({})
        self.assertEqual([rows[c]["read_ps"] for c in ("ff","tt","ss")], [1885,2656,10350])
        self.assertEqual([tag for tag, row in rows.items() if row["complete_overlap"]], ["tt"])
        gate = audit.dot8_gate({})
        self.assertEqual(gate["driver_pulses"], {"original":3060, "gated":1224})
        self.assertGreater(min(gate["min_guard_ps"].values()),5)

    def test_compact_row_threshold_controls(self):
        trials = audit.compact_thresholds({})
        self.assertFalse(trials["strong_gds"]["split_accepted"])
        self.assertFalse(trials["inset_gds"]["split_accepted"])
        self.assertTrue(trials["tt_w095"]["split_accepted"])
        self.assertGreaterEqual(min(trials["tt_w095"]["split_guard_ps"]), 20)
        tail = trials["tt480_tail3_w095"]
        self.assertTrue(tail["split_accepted"])
        self.assertEqual(tail["read_ps"], 1540)

    def test_fast_compact_tile_uses_two_waves_and_per_bit_reset(self):
        from check.verify import physical_case

        path = "lean/traces/tail3_w095_inset_gds_tt_440_d70_s180.json"
        summary = physical_case(path)
        run = audit.record(audit.PHYSICAL / path, {})
        ref = audit.record(audit.PHYSICAL / "reference/results/compact_cut15_tt.json", {})
        timings = tile_metrics.reads(run, summary, ref)
        self.assertEqual((timings["read_ps"], timings["peak_inflight"]), (1500, 2))
        self.assertLess(summary["min_spacer_ps"], 0)
        self.assertGreater(summary["min_pair_spacer_ps"], 0)
        self.assertGreaterEqual(min(p["min_fast_peak_v"] for p in run["levels"]), 1.62)

    def test_macro_pulse_loss_survives_step_change(self):
        pairs = audit.macro_controls({})
        for step in (2, 6):
            self.assertTrue(pairs[f"on_{step}ps"]["metal_passed"])
            self.assertFalse(pairs[f"off_{step}ps"]["metal_passed"])

    def test_routed_failure_requires_the_same_spef_and_wrong_bits(self):
        def read(path):
            return audit.record(audit.PHYSICAL / path, {})

        failed = read("extracted/evidence/spines_sized_tt.json")
        route = read("wires/spines.json")
        words = read("tile/v1b/tile.json")["source"]["words"]
        self.assertEqual(audit.routed_failure(failed, route, words)["bad_bits"], [0, 5, 8])
        failed["reads"][1]["high"] = failed["reads"][1]["expected"]
        with self.assertRaisesRegex(ValueError, "routed read"):
            audit.routed_failure(failed, route, words)
        route["sha256"]["routed.spef"] = ""
        with self.assertRaisesRegex(ValueError, "routed trial"):
            audit.routed_failure(failed, route, words)

    def test_settled_tile(self):
        tile = audit.settled({})
        self.assertEqual((tile["depth"], tile["cells"], tile["functional_launches"]),
                         (16, 1936, 10000))

    def test_variation_replay_uses_cae_traces(self):
        audit.verify_replay(self.rows, {})

    def test_phase_comparison_removes_one_period(self):
        run = dict(pair_rise_ps=[[1010, 1030, 1010], [1560, 1550, 1570]],
                   output_words=[4]*4, period_ps=550, spread_ps=[0, 30, 10])
        self.assertEqual(audit.spreads(run), [0, 30, 10])
        run["output_words"][2] = 3
        with self.assertRaisesRegex(ValueError, "phase experiment"):
            audit.spreads(run)

    def test_threshold_sample_cannot_move(self):
        def trial(t, lo, hi):
            return dict(failures=[], root=dict(window_ps=[lo, hi], sample_ps=t, missed_bits=0))

        trial_set = {"tt_on_all_0_0": trial(10, 5, 15), "tt_on_all_-25_25": trial(10, 6, 18),
                     "tt_on_all_25_-25": trial(10, 4, 12)}
        expected = dict(sample_ps=10, window_ps=[6, 12], margin_ps=2)
        self.assertEqual(audit.threshold_margin(trial_set, "on", True), expected)
        trial_set["tt_on_all_25_-25"]["root"]["sample_ps"] = 8
        with self.assertRaisesRegex(ValueError, "receiver offset"):
            audit.threshold_margin(trial_set, "on", True)

    def test_xor_overlap_uses_earliest_fall(self):
        cells = {"cells": [dict(op="sxor", pattern="01", fanout=1, min_overlap_ps=54)]}
        inputs = [dict(bit=0, rise_ps=80, width_ps=65), dict(bit=1, rise_ps=100, width_ps=120)]
        event = dict(op="sxor", pattern="01", level=16, input_pulses=inputs, margin_ps=-9)
        self.assertEqual(audit.xor_overlap(event, cells), dict(overlap_ps=45, required_ps=54))
        inputs[1]["rise_ps"] -= 10
        with self.assertRaisesRegex(ValueError, "XOR deficit"):
            audit.xor_overlap(event, cells)

    def test_wrong_ff_word_from_latch_events(self):
        run = audit.record(audit.PHYSICAL / "tile/dot4_ff.json", {})
        self.assertEqual(audit.failed_dot(run)["actual"], [0, 644, 333, 411])
        # A corrected sample in the summary alone cannot repair a lost pulse.
        run["failure"]["stored_words"][1] = 900
        with self.assertRaisesRegex(ValueError, "different pulses"):
            audit.failed_dot(run)

    def test_stress_counts_reject_partial_pass(self):
        row = dict(passed=True, good=10000, errors={}, first_error=None,
                   margins_ps=dict(setup=100, hold=50, overlap=5))
        fields = {f"{key}{sign}5": row for key in ("common", "differential", "x", "y", "split")
                  for sign in ("+", "-")}
        fields["nominal"] = row
        study = dict(long=fields, short={"independent": [0, None] * 16})
        self.assertEqual(audit.stress_counts(study, 1000)["independent_passes"], 16)
        fields["common+5"] = dict(row, good=9999, first_error={"launch": 503})
        with self.assertRaisesRegex(ValueError, "verdict"):
            audit.stress_counts(study, 1000)

        fields["common+5"] = dict(row, margins_ps=dict(setup=100, hold=50, overlap=-.3))
        with self.assertRaisesRegex(ValueError, "negative margin"):
            audit.stress_counts(study, 1000)

    def test_fixed_clock(self):
        self.assertEqual([self.rows[k]["tt_3200ps_ppm"] for k in audit.DESIGNS],
                         [67907, 93837, None])

    def test_setup_at_vcs_period(self):
        tt = self.rows[audit.CUT]["corners"]["tt"]
        self.assertIsNone(tt["guarded_ppm"])
        self.assertEqual(tt["fastest_ps_by_ppm"]["0"], 3100)
        self.assertEqual(tt["fastest_ps_by_ppm"]["50000"], 3200)

    def test_no_code(self):
        ss = self.rows["tile_cm2700"]["corners"]["ss"]
        self.assertEqual(ss["guarded_ppm"], 11683)
        self.assertIsNone(ss["fastest_ps_by_ppm"]["50000"])

    def test_no_skipped_capture(self):
        layout = json.loads((audit.CAL / "results.json").read_text())[audit.CUT]
        run = json.loads((audit.CAL / audit.CUT / "fixed.json").read_text())
        pins = run["cases"]["tt_3000"]["pins"]
        next(iter(pins.values()))["last_capture_fs"] += 3000000
        with self.assertRaisesRegex(ValueError, "misaligned"):
            audit.gate_period(run, "tt", layout, {"calibrated": {"period_ps": 3000}}, True)

    def test_invalid_throughput(self):
        for period, area in ((0, 1), (float("nan"), 1), (1, float("inf")), (1, -2)):
            with self.assertRaises(ValueError):
                audit.rates(period, area)


if __name__ == "__main__":
    unittest.main()
