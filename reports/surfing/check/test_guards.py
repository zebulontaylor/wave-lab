"""Distinguish correct samples, complete internal resets and safe launch timing."""

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check import verify
from check.lean import rejection, same_transient
from check.spice import DIRECTED_FANOUT, DIRECTED_INDICES, check_chain, directed_fanout, fanout_model


def load(path):
    return json.loads((verify.PHYSICAL / path).read_bytes())


class Guards(unittest.TestCase):
    def test_compact_read_is_correct_with_a_launch_overlap(self):
        case = "compact/traces/tt_480.json"
        row = verify.physical_case(case)
        self.assertEqual(row["guards"], dict(tx_10pct_ps=-10.369, tx_50pct_ps=22.023,
                                             q_before_ps=112.5, q_after_ps=192.5))
        data = load(case)
        data["input_margins"]["tx_10pct"]["fall_to_next_ramp"]["ps"] = 10.369
        with self.assertRaisesRegex(ValueError, "wrong TX 10%"):
            verify.verify_spice(data, "tile", "tt", rev="fused", period_ps=480)

    def test_stable_q_requires_both_voltage_limits(self):
        data = load("compact/traces/tt_720.json")
        data["q_thresholds"]["q2"]["90"]["rise_ps"][0] = data["q"][1]["time_ps"]+1
        with self.assertRaisesRegex(ValueError, "Q q2 outside stable"):
            verify.verify_spice(data, "tile", "tt", rev="fused", period_ps=720)

    def test_lean_launch_failure_survives_correct_receivers(self):
        path = "lean/traces/pruned_primary_tt_480.json"
        row = verify.physical_case(path)
        self.assertFalse(row["accepted"])
        self.assertGreater(row["guards"]["q_before_ps"], 100)
        data = load(path)
        data["accepted"] = True
        with self.assertRaisesRegex(ValueError, "wrong lean launch guard"):
            verify.verify_spice(data, "tile", "tt", rev="primary", period_ps=480)

    def test_internal_reset_is_checked_even_when_outputs_match(self):
        data = load("lean/traces/pruned_primary_tt_480.json")
        data["data_gaps"]["worst_by_cell"]["sand"]["residual_v"] = .11*data["supply_v"]
        with self.assertRaisesRegex(ValueError, "bad reset witness"):
            verify.verify_spice(data, "tile", "tt", rev="primary", period_ps=480)

    def test_earlier_sums_still_need_their_actual_spine_levels(self):
        model = fanout_model("tt", 480, "cut2_psbuf")
        graph = model["graph"]
        levels = {node["id"]: node["level"] for node in graph["nodes"]}
        outputs = [levels[i] for i in graph["outputs"]]
        self.assertEqual(sorted(outputs), [9]*28 + [10]*4 + [11]*8)
        check_chain(model["deck"], model["pins"], groups=model["groups"], output_levels=outputs)
        outputs[0] += 1
        with self.assertRaisesRegex(ValueError, "designated timing level"):
            check_chain(model["deck"], model["pins"], groups=model["groups"], output_levels=outputs)

    def test_third_wave_uses_the_oldest_earliest_output(self):
        path = "optimized/traces/fanout_tt_tile_taper_wn1.15_460ps.json"
        self.assertEqual(verify.physical_case(path)["peak_inflight"], 3)
        data = load(path)
        row = data["three_words"][0]["older"]
        row[0]["before_first_old_output_ps"] = row[1]["before_first_old_output_ps"]
        with self.assertRaisesRegex(ValueError, "wrong old arithmetic"):
            verify.verify_spice(data, "tile", "tt", rev="fanout", period_ps=460)

    def test_retimed_receivers_retain_all_physical_edges(self):
        stem = "lean/traces/tail3_w095_inset_gds_tt_480_d70"
        row = verify.physical_case(stem+"_s60.json")
        self.assertGreater(row["min_pair_spacer_ps"], 0)
        self.assertFalse(row["common_spacer"])
        data = load(stem+"_s60.json")
        first = data["pins"]["outputs"][0][0]
        data["output_timing"]["f"+first[1:]]["rise_ps"].pop()
        with self.assertRaisesRegex(ValueError, "different transient"):
            same_transient(data, load(stem+".json"))

    def test_correct_words_cannot_hide_a_weak_clock(self):
        data = load("lean_pvt/traces/ff.json")
        data["edges"]["f512"]["peak_v"] = [data["supply_v"]]*6
        with self.assertRaisesRegex(ValueError, "weak leaf"):
            rejection(data, "cut2", "inset_gds", 304, 40, corner="ff", runt=("f512", 1.75342))

    def test_staggered_results_distinguish_early_bits_from_a_whole_word(self):
        path = "lean_pvt/traces/ss_w095.json"
        row = verify.physical_case(path)
        self.assertEqual((row["peak_inflight"], row["launches_before_final_output"]), (1, 5))
        data = load(path)
        data["control_reads"][1]["samples"][0]["wrong_mask"] ^= 1
        with self.assertRaisesRegex(ValueError, "control masks"):
            verify.verify_spice(data, "tile", "ss", rev="inset_gds", period_ps=2040, pvt="ss_w095")

    def test_directed_trial_keeps_the_same_clock_and_operands(self):
        nominal = fanout_model("tt", 400, "fanout_d70")
        directed = directed_fanout(nominal)
        self.assertNotEqual(directed["source"]["words"], nominal["source"]["words"])
        changed = nominal["deck"].replace("Vclk clk", "Vclk disconnected", 1)
        with self.assertRaisesRegex(ValueError, "unexpected directed deck change"):
            directed_fanout(nominal | {"deck": changed})
        data = load("optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70.json")
        data["directed_indices"] = list(reversed(DIRECTED_INDICES))
        with self.assertRaisesRegex(ValueError, "wrong directed indices"):
            verify.verify_spice(data, "tile", "tt", rev=DIRECTED_FANOUT, period_ps=400)
        data["directed_indices"].reverse()
        with self.assertRaisesRegex(ValueError, "different circuit"):
            verify.verify_spice(data, "tile", "tt", rev=DIRECTED_FANOUT, period_ps=400)

    def test_directed_read_keeps_early_failures_and_the_third_wave(self):
        path = "optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70_stress.json"
        row = verify.physical_case(path)
        self.assertEqual(row["directed_indices"], [0, 1, 8400, 8401, 8402, 8403])
        self.assertEqual(row["peak_inflight"], 3)
        self.assertEqual([r["passed"] for r in row["read_trials"]], [False]*3+[True])
        data = load(path)
        data["read_trials"].pop(2)
        with self.assertRaisesRegex(ValueError, "read schedule"):
            verify.verify_spice(data, "tile", "tt", rev=DIRECTED_FANOUT, period_ps=400)

    def test_trimmed_corner_still_rejects_a_weak_clock(self):
        data = load("lean_pvt/traces/ff330_tail3_w095.json")
        data["clock_windows"]["leaves"]["runts"] = 1
        with self.assertRaisesRegex(ValueError, "weak leaves"):
            verify.verify_spice(data, "tile", "ff", rev="inset_gds", period_ps=330,
                                pvt="ff330_tail3_w095")
