"""Exercise measured edge handling and the two-cycle receiver checker offline."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import check as replay
from . import gds, stage


class TestReplay(unittest.TestCase):
    def test_archived_burst(self):
        self.verify_burst("measured.json", "fixed")

    def test_gds_crossings(self):
        report = gds.report()
        self.assertEqual(report, stage.read(stage.HERE / "gds.json"))
        rows = [report["corners"][tag]["cases"]["adjusted"] for tag in stage.TAGS]
        self.assertEqual([r["pulses"] for r in rows], [74, 74, 73])
        self.assertTrue(all(min(r["nominal"].values()) > 0 for r in rows))
        self.assertEqual(rows[1]["shortest_pair_fs"], 1_889_134 + 1_960_401)
        self.assertEqual([min(r["data_50000ppm_skew_20ps"].values()) for r in rows],
                         [279_444, -71_365, -95_386])

    def test_measured_slew_export(self):
        refreshed = self.verify_burst("slew.json", "slew")
        prior = stage.read(stage.HERE / "measured.json")
        _, fixed = stage.expected("same_inputs")
        _, updated = stage.expected("same_inputs", "slew")
        for file in ("routed.v", "cells.v", "oscillator_tb.sv"):
            self.assertEqual(fixed["sha256"][file], updated["sha256"][file])
        for tag in stage.TAGS:
            old, new = prior["cases"][tag], refreshed["cases"][tag]
            self.assertNotEqual(old["trace_sha256"], new["trace_sha256"])
            for bank in ("launch", "capture"):
                for field in ("d_changes", "q_changes"):
                    self.assertEqual(old[bank][field], new[bank][field])
            self.assertNotEqual(fixed["sha256"][tag + ".sdf"], updated["sha256"][tag + ".sdf"])
            before = fixed["cases"][tag]
            after = updated["cases"][tag]
            self.assertEqual(before["source_sha256"], after["source_sha256"])
            self.assertEqual(before["screen"]["period_fs"], after["screen"]["period_fs"])
        ss = updated["cases"]["ss"]["screen"]
        self.assertEqual(ss["pulse_floor_fs"], 2_658_500)
        self.assertEqual(ss["data_50000ppm_skew_20ps"]["hold"]["slack_fs"], -126_136)
        self.assertEqual(refreshed["cases"]["ss"]["capture"]["rise_shift_vs_100ps_fs"],
                         [119_615, 119_617])

    def verify_burst(self, filename, mode):
        saved = stage.read(stage.HERE / filename)
        _, expected = stage.expected(saved["manifest"]["trial"], mode)
        self.assertEqual(saved["manifest"], expected)
        self.assertEqual(saved["compiler"], replay.vcs.BASELINE)
        self.assertEqual(set(saved["cases"]), set(stage.TAGS))
        for tag, row in saved["cases"].items():
            count = expected["cases"][tag]["launches"]
            self.assertEqual((row["pulses"], row["useful_words"], row["useful_capture_bits"]),
                             (count + 4, count, 40 * count))
            self.assertEqual(row["clock_pins"], 104)
            stream = stage.words(int(expected["seed"], 16), count + 4)
            answers = [replay.reference("tiledcompact_wave", v) for v in stream[:-2]]
            adjacent = sum(a != b for a, b in zip(answers[1:-2], answers[2:-1]))
            self.assertEqual((row["other_index_mismatches"], adjacent), (count - 1, count - 1))
            for bank, values, width in (("launch", stream, 64), ("capture", answers, 40)):
                # Each Q initially changes from unknown to the priming zero.
                transitions = width + sum((a ^ b).bit_count() for a, b in zip(values, values[1:]))
                self.assertEqual(row[bank]["q_changes"], transitions)
                self.assertGreaterEqual(row[bank]["d_changes"], transitions)
            for key in ("trace_sha256", "compile_sha256", "simulation_sha256"):
                self.assertRegex(row[key], r"^[0-9a-f]{64}$")
        return saved

    def test_crossed_source_or_bad_edge(self):
        edges = [[10 + i * 10, 14 + i * 10] for i in range(65)]
        spec = dict(corner="ss", codes=[3], case="nominal", supply_v=1.4, temperature_c=-40, shift_mv=0)
        state = dict(q0=1, q1=1, sel1=0, sel2=0, sel3=1)
        record = dict(corner="ss", code=3, gated_fs=edges, spec=spec, readback=state)
        self.assertEqual(stage.edges(record, "ss", 3), edges)
        for bad in (dict(code=2), dict(corner="tt"), dict(spec={**spec, "supply_v": 1.8}),
                    dict(readback={**state, "sel2": 1}), dict(gated_fs=edges[:-1]),
                    dict(gated_fs=[[10, 20]] + edges[1:]), dict(gated_fs=[[10.1, 14]] + edges[1:])):
            with self.assertRaises(ValueError):
                stage.edges({**record, **bad}, "ss", 3)

    def test_nonuniform_period_and_short_duty(self):
        rows = stage.read(stage.BOUNDS)["corners"]["ss"]["rows"]
        preset = stage.read(stage.TILE / "ocv/table.json")["scenarios"]["ss"]["point"]
        pairs = [[10_000_000, 16_000_000], [22_500_000, 28_500_000], [35_100_000, 35_100_001]]
        result = stage.screen(pairs, rows, preset)
        self.assertEqual(result["preset_comparison"]["periods_outside"], 1)
        self.assertEqual(result["period_fs"], [12_500_000, 12_600_000])
        self.assertEqual(result["two_period_fs"], [25_100_000] * 2)
        self.assertEqual(result["nominal"]["setup"]["slack_fs"], 25_100_000 - 23_088_000)
        self.assertTrue(result["nominal"]["hold"]["passed"])
        self.assertFalse(result["data_50000ppm_skew_20ps"]["hold"]["passed"])
        self.assertEqual(result["high_slack_fs"], 1 - 2_605_500)
        self.assertGreater(result["low_slack_fs"], 0)

    def test_root_must_match_both_polarities(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace"
            path.write_text("K 10 104 1\nK 15 104 0\nE 100000016\n")
            with self.assertRaisesRegex(ValueError, "root clock"):
                replay.events(path, [[10, 16]])

    def test_aperture_and_q(self):
        d = [(2, "0"), (14, "1"), (27, "0")]
        q = [(12, "0"), (24, "1"), (35, "0")]

        def pin(events, changes):
            return replay.pin_trace([10, 21, 33], events, changes, ["0", "1", "0"],
                                    {"0": [3, 3], "1": [3, 3]}, {"0": 2, "1": 3}, 45)

        self.assertEqual(pin(d, q), 3)
        with self.assertRaisesRegex(ValueError, "D changed"):
            pin(d[:1] + [(12, "1")] + d[2:], q)
        with self.assertRaisesRegex(ValueError, "expected bit"):
            pin(d[:1] + d[2:], q)
        with self.assertRaisesRegex(ValueError, "Q change"):
            pin(d, q[:1] + [(23, "1")] + q[2:])
        with self.assertRaisesRegex(ValueError, "Q changes"):
            pin(d, q[:-1])
