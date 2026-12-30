"""Check stage budgets, coefficient maps and complete FEC trace reconstruction."""

import json
from random import Random
import re
import unittest

from evidence import MODES, checked_trace, inspect, landmarks
from schedule import Design, HERE, PERIOD_PS, Store, candidate, exercise, partial_root, results, stream, throughput
from gearbox import striped
from reference.rs544 import alpha, mul


class Timing(unittest.TestCase):
    def test_replay(self):
        report = results()
        self.assertEqual(report, json.loads((HERE/"schedule.json").read_text()))
        for name, link, rx in [("rtl_wave", 365, 292), ("rtl_pipe", 368, 295),
                               ("rtl_striped", 196, 123)]:
            item = report[name]
            self.assertEqual(item["edges"]["rx_first"], link)
            self.assertEqual(item["receiver_ticks"], rx)
            self.assertEqual(item["continuous"]["output_gap_ticks"], 0)
            self.assertEqual(item["continuous"]["total_ticks"], link+17*128)
        self.assertEqual(report["rtl_wave"]["accounted_bits"], 1258560)
        self.assertEqual(report["rtl_striped"]["accounted_bits"], 585808)

    def test_rate(self):
        target = throughput(PERIOD_PS)
        self.assertEqual((target["coded_gbps"], target["rs_input_gbps"], target["mac_gbps"]),
                         (850, 803.125, 800))
        self.assertEqual(target["million_codewords_s"], 156.25)
        self.assertEqual(target["first_pass_8_symbol_engines"], 16)
        self.assertEqual(target["whole_link_bus_bits"], 1280)
        self.assertEqual(throughput(2*PERIOD_PS)["whole_link_bus_bits"], 2560)
        self.assertEqual(throughput(2*PERIOD_PS+1)["whole_link_bus_bits"], 3840)
        with self.assertRaises(ValueError):
            throughput(0)

    def test_capacity(self):
        for design in (Design(slots=4), Design(striped=True, slots=8),
                       Design(key_latency=240, key_ii=68, slots=6),
                       Design(key_latency=240, key_ii=68, slots=18, striped=True)):
            with self.assertRaisesRegex(ValueError, "reused"):
                exercise(design, stream(32))
        for design in (Design(key_ii=69), Design(key_banks=3)):
            with self.assertRaisesRegex(ValueError, "key bank"):
                exercise(design, stream(32))

    def test_conventional_projection(self):
        item = candidate()
        corners = item["independent_screens"]
        self.assertEqual([corners[c]["tx_slack_ps"] for c in ("tt", "ff", "ss")],
                         [21.831, 591.414, -4756.022])
        self.assertLess(corners["tt"]["weakest_ps"], PERIOD_PS)
        self.assertGreater(corners["ss"]["weakest_ps"], PERIOD_PS)
        self.assertEqual(item["array_cells_mm2"], 20.526346)
        edges = item["schedule"]["edges"]
        self.assertEqual((edges["rx_first"], edges["slot_release"]-edges["rx_launch"]), (558, 479))
        self.assertEqual(item["schedule"]["continuous"]["output_gap_ticks"], 0)
        with self.assertRaisesRegex(ValueError, "reused"):
            exercise(Design(tx_latency=4, fold_latency=6, eval_latency=20, key_latency=240,
                            key_ii=68, slots=7), stream(32))

    def test_root_scaling(self):
        root = partial_root()
        self.assertEqual(root["billion_per_second"], 21.25)
        gate, wave = root["registered_tt"], root["estimated_wire_training"]
        self.assertEqual([item["independent_copies"] for item in (gate, wave)], [25, 16])
        self.assertGreater(wave["two_per_tick_mm2"], gate["one_per_tick_mm2"])
        self.assertEqual((wave["common_clocks"], wave["occupied_clocks"]), (5, 6))
        self.assertEqual((wave["common_watts"], wave["occupied_watts"]), (0.68086, 0.670886))

    def test_read_write_collision(self):
        rows = Store(1, 1280)
        rows.keep(0, 1, 12)
        with self.assertRaisesRegex(ValueError, "reused"):
            rows.keep(0, 12, 20)
        slots = Store(1, 5440, reuse_on_release=True)
        slots.keep(0, 1, 12)
        slots.keep(0, 12, 20)
        self.assertEqual(slots.totals()["peak_live_bits"], 5440)

    def test_gaps_preserve_order(self):
        rng, t, rows = Random(544), 0, []
        for i in range(17*80):
            if i % 17 == 0:
                rows.append([])
            t += 1 + rng.randrange(4)
            rows[-1].append(t)
        for _, design in MODES.values():
            stats = exercise(design, rows)
            self.assertEqual(stats["output_gap_ticks"], rows[-1][-1]-rows[0][-1]-17*79)
        rows[2][0] = rows[1][-1]
        with self.assertRaisesRegex(ValueError, "advance"):
            exercise(Design(), rows)


class StripeTransforms(unittest.TestCase):
    def test_basis(self):
        # Reconstruct columns of each generated XOR map from its assignments.
        # A single field element shifts independently of all other columns.
        source = striped.maps()
        expected = {"syn_stride": (30, [(32*j) for j in range(30)]),
                    "syn_weight": (120, [j*s for s in (24, 16, 8, 0) for j in range(30)]),
                    "eval_start": (31, [p*j for p in (-543, -535, -527, -519)
                                        for j in [*range(16), *range(15)]]),
                    "eval_stride": (31, [32*j for j in [*range(16), *range(15)]])}
        for name, (width, powers) in expected.items():
            block = source.split("module fec_" + name + "(", 1)[1].split("endmodule")[0]
            rows = re.findall(r"assign result\[(\d+)\] = (.*?);", block)
            self.assertEqual(len(rows), 10*len(powers))
            for k, (index, expression) in enumerate(rows):
                self.assertEqual(k, int(index))
                i, bit = divmod(k, 10)
                support = [int(x) for x in re.findall(r"data\[(\d+)\]", expression)]
                self.assertEqual(support, [10*(i % width)+j for j in range(10)
                                          if mul(1 << j, alpha(powers[i])) & (1 << bit)])


class Traces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.groups = {}
        cls.archive = json.loads((HERE/"landmarks.json").read_text())
        for mode, (_, design) in MODES.items():
            image, trace, entry = checked_trace(mode, None)
            cls.groups[mode], stats = landmarks(image, trace, design)
            entry.update(first=cls.groups[mode][0]["edges"]["rx_first"],
                         last=cls.groups[mode][-1]["edges"]["rx_last"], gaps=stats["output_gap_ticks"])
            if entry != cls.archive[mode]:
                raise ValueError("link evidence has changed")

    def test_decoder(self):
        rows, counts = inspect(self.groups, check_decoder=True)
        self.assertEqual(counts, self.archive["words"])
        self.assertEqual(len(rows), 38)
        self.assertEqual(counts["failed"], 6)
        self.assertTrue(all(w["corrected"] == 15 for g in rows[2:26] for w in g["words"]))
        self.assertEqual(sum(len(w["changes"]) for g in rows for w in g["words"]), 1908)
        for mode in MODES:
            first = rows[0][mode]["rx_first"]
            self.assertEqual([g[mode]["rx_first"] for g in rows[:32]],
                             [first+17*i for i in range(32)])

    def test_bad_result(self):
        row = self.groups["striped"][3]["data"]["R"]
        row[12] ^= 1
        try:
            with self.assertRaisesRegex(ValueError, "disagree"):
                inspect(self.groups)
        finally:
            row[12] ^= 1


if __name__ == "__main__":
    unittest.main()
