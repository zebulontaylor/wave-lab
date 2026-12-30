import json
from pathlib import Path
import tempfile
import unittest

from render import load_run, read_pin, read_q, render


class RenderTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.events = self.root / "tt_1_events.log"
        self.events.write_text("D 4294967200 0\nC 4294967300 0 0\nD 4294967400 1\n"
                               "D 4294967401 0\nD 4294967600 1\nC 4294968300 1 1\nE 4294968400\n")
        self.info = dict(captures=2, changes=4, first_capture_fs=4294967300,
                         last_capture_fs=4294968300, expected_latency=2,
                         margins_fs={"0": [20, 5], "1": [15, 8]})
        self.log = self.root / "tt_1.log"
        self.log.write_text("PASS parity_gate_tb period_ps=1 expect_cycles=2 checked=2 other_epoch_mismatches=1")
        self.checks = self.root / "pin_checks.json"
        self.checks.write_text(json.dumps({"tt_1": self.info}))

    def test_preserves_absolute_times_and_one_fs_pulse(self):
        page = self.root / "viewer.html"
        render([self.root], page)
        payload = page.read_text().split('type="application/json">')[1].split("</script>")[0]
        pin = json.loads(payload)[0]["pins"][0]
        self.assertEqual(pin["times"], [4294967200, 4294967400, 4294967401, 4294967600])
        self.assertEqual((pin["values"], pin["expected"], pin["end"]), ("0101", "01", 4294968400))

    def test_stale_report_or_wrong_launch(self):
        with self.assertRaisesRegex(ValueError, "differs"):
            read_pin(self.events, dict(self.info, changes=5), 1)
        self.events.write_text(self.events.read_text().replace("1 1\nE", "1 0\nE"))
        with self.assertRaisesRegex(ValueError, "launch 1"):
            list(load_run(self.root))

    def test_latency_must_match_simulator(self):
        self.checks.write_text(json.dumps({"tt_1": dict(self.info, expected_latency=1)}))
        with self.assertRaisesRegex(ValueError, "latency"):
            list(load_run(self.root))

    def test_numbered_pin_and_word_alignment(self):
        self.events.rename(self.root / "tt_1_bit0_events.log")
        self.log.write_text(self.log.read_text().replace("parity_gate_tb", "gate_tb"))
        case = dict(top="dot4_wave", expected_latency=2, words=2, passed=True,
                    pins={"_7_/D": dict(self.info, bit=0)})
        self.checks.write_text(json.dumps({"tt_1": case}))
        path = self.root / "tt_1_stimulus.log"
        path.write_text("W 1 0 00000000 000\nW 1001 1 00010001 001\n")
        run, = load_run(self.root)
        self.assertEqual(run["pins"][0]["name"], "_7_/D")
        self.assertEqual(run["words"][1], ["00010001", "001"])
        path.write_text(path.read_text().replace(" 001", " 000"))
        with self.assertRaisesRegex(ValueError, "disagree"):
            list(load_run(self.root))

    def test_q_uses_local_post_capture_sample_and_stops_at_e(self):
        path = self.root / "tt_q.log"
        pin = dict(first=4294967300, end=4294969200, expected="01")
        path.write_text("Q 4294967400 0 0\nQ 4294968400 0 1\nQ 4294969300 0 0\n")
        read_q(path, [pin], 1)
        self.assertEqual(pin["q"], dict(times=[4294967400, 4294968400], values="01"))
        for t in (4294968200, 4294969500):
            path.write_text(f"Q 4294967400 0 0\nQ {t} 0 1\n")
            with self.assertRaisesRegex(ValueError, "Q mismatch or race"):
                read_q(path, [pin], 1)

    def test_invalid_q_index(self):
        path = self.root / "ff_q.log"
        path.write_text("Q 1 -1 0\n")
        with self.assertRaisesRegex(ValueError, "invalid Q event"):
            read_q(path, [dict(end=9)], 1)

    def test_rejects_partial_calibration(self):
        self.checks.write_text(json.dumps({"tt": self.info, "ff": self.info}))
        with self.assertRaisesRegex(ValueError, "incomplete calibrated run"):
            list(load_run(self.root))
