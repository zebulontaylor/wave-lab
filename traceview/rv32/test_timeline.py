"""Replay real CAE events and check the timeline's stage and tag conventions."""
import io
import unittest

if __package__:
    from . import render as view
else:
    import render as view


class Timeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = view.collect()
        cls.programs = cls.record["programs"]

    def test_archives(self):
        self.assertEqual(len(self.programs), 8)
        for program in self.programs.values():
            self.assertEqual(set(program["runs"]), {0, 1, 2, 3, 5})
            for l, data in program["runs"].items():
                self.assertEqual(data["stats"]["commits"], len(program["rows"]))
                self.assertEqual(data["stats"]["cycles"], data["slots"][-1][0]+l+2)

    def test_youngest_writer(self):
        ops = self.programs["directed"]["runs"][3]["slots"]
        self.assertEqual(ops[2], [8, 8, 8, [3, 3, 3]])
        self.assertEqual(ops[5], [12, 2, 8, [2]])
        for program in self.programs.values():
            rows = program["rows"]
            for latency, run in program["runs"].items():
                if not latency:
                    continue
                for i,(cycle, a, b, _) in enumerate(run["slots"]):
                    for r, mask in zip(rows[i][4:6], (a, b)):
                        candidates = (j for j in range(i-1, max(-1, i-latency-3), -1)
                                      if r and rows[j][2] == r)
                        writer = next(candidates, None)
                        age = cycle-run["slots"][writer][0] if writer is not None else latency+3
                        self.assertEqual(mask, 1 << (age-1) if age <= latency+2 else 0)

    def test_checksum_chain_and_dense_launches(self):
        cases = self.programs
        self.assertEqual(cases["dependency"]["runs"][3]["stats"]["stalls"], 255*3)
        self.assertEqual(cases["independent"]["runs"][3]["stats"]["consecutive_pairs"], 10239)
        self.assertEqual([cases[n]["runs"][3]["stats"]["cycles"] for n in ("sum","sum4")],
                         [1746, 747])

    def test_changed_forwarding_rejected(self):
        with self.assertRaises(ValueError):
            view.model.compare(io.StringIO("program p\n8 E 8 4 8\n"), "p", {(8,"E"):(8,8,8)})

    def test_distinguish_level_overlap(self):
        p = self.record["pulse"]
        self.assertEqual(p["levels"], [0, 8, 15])
        tx = p["launches"][2]["tx_ps"][1]
        self.assertAlmostEqual(tx-p["launches"][0]["rx_ps"][0], 231.17)
        self.assertLess(p["slack"], 0)
        self.assertEqual(self.record["ff"]["touch"]["shared_ps"], 31.256)
        self.assertGreater(self.record["ff"]["hold"], 0)
        corrected = self.record["calibrated"]
        self.assertEqual((corrected["period"], corrected["offset"]), (760, -255))
        self.assertTrue(corrected["passed"])
        self.assertGreater(corrected["slack"], 0)
        self.assertEqual(corrected["ramp"], -77.5)
        self.assertEqual(corrected["route"]["bad"], 11)
        self.assertLess(corrected["route"]["slack"], 0)
        self.assertEqual(corrected["touch"]["prior_gates"], 325)
        self.assertEqual(corrected["touch"]["shared_ps"], 185.03)
        for key in view.TRIALS:
            record = self.record[key]
            rises, falls = zip(*record["highs"])
            self.assertAlmostEqual(min(falls)-max(rises), record["touch"]["shared_ps"])

    def test_retimed_and_matched_controller(self):
        screens = self.record["screens"]
        for original, retimed in ((1, "r1"), (3, "r3")):
            self.assertGreater(screens[original]["setup_ps"], screens[retimed]["setup_ps"])
            self.assertLess(screens[original]["area"], screens[retimed]["area"])
        self.assertLess(screens["r3"]["slack"], 0)
        self.assertGreater(screens["r1"]["slack"], 0)
        self.assertGreater(screens["fixed"]["slack"], screens["r1"]["slack"])
        self.assertAlmostEqual(screens["r1"]["area"], 131222.1024)

    def test_area_boundaries(self):
        blocks = self.record["macros"]
        self.assertEqual(blocks["selected"]["physical_cells"], 1450)
        self.assertEqual(blocks["routed"]["physical_cells"], 1864)
        ratio = blocks["selected"]["cell_area_um2"]/blocks["routed"]["cell_area_um2"]
        self.assertAlmostEqual(1-ratio, .21, places=3)
        self.assertEqual(self.record["masks"]["pin"], "n1040")
        self.assertGreater(self.record["masks"]["magic"], 0)

    def test_dot8_waves_and_writeback(self):
        record = self.record["packed"]
        low, high = record["hands"]
        self.assertEqual([low["level"], high["level"]], [6, 1])
        self.assertEqual([low["gates"], high["gates"]], [14, 64])
        self.assertEqual(high["launch"] - low["launch"], 640)
        self.assertEqual([record["time"], low["capture"], high["capture"]], [2811,4131,4771])
        self.assertEqual([low["partial"], high["partial"], record["value"]], [136,411,547])
        for hand in (low, high):
            left, right = record["windows"][hand["level"]]
            self.assertTrue(left < record["time"] - hand["launch"] < right)

    def test_dot8_comparison(self):
        cases = self.record["packed"]["programs"]
        self.assertEqual({v["dot_product"] for v in cases.values()}, {45805})
        self.assertEqual({v["requests"] for v in cases.values()}, {193})
        self.assertAlmostEqual(cases["dot_scalar_c"]["cycles"]/cases["dot_c"]["cycles"],19.1,1)
        self.assertEqual(cases["dot_kernel"]["cycles"], 514)
        timing = self.record["packed"]["screen"]
        self.assertLess(timing["reduction"], timing["controller"])
        self.assertLess(timing["controller"], timing["cpu"])
