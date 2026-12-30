"""Exercise the CAE decision, the SPICE source adapter and saved timing checks."""

from copy import deepcopy
import json
import sys
from pathlib import Path
import unittest

if __package__:
    from . import archive, check, measure, stage, transient
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from autoclock import archive, check, measure, stage, transient

DATA = Path(__file__).resolve().parent / "evidence"


class AutoClockTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = archive.verify(DATA)
        cls.table = cls.data["manifest"]
        cls.ss = cls.data["cases"]["ss"]
        cls.controller = check.routed.events(DATA / "ss.events")

    def test_clock_codes(self):
        for tag, code, period, high, count in (
                ("tt", 2, 1200, 600, 25), ("ff", 1, 800, 400, 37), ("ss", 3, 4800, 2520, 9)):
            case = self.data["cases"][tag]
            for b in case["bursts"]:
                self.assertEqual((code, period, high, count),
                                 (b["clk_code"], b["period_ps"], b["high_ps"], b["launches"]))
            self.assertEqual(case["annotation"]["flops"], 3)
            self.assertEqual([s["level"] for s in case["taps"]], [1,0,1,0])

    def test_malformed_handshake(self):
        for event in ("RAW", "BRIDGE", "LOCK", "DRAIN", "LOW", "UNLOCK"):
            trace = deepcopy(self.controller)
            stamp, *values = trace[event][-1]
            trace[event][-1] = (stamp+1, *values)
            with self.subTest(event=event), self.assertRaises(ValueError):
                check.handshake(trace, self.table)

    def test_wrong_duty_and_lost_launch(self):
        trace = deepcopy(self.controller)
        trace["REQUEST"][1] = (*trace["REQUEST"][1][:3], "2400")
        with self.assertRaisesRegex(ValueError, "duty"):
            check.handshake(trace, self.table)
        trace = deepcopy(self.controller)
        trace["RAW"][10] = (*trace["RAW"][10][:2], "0", "1")
        with self.assertRaisesRegex(ValueError, "enable"):
            check.handshake(trace, self.table)

    def test_wrong_tap(self):
        trace = deepcopy(self.controller)
        at = self.ss["taps"][2]["observation_fs"]
        idx = next(i for i,row in enumerate(trace["R"]) if row[0] == at)
        trace["R"][idx] = (at,"1","01")
        with self.assertRaisesRegex(ValueError, "sample mismatch"):
            check.observation("ss", DATA/"ss.events", trace, self.table,
                              json.loads(stage.SENSOR.read_text()), self.ss["insertions_fs"])

    def test_replay_keeps_launch_order(self):
        d = transient.design("ss", self.ss["bursts"])
        plan, deck = d["source"], d["deck"]
        self.assertEqual((deck.count("Xlaunch"), deck.count("Xcapture")), (64,40))
        self.assertEqual((len(d["tx"]), len(d["active"])), (8,44))
        self.assertNotIn("Vclk ", deck)
        self.assertEqual(deck.count(" dlclkp_4"), 1)
        self.assertEqual(len(plan["launch_ps"]), sum(plan["useful"]) + 6)
        self.assertEqual(len(plan["raw_ps"]), len(plan["launch_ps"]) + 8)
        n = plan["useful"][0]
        self.assertEqual(plan["words"][n:n+3], [plan["words"][n-1]] * 3)
        self.assertEqual(measure.results(plan)[n+3:n+6], [1,1,0])
        self.assertLess(plan["replay_gap_ps"], plan["source_gap_ps"])
        self.assertEqual(plan["replay_gap_ps"], 7*plan["period_ps"])

    def test_ss_replay(self):
        self.assertEqual({p.name for p in DATA.glob("*.json")}, {"cae.json", "ss.json"})
        row = json.loads((DATA / "ss.json").read_text())
        archive.verify_cone("ss", self.ss, row)
        self.assertEqual(row["launches"], [9, 9])
        self.assertEqual(len(row["captured"]), 24)
        self.assertEqual(row["captured"][12:15], [1, 1, 0])
        self.assertGreater(row["measured_ps"]["between_words"][0], 0)

    def test_reject_bad_measurements(self):
        row = json.loads((DATA / "ss.json").read_text())
        for field, index, value in (
                ("captured", 14, 1), ("tail_ps", 1, 14401),
                ("read_ps", 0, 0), ("last_fall_ps", 0, row["first_tx_ps"][1])):
            bad = deepcopy(row)
            bad[field][index] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                archive.verify_cone("ss", self.ss, bad)
        row["measured_ps"]["clock_high"][0] = 1806
        with self.assertRaisesRegex(ValueError, "timing guard"):
            archive.verify_cone("ss", self.ss, row)

    def test_width_guard(self):
        plan = transient.schedule(self.ss["bursts"])
        _, required = measure.budgets("ss", plan)
        self.assertEqual((required["clock_high"], required["clock_low"]), (1807,2062))
        edge = {k:[v,v] for k,v in required.items()}
        edge.update(clock_slew=[10,650], data_slew=[10,250])
        self.assertEqual(set(measure.margins("ss", plan, edge).values()), {0})
        edge["clock_high"][0] -= .001
        edge["clock_slew"][1] += .001
        slack = measure.margins("ss", plan, edge)
        self.assertLess(slack["clock_high"], 0)
        self.assertLess(slack["clock_slew"], 0)
