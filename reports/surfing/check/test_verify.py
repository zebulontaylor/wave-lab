"""Exercise failures which a final-value or selected-sample comparison can miss."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check import verify
from check.boundary import stable
from check.decode import check, result
from check.spice import check_chain


def pulses(words, bits, launch):
    bus = [[[], []] for _ in range(bits)]
    for i, word in enumerate(words):
        for bit, rails in enumerate(bus):
            start = launch + 100*i + bit
            rails[word >> bit & 1].append([start, start + 40])
    return bus


class Decoder(unittest.TestCase):
    def setUp(self):
        self.args = dict(name="add2", kind="fixture", corner="tt", period=100, stop=700,
                         words=[0, 15, 1, 9], inputs=pulses([0, 15, 1, 9], 4, 50),
                         outputs=pulses([0, 6, 1, 3], 3, 180),
                         taps=[[[t + i*100, t + i*100 + 20] for i in range(4)]
                               for t in (50, 90, 130, 170)])

    def test_measured_overlap(self):
        report = check(**self.args)
        self.assertEqual((report["launches"], report["peak_inflight"]), (4, 2))
        self.assertEqual(report["min_aperture_ps"], 38)
        self.assertEqual(report["min_spacer_ps"], 58)

    def test_wrong_launch(self):
        self.args["words"][1] = 0
        with self.assertRaisesRegex(ValueError, "launch 1 drove"):
            check(**self.args)

    def test_all_tx_copies_count_toward_launch(self):
        bits = [i//4 for i in range(16)]
        expanded = [sum((w >> b & 1) << j for j, b in enumerate(bits)) for w in self.args["words"]]
        self.args.update(input_bits=bits, inputs=pulses(expanded, 16, 50))
        self.assertEqual(check(**self.args)["peak_inflight"], 2)
        # Delay the fourth copy past the preceding result. Looking only at
        # the first copy of each bit would still count two words in flight.
        for rail in self.args["inputs"][15]:
            for pulse in rail:
                pulse[0] += 16
        self.assertEqual(check(**self.args)["peak_inflight"], 1)
        self.args["inputs"][7].reverse()
        with self.assertRaisesRegex(ValueError, "launch 0 drove"):
            check(**self.args)

    def test_each_transmitter_uses_its_own_leaf(self):
        self.args["input_anchors"] = [[50+100*i for i in range(4)] for _ in range(4)]
        self.assertEqual(check(**self.args)["peak_inflight"], 2)
        self.args["input_anchors"][3][1] += 100
        with self.assertRaisesRegex(ValueError, "input bit 3 launch 1"):
            check(**self.args)

    def test_alternating_only(self):
        self.args["words"] = [0, 15, 0, 15]
        with self.assertRaisesRegex(ValueError, "periodic"):
            check(**self.args)

    def test_both_rails(self):
        self.args["outputs"][1][1].insert(0, [181, 221])
        with self.assertRaisesRegex(ValueError, "output bit 1 has 5 pulses"):
            check(**self.args)

    def test_missing_first_pulse_and_extra_last(self):
        rail = self.args["outputs"][0][0]
        rail.pop(0)
        rail.append([580, 620])
        with self.assertRaisesRegex(ValueError, "launch 0 rose"):
            check(**self.args)

    def test_missing_last_bit(self):
        self.args["outputs"].pop()
        with self.assertRaisesRegex(ValueError, "expected 3"):
            check(**self.args)

    def test_wrong_rail(self):
        self.args["outputs"][2].reverse()
        with self.assertRaisesRegex(ValueError, "launch 0 .* returned"):
            check(**self.args)

    def test_no_spacer(self):
        self.args["outputs"][1][0][0][1] = 281
        with self.assertRaisesRegex(ValueError, "no spacer"):
            check(**self.args)

    def test_no_common_high(self):
        self.args["outputs"][0][0][0][1] = 181
        with self.assertRaisesRegex(ValueError, "no common valid"):
            check(**self.args)

    def test_out_of_order_or_invalid_timing(self):
        for bad in (float("nan"), float("inf"), 180, 190):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "invalid edges"):
                self.args["taps"][1][1][1] = bad
                check(**self.args)

    def test_correct_data_wrong_time(self):
        for rails in self.args["outputs"]:
            for rail in rails:
                for pulse in rail:
                    pulse[0] += 100
                    pulse[1] += 100
        with self.assertRaisesRegex(ValueError, "outside its timing slot"):
            check(**self.args)

    def test_single_wave(self):
        self.args.update(links=1, outputs=pulses([0, 6, 1, 3], 3, 130))
        with self.assertRaisesRegex(ValueError, "never had two waves"):
            check(**self.args)

    def test_tile_bit_order_and_full_scale(self):
        self.assertEqual(result("tile", 0x0004000300020001), 3 | 4 << 10 | 6 << 20 | 8 << 30)
        self.assertEqual(result("tile", (1 << 64)-1), sum(900 << k for k in (0, 10, 20, 30)))

    def test_preclock_register_change(self):
        trace = dict(rise_ps=[16], fall_ps=[], start_v=0, end_v=1.8)
        reads = [(9, 10, 0), (19, 20, 1)]
        stable(trace, "out1", .9, 25, reads, [5, 15])
        trace["rise_ps"] = [14]
        with self.assertRaisesRegex(ValueError, "before its clock"):
            stable(trace, "out1", .9, 25, reads, [5, 15])


class Archives(unittest.TestCase):
    def test_pulse_matrix(self):
        data = verify.verify()
        self.assertEqual(len(data), 24 + len(verify.PHYSICAL_CASES))
        self.assertEqual([x["corner"] for x in data if x.get("ports") and x["kind"] == "spice"],
                         list(verify.CORNERS))
        self.assertTrue(all(x["min_stage_overlap_ps"] > 0 for x in data if x["links"]))
        self.assertTrue(all(row["peak_inflight"] >= 2 for row in data
                            if row["operation"] == "tile" and row["kind"] != "sync"
                            and "launches_before_final_output" not in row))
        partial, = (r for r in data if r["trace_path"].endswith("/lean_pvt/traces/ss_w095.json"))
        self.assertEqual((partial["peak_inflight"], partial["launches_before_final_output"]), (1, 5))
        registered, = (row for row in data if row["trace_path"].endswith("/sync/tile_tt.json"))
        self.assertEqual((registered["peak_inflight"], registered["drain_clocks"]), (1, 2))

    def test_preview_rejects_unrecognized_archives(self):
        with self.assertRaisesRegex(ValueError, "unknown physical case"):
            verify.physical_case("tile/dot4_unverified.json")
        with self.assertRaisesRegex(ValueError, "failed transistor run"):
            verify.physical_case("tile/dot4_ff.json")

    def test_split_case_uses_the_modified_clock_tree(self):
        path = "sync/split/tile_tt.json"
        with patch.object(verify, "archive") as check:
            verify.physical_case(path)
            check.assert_called_once_with(verify.PHYSICAL / path, verify.verify_sync, "tile", "tt", split=True)

    def test_tile_case_selects_the_named_experiment(self):
        with patch.object(verify, "archive") as check:
            verify.physical_case("tile/grouped/tile_ff.json")
            check.assert_called_once_with(verify.PHYSICAL / "tile/grouped/tile_ff.json",
                                          verify.verify_spice, "tile", "ff",
                                          rev="grouped", period_ps=None)

    def test_shared_transmitter_wiring(self):
        from check.spice import fanout_model
        model = fanout_model("tt", 800)
        check_chain(model["deck"], model["pins"], groups=model["groups"])
        altered = model["deck"].replace("t2 n2 t3 n3 vdd surf_tx4", "t2 n2 t4 n4 vdd surf_tx4")
        with self.assertRaisesRegex(ValueError, "wrong transmitter hookup"):
            check_chain(altered, model["pins"], groups=model["groups"])

    def test_grouped_threshold_split_is_distinct_from_nominal(self):
        path = "tile/grouped/tile_data25_timing0_split_arith.json"
        row = verify.physical_case(path)
        self.assertEqual((row["period_ps"], row["peak_inflight"]), (900, 2))
        shifted = json.loads((verify.PHYSICAL / path).read_bytes())
        with self.assertRaisesRegex(ValueError, "wrong threshold shifts"):
            verify.verify_spice(shifted, "tile", "tt", rev="grouped")
        nominal = json.loads((verify.PHYSICAL / "tile/grouped/tile.json").read_bytes())
        shifted["deck_sha256"] = nominal["deck_sha256"]
        with self.assertRaisesRegex(ValueError, "stale deck"):
            verify.verify_spice(shifted, "tile", "tt", rev="grouped_split")

    def test_shared_transmitter_case_rejects_wrong_size(self):
        with self.assertRaisesRegex(ValueError, "wrong spine width"):
            verify.physical_case("optimized/traces/fanout_ff_tile_taper_550ps.json")
        with patch.object(verify, "archive") as check:
            path = "optimized/traces/fanout_ff_tile_taper_wn1.15_550ps.json"
            verify.physical_case(path)
            check.assert_called_once_with(verify.PHYSICAL / path, verify.verify_spice,
                                          "tile", "ff", rev="fanout", period_ps=550)

    def test_shared_transmitter_corners(self):
        for corner, period, lead in (("tt", 800, 140.908), ("ff", 550, 36.165), ("ss", 2450, 524.615)):
            with self.subTest(corner=corner):
                path = f"optimized/traces/fanout_{corner}_tile_taper_wn1.15_{period}ps.json"
                row = verify.physical_case(path)
                self.assertEqual((row["launches"], row["width"], row["peak_inflight"]), (6, 40, 2))
                self.assertEqual((row["tx_pairs"], row["launch_bits"]), (256, 64))
                self.assertEqual(row["min_lead_ps"], lead)

    def test_shared_transmitter_cannot_relabel_a_read(self):
        path = verify.PHYSICAL / "optimized/traces/fanout_tt_tile_taper_wn1.15_800ps.json"
        data = json.loads(path.read_bytes())
        data.update(capture_cycles=3, capture_shift_ps=0)
        with self.assertRaisesRegex(ValueError, "wrong fanout read schedule"):
            verify.verify_spice(data, "tile", "tt", rev="fanout", period_ps=800)

    def test_shared_transmitter_missing_last_copy(self):
        path = verify.PHYSICAL / "optimized/traces/fanout_tt_tile_taper_wn1.15_800ps.json"
        data = json.loads(path.read_bytes())
        for crossings in data["edges"]["n255"].values():
            crossings.pop(0)
        with self.assertRaisesRegex(ValueError, "input bit 255 has 5 pulses"):
            verify.verify_spice(data, "tile", "tt", rev="fanout", period_ps=800)

    def test_fast_tile_capture_and_controls(self):
        for period, shift, errors in ((520, 0, [(118, 0), None]),
                                      (480, 120, [(77, 85), (4, 85), None, None])):
            with self.subTest(period=period):
                path = f"optimized/traces/fanout_tt_tile_taper_wn1.15_{period}ps.json"
                row = verify.physical_case(path)
                self.assertEqual((row["capture_cycles"], row["capture_shift_ps"]), (3, shift))
                self.assertEqual(row["peak_inflight"], 2)
                trials = row["read_trials"]
                self.assertEqual([None if t["passed"] else (t["wrong_bits"], t["unsettled_bits"])
                                  for t in trials], errors)

    def test_fast_tile_rejects_altered_controls(self):
        path = verify.PHYSICAL / "optimized/traces/fanout_tt_tile_taper_wn1.15_480ps.json"
        data = json.loads(path.read_bytes())
        trials = data["read_trials"]

        def check():
            verify.verify_spice(data, "tile", "tt", rev="fanout", period_ps=480)

        # Both 3.25T and 3.5T work. Substituting one for the other changes the experiment.
        data["capture_shift_ps"] = 240
        with self.assertRaisesRegex(ValueError, "wrong fanout read schedule"):
            check()
        data["capture_shift_ps"] = 120
        trials[1]["samples"][3]["wrong_mask"] ^= 1
        with self.assertRaisesRegex(ValueError, "wrong control masks"):
            check()
        trials[1]["samples"][3]["wrong_mask"] ^= 1
        trials.pop(0)
        with self.assertRaisesRegex(ValueError, "missing or changed read schedule"):
            check()

    def test_ideal_tap(self):
        from surfing.tile.run import design
        model = design("dot4")
        altered = model["deck"].replace("Vdd ", "Videal b0_2 0 PULSE(0 1.8)\nVdd ")
        with self.assertRaisesRegex(ValueError, "voltage source"):
            check_chain(altered, model["pins"])

    def test_broken_handshake(self):
        from surfing.gasp.dot import design
        model = design("dot4")
        altered = model["deck"].replace("b0_p2 b0_p3", "b0_p1 b0_p3")
        with self.assertRaisesRegex(ValueError, "broken GasP spine"):
            check_chain(altered, model["pins"], gasp=True)

    def test_false_one_cycle_control(self):
        bursts = json.loads((verify.NATIVE / "bursts.json").read_bytes())
        row = bursts["early_captures"][0]
        row["observed_sha256"] = row["expected_sha256"]
        with self.assertRaisesRegex(ValueError, "one-cycle shift"):
            verify.early_controls(bursts)

    def test_wrong_tap(self):
        from surfing.tile.run import design
        model = design("dot4")
        altered = model["deck"].replace("b0_clk1 b0_neg", "clk b0_neg")
        with self.assertRaisesRegex(ValueError, "skips an inverter"):
            check_chain(altered, model["pins"])

    def test_ignored_falling_edge(self):
        data = json.loads((verify.PHYSICAL / "arithmetic/traces/tt_add2.json").read_bytes())
        data["edges"]["s2t"]["fall_ps"].pop()
        with self.assertRaisesRegex(ValueError, "unmatched crossing"):
            verify.verify_spice(data, "add2", "tt")

    def test_swapped_transmitters(self):
        from surfing.arithmetic import add2
        data = json.loads((verify.PHYSICAL / "arithmetic/traces/tt_ports.json").read_bytes())
        deck, _ = add2.deck(**data["deck_args"])
        with self.assertRaisesRegex(ValueError, "wrong transmitter"):
            check_chain(deck.replace("Xtx0 d0", "Xtx0 d1"), data["pins"])

    def test_ports_receiver_guard(self):
        data = json.loads((verify.PHYSICAL / "arithmetic/traces/tt_ports.json").read_bytes())
        source = data["source"]
        data["edges"]["q2"]["rise_ps"][0] = source["rise_ps"] + 3*source["period_ps"] - 10
        with self.assertRaisesRegex(ValueError, "Q bit 2 launch 1"):
            verify.verify_spice(data, "add2", "tt", ports=True)

    def test_extra_receiver_edge_during_drain(self):
        data = json.loads((verify.PHYSICAL / "arithmetic/traces/tt_ports.json").read_bytes())
        data["edges"]["q2"]["rise_ps"].append(data["source"]["stop_ps"]-1)
        with self.assertRaisesRegex(ValueError, "Q bit 2 extra"):
            verify.verify_spice(data, "add2", "tt", ports=True)

    def test_q_changed_after_read(self):
        data = json.loads((verify.PHYSICAL / "tile/dot4.json").read_bytes())
        # The all-ones input produces 900. Its high bit must be stored by read 1.
        data["edges"]["q9"]["rise_ps"][0] = data["q"][1]["time_ps"] + 1
        with self.assertRaisesRegex(ValueError, "Q bit 9 launch 1"):
            verify.verify_spice(data, "dot4", "tt")

    def test_register_capture_early(self):
        data = json.loads((verify.PHYSICAL / "sync/add2_tt.json").read_bytes())
        data["edges"]["out1"]["rise_ps"][0] = data["capture"][1]["capture_root_ps"] - 1
        with self.assertRaisesRegex(ValueError, "before its clock"):
            verify.verify_sync(data, "add2", "tt")

    def test_registered_adder_corners(self):
        for corner, period in (("tt", 700), ("ff", 490), ("ss", 2600)):
            path = verify.PHYSICAL / f"sync/add2_{corner}.json"
            with self.subTest(corner=corner):
                row = verify.archive(path, verify.verify_sync, "add2", corner)
                self.assertEqual((row["launches"], row["drain_clocks"], row["period_ps"]),
                                 (18, 2, period))

    def test_sync_drains(self):
        data = json.loads((verify.PHYSICAL / "sync/add2_tt.json").read_bytes())
        data["edges"]["b0_src"]["rise_ps"].pop()
        with self.assertRaisesRegex(ValueError, "unmatched crossing"):
            verify.verify_sync(data, "add2", "tt")

    def test_physical_launch_changed(self):
        data = json.loads((verify.PHYSICAL / "sync/add2_tt.json").read_bytes())
        data["edges"]["ext1"]["rise_ps"][0] += 10
        with self.assertRaisesRegex(ValueError, "wrong input schedule"):
            verify.verify_sync(data, "add2", "tt")

    def test_stale_timing_subcircuit(self):
        data = json.loads((verify.PHYSICAL / "tile/dot4.json").read_bytes())
        data["includes_sha256"]["chain.spice"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "stale pulses/chain.spice"):
            verify.verify_spice(data, "dot4", "tt")

    def test_valid_output_cannot_clear_a_failure(self):
        data = json.loads((verify.PHYSICAL / "tile/dot4.json").read_bytes())
        data["failure"] = {"kind": "pulse", "nodes": ["f474"]}
        with self.assertRaisesRegex(ValueError, "failed transistor run"):
            verify.verify_spice(data, "dot4", "tt")

    def test_ff_dot_loses_two_bit_eight_pulses(self):
        data = json.loads((verify.PHYSICAL / "tile/dot4_ff.json").read_bytes())
        with self.assertRaisesRegex(ValueError, "failed transistor run"):
            verify.verify_spice(data, "dot4", "ff")
        # Even without a failure flag, decode the rails before consulting Q.
        data.pop("failure")
        with self.assertRaisesRegex(ValueError, "output bit 8 has 2 pulses for 4 launches"):
            verify.verify_spice(data, "dot4", "ff")

    def test_ff_same_launch_repair(self):
        data = json.loads((verify.PHYSICAL / "tile/repair/dot4_ff.json").read_bytes())
        report = verify.verify_spice(data, "dot4", "ff", rev="repair")
        self.assertEqual(report["peak_inflight"], 1)
        self.assertEqual(report["repair"]["q_words"], [0, 900, 333, 155])
        self.assertEqual(report["repair"]["input_overlap_ps"], [88.388, 73.516, 76.934, 62.671])
        old = json.loads((verify.PHYSICAL / "tile/dot4_ff.json").read_bytes())
        data["samples_sha256"] = old["samples_sha256"]
        with self.assertRaisesRegex(ValueError, "unmatched FF repair"):
            verify.verify_spice(data, "dot4", "ff", rev="repair")

    def test_ff_tapered_partial_results(self):
        path = verify.PHYSICAL / "tile/tapered/dot4_ff.json"
        report = verify.archive(path, verify.verify_spice, "dot4", "ff", rev="tapered")
        self.assertEqual(report["peak_inflight"], 1)
        self.assertEqual(report["launches_before_final_output"], 4)
        self.assertEqual(report["launches"], 6)
        data = json.loads(path.read_bytes())
        data["overlap"][1]["before_first_old_output_ps"] = 1
        with self.assertRaisesRegex(ValueError, "missing overlap"):
            verify.verify_spice(data, "dot4", "ff", rev="tapered")

    def test_tt_witness_uses_real_replay_history(self):
        data = json.loads((verify.PHYSICAL / "tile/witness/dot4_tt.json").read_bytes())
        info = verify.verify_witness(data)
        self.assertEqual(info["replay_launches"], [104, 3552])
        self.assertEqual(info["input_overlap_ps"], [44.886, 39.93])
        data["witnesses"][0]["replay_launch"] += 1
        with self.assertRaisesRegex(ValueError, "wrong witness"):
            verify.verify_witness(data)

    def test_tt_witness_does_not_ignore_other_bits(self):
        data = json.loads((verify.PHYSICAL / "tile/witness/dot4_tt.json").read_bytes())
        pin = data["pins"]["outputs"][1][0]
        data["edges"][pin]["rise_ps"].pop()
        with self.assertRaisesRegex(ValueError, "unmatched crossing"):
            verify.verify_witness(data)

    def test_tt_witness_repair_uses_same_launch_ids(self):
        path = verify.PHYSICAL / "tile/witness/dot4_tt_repair.json"
        data = json.loads(path.read_bytes())
        row = verify.verify_witness_repair(data)
        self.assertEqual((row["peak_inflight"], row["launches"]), (2, 8))
        self.assertEqual(row["input_overlap_ps"], [96.193, 97.133])
        self.assertEqual(row["output_width_ps"], [149.083, 149.115])
        data["witnesses"][0]["gate_delay_ps"] += 1
        with self.assertRaisesRegex(ValueError, "wrong repaired XOR measurement"):
            verify.verify_witness_repair(data)

    def test_extracted_control_phase(self):
        report = json.loads((verify.PHYSICAL / "macro/results.json").read_bytes())
        phase = verify.verify_controls(report)
        self.assertLess(phase["on"][-1], phase["on"][0])
        self.assertGreater(phase["off"][-1], phase["off"][0])
        report["stage_relative_spread_ps"]["on"] = report["stage_spread_ps"]["on"]
        with self.assertRaisesRegex(ValueError, "incorrect on stage_relative"):
            verify.verify_controls(report)

    def test_extracted_bad_inverter(self):
        data = json.loads((verify.PHYSICAL / "macro/traces/tt.json").read_bytes())
        data["edges"]["fneg0"]["fall_ps"][0] = data["source"]["rise_ps"]-1
        with self.assertRaisesRegex(ValueError, "bad inverter delay"):
            verify.verify_macro(data, "tt")

    def test_extracted_wrong_static_input(self):
        data = json.loads((verify.PHYSICAL / "macro/traces/ff.json").read_bytes())
        data["edges"]["d0"]["rise_ps"][0] += 1
        with self.assertRaisesRegex(ValueError, "wrong static input"):
            verify.verify_macro(data, "ff")

    def test_extracted_slow_corner(self):
        path = verify.PHYSICAL / "macro/traces/ss.json"
        report = verify.archive(path, verify.verify_macro, "ss")
        self.assertEqual((report["period_ps"], report["launches"], report["peak_inflight"]), (2040, 16, 1))
        self.assertAlmostEqual(report["min_stage_overlap_ps"], 118.9183)

    def test_eight_stage_extracted_adder(self):
        path = verify.PHYSICAL / "macro/traces/eight_tt.json"
        row = verify.archive(path, verify.verify_macro, "tt", eight=True)
        self.assertEqual((row["period_ps"], row["launches"], row["peak_inflight"]), (915, 16, 2))
        self.assertEqual(row["min_old_arithmetic_high"], 2)
        self.assertEqual(row["min_lead_ps"], 23.9594)
        self.assertAlmostEqual(row["min_stage_overlap_ps"], 162.9849)
        data = json.loads(path.read_bytes())
        with self.assertRaisesRegex(ValueError, "wrong adder experiment"):
            verify.verify_macro(data, "tt")

    def test_retimed_experiment_rejects_original_schedule(self):
        data = json.loads((verify.PHYSICAL / "tile/repair/dot4_ff.json").read_bytes())
        with self.assertRaisesRegex(ValueError, "different circuit"):
            verify.verify_spice(data, "dot4", "ff", rev="repair", period_ps=600)

    def test_retimed_ff_has_two_complete_input_words(self):
        path = verify.PHYSICAL / "tile/repair/dot4_ff_period600.json"
        row = verify.archive(path, verify.verify_spice, "dot4", "ff", rev="repair", period_ps=600)
        self.assertEqual((row["peak_inflight"], row["launches"]), (2, 4))
        self.assertEqual(row["retimed"]["q_words"], [0, 900, 333, 155])
        self.assertEqual(row["retimed"]["before_first_output_ps"], [57.974, 50.93, 59.108])
        self.assertEqual(row["retimed"]["before_last_output_ps"], [76.204, 89.889, 83.399])
        data = json.loads(path.read_bytes())
        data["overlap"][0]["before_last_old_output_ps"] = 0
        with self.assertRaisesRegex(ValueError, "wrong final output lead"):
            verify.verify_spice(data, "dot4", "ff", rev="repair", period_ps=600)

    def test_missing_repair_probe(self):
        data = json.loads((verify.PHYSICAL / "tile/repair/dot4_ff.json").read_bytes())
        del data["edges"]["t464"]
        with self.assertRaisesRegex(ValueError, "wrong connected trace signals"):
            verify.verify_spice(data, "dot4", "ff", rev="repair")

    def test_wrong_xor_inputs_with_same_parity(self):
        data = json.loads((verify.PHYSICAL / "tile/repair/dot4_ff.json").read_bytes())
        for bit in (464, 466):
            one, zero = f"t{bit}", f"n{bit}"
            data["edges"][one], data["edges"][zero] = data["edges"][zero], data["edges"][one]
        with self.assertRaisesRegex(ValueError, "invalid overlap witness|wrong XOR 474 inputs"):
            verify.verify_spice(data, "dot4", "ff", rev="repair")

    def test_false_overlap_witness(self):
        data = json.loads((verify.PHYSICAL / "tile/dot4.json").read_bytes())
        first = data["overlap"][0]
        first["witness"]["fall_ps"] = first["input_span_ps"][1]
        with self.assertRaisesRegex(ValueError, "invalid overlap"):
            verify.verify_spice(data, "dot4", "tt")

    def test_wrong_receiver_index(self):
        data = json.loads((verify.NATIVE / "tile_tt_trace.json").read_bytes())
        data["sampled_ids"][5][17] = 4
        with self.assertRaisesRegex(ValueError, "inconsistent receiver samples"):
            verify.verify_native(data, "tile", "tt")

    def test_replay_uses_physical_pulses(self):
        data = json.loads((verify.NATIVE / "tile_tt_trace.json").read_bytes())
        data["timing"]["pulses"][0]["rise_ps"] = list(range(100, 1700, 100))
        data["timing_sha256"] = verify.digest(data["timing"])
        with self.assertRaisesRegex(ValueError, "measured taps"):
            verify.verify_native(data, "tile", "tt")

    def test_replay_pin_id(self):
        data = json.loads((verify.NATIVE / "tile_tt_trace.json").read_bytes())
        data["outputs"][39]["id"] = data["outputs"][0]["id"]
        with self.assertRaisesRegex(ValueError, "wrong endpoint"):
            verify.verify_native(data, "tile", "tt")

    def test_graph_missing_stage(self):
        net = verify.graph.build("tile")
        net["nodes"][-1]["args"][0] = 0
        with (patch.object(verify.graph, "build", return_value=net),
              self.assertRaisesRegex(ValueError, "bad edge")):
            verify.verify_native({}, "tile", "tt")
