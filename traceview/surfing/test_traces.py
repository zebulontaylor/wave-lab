import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from render import LAB, counterexample, load, phase_trials, render, tile_comparison, validate_voltages

PHYSICAL = LAB.parent / "wave-physical/surfing"
ADDER = PHYSICAL / "arithmetic/traces"
DOT = PHYSICAL / "tile/dot4.json"
FAILED = DOT.with_name("dot4_ff.json")
REPAIR = DOT.parent / "repair/dot4_ff.json"
WITNESS = DOT.parent / "witness/dot4_tt.json"
LAYOUT = PHYSICAL / "macro/traces/tt.json"


class SurfingViewer(unittest.TestCase):
    def test_measured_integer_results_and_overlap(self):
        for variant, peak in [("add2", 1), ("links", 2)]:
            trace = load(ADDER / f"tt_{variant}.json")
            self.assertEqual(len(trace["words"]), 16)
            self.assertTrue(trace["analog"])
            words = trace["words"]
            self.assertEqual(max(sum(w["ready"] <= a["ready"] < w["first"] for w in words)
                                 for a in words), peak)
            for w in words:
                value, = w["operands"]
                self.assertEqual(w["results"], [(value >> 2) + (value & 3)])
                self.assertLess(w["valid"], w["end"])
                self.assertIsNone(w["read"])

    def test_hold_after_pulse(self):
        for path in (DOT, DOT.with_name("dot4_ss.json")):
            trace = load(path)
            self.assertTrue(trace["analog"])
            for i, w in enumerate(trace["words"]):
                a = w["operands"]
                self.assertEqual(w["results"], [sum(a[j] * a[j+4] for j in range(4))])
                self.assertEqual(w["end"], min(bit[i][1] for bit in trace["outputs"]))
                self.assertEqual(w["valid"], max(bit[i][0] for bit in trace["outputs"]))
                self.assertGreater(w["read"], w["end"])
                self.assertEqual(w["read"], trace["root"][i][0]+2*trace["summary"]["period_ps"])

    def test_tx4_bursts(self):
        centered = load(PHYSICAL / "optimized/traces/fanout_tt_tile_taper_wn1.15_460ps_d41.json")
        self.assertEqual(centered["summary"]["tx_10pct_ps"], 106.621)
        gap, *parts = centered["summary"]["recovery"]
        self.assertAlmostEqual(gap, sum(parts), places=3)
        choice = centered["words"][2]
        self.assertAlmostEqual(choice["until"] - choice["ready"], 35.113)
        tx = load(PHYSICAL / "optimized/traces/fanout_tt_tile_taper_wn1.15_460ps.json")
        small = load(PHYSICAL / "lean/traces/cut2_strong_gds_tt_480_d70_s20.json")
        for trace, peak, read in ((tx, 3, 1610), (small, 2, 1460)):
            words = trace["words"]
            self.assertEqual(len(trace["inputs"]), 64)
            self.assertEqual(trace["summary"]["launch_guard_passed"], peak == 2)
            for i, w in enumerate(words):
                self.assertEqual(w["read"], trace["root"][i][0]+read)
                for j, pin in enumerate(trace["outputs"]):
                    self.assertEqual(pin[i][2], (w["results"][j//10] >> (j%10)) & 1)
                if i < 2:
                    continue
                mid = (w["ready"] + w["until"])/2
                self.assertEqual(sum(other["ready"] <= mid < other["first"] for other in words), peak)
                self.assertTrue(w["ready"] < mid < w["tx_end"])
                for g in w["probes"]:
                    self.assertTrue(g["rise_ps"] < mid < g["fall_ps"])
        self.assertEqual([g["gate"] for g in tx["words"][2]["probes"]], [1649, 1123])
        self.assertAlmostEqual(tx["words"][2]["until"]-tx["words"][2]["ready"], 35.395)
        self.assertEqual([i for i,w in enumerate(small["words"]) if w["valid"] >= w["end"]], [3, 4])

    def test_connected_tile_at_tt(self):
        trace = load(DOT.parent / "v1b/tile.json")
        self.assertEqual([group for group, _ in trace["monitors"]], [i//10 for i in range(40)])
        words, analog = trace["words"], trace["analog"]
        self.assertEqual(len(words), 6)
        self.assertEqual(words[3]["results"], [504, 540, 552, 468])
        self.assertAlmostEqual(min(a["first"]-b["ready"] for a, b in zip(words, words[1:])), 140.691)
        for w in words:
            a = w["operands"]
            expected = [sum(a[4*r+k]*a[8+4*c+k] for k in range(4)) for r in range(2) for c in range(2)]
            self.assertEqual(w["results"], expected)
            sample = next(k for k, t in enumerate(analog["time"]) if t >= w["read"])
            for bit in range(40):
                got = analog["uv"][f"q{bit}"][sample] > trace["vdd"]*500000
                self.assertEqual(got, (expected[bit//10] >> (bit%10)) & 1)

    def test_tap_shapers_and_launch_spacing(self):
        for file, spacing, latency in [
                ("optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70.json", 400, 1600),
                ("lean/traces/tail3_w095_inset_gds_tt_480_d70_s100.json", 480, 1540)]:
            trace = load(PHYSICAL / file)
            for g, chain in enumerate(trace["shapers"]):
                for k, tap in enumerate(chain):
                    self.assertEqual(tap, [f"b{g}_{k}", k, 5 if k else 3])
                    for i, (rise, fall) in enumerate(trace["spines"][g][k]):
                        root = trace["root"][i][0]
                        self.assertTrue(root < rise < fall < rise + spacing)
                        self.assertEqual(trace["words"][i]["read"], root + latency)

    def test_comparison_matches_the_selected_burst(self):
        report = LAB / "reports/surfing/comparison.json"
        tail = tile_comparison(report, PHYSICAL / "lean/traces/tail3_w095_inset_gds_tt_480_d70_s100.json")
        compact = tile_comparison(report, PHYSICAL / "lean/traces/cut2_strong_gds_tt_480_d70_s20.json")
        self.assertEqual(tail["area"], 54430.9536)
        self.assertIsNone(tail["clocked"])
        self.assertEqual((tail["weak"]["period"], tail["weak"]["area"]), (1095, 48396.416))
        self.assertTrue(tail["weak"]["accepted"])
        self.assertTrue(tail["split"]["passed"])
        self.assertFalse(compact["split"]["passed"])
        self.assertEqual(tail["controls"]["pipe2d/2"]["period"], 2385)
        self.assertTrue(tail["controls"]["pipe8/8"]["sdf"])
        self.assertFalse(tail["controls"]["tile_compact/1"]["sdf"])

    def test_routed_tile_inputs_and_assist(self):
        for name, period, read, lead in [("tile680", 680, 1950, 40.752), ("guide640", 640, 1920, 110.156)]:
            path = PHYSICAL / "compact_rc/evidence" / (name+"_coupled.json")
            view = load(path)
            self.assertEqual(view["summary"]["period_ps"], period)
            self.assertEqual(view["summary"]["peak_inflight"], 2)
            words = view["words"]
            self.assertAlmostEqual(min(a["first"]-b["ready"] for a,b in zip(words, words[1:])), lead)
            for i, w in enumerate(words):
                self.assertEqual(w["read"], view["root"][i][0]+read)
                for bit, (chain, names) in enumerate(view["monitors"]):
                    tap = view["output_taps"][bit]
                    fast = view["assists"][bit][i][0]
                    self.assertLess(view["spines"][chain][tap][i][0], fast)
                    self.assertAlmostEqual(view["analog"]["fast"][names[0]][i], fast, delta=.003)
            self.assertEqual(tile_comparison(LAB / "reports/surfing/comparison.json", path)["area"], 55051.5488)

    def test_ports_and_stage_overlap(self):
        for corner in ("tt", "ff", "ss"):
            trace = load(ADDER / f"{corner}_ports.json")
            words, summary = trace["words"], trace["summary"]
            self.assertEqual(sorted(w["operands"][0] for w in words), list(range(16)))
            widths = [min(a["end"], b["stage"][1]) - max(a["valid"], b["stage"][0])
                      for a, b in zip(words[:-1], words[1:], strict=True)]
            self.assertGreater(min(widths), 0)
            self.assertAlmostEqual(min(widths), summary["min_stage_overlap_ps"])
            for i, w in enumerate(words):
                x, = w["operands"]
                self.assertEqual(w["results"], [(x & 3) + (x >> 2)])
                self.assertEqual(w["read"], trace["root"][i][0] + 2*summary["period_ps"])
                k = next(k for k, t in enumerate(trace["analog"]["time"]) if t >= w["read"])
                q = sum((trace["analog"]["uv"][f"q{j}"][k] > 500000*trace["vdd"]) << j
                        for j in range(3))
                self.assertEqual(q, w["results"][0])

    def test_phase_histories(self):
        phases = phase_trials()
        self.assertEqual(set(phases), {"tt", "ff", "ss"})
        for p in phases.values():
            self.assertLess(max(map(abs, p["on_ps"])), max(map(abs, p["off_ps"])))
            self.assertLess(max(map(abs, p["matched"]["on"])), max(map(abs, p["matched"]["off"])))
            self.assertNotEqual(p["on_ps"], p["matched"]["on"])

    def test_ff_misses_stay_out_of_passing_traces(self):
        with self.assertRaisesRegex(ValueError, "failed transistor run"):
            load(FAILED)
        windows = counterexample(FAILED)["xor"]
        self.assertEqual([w["stored"] for w in windows], [0, 644, 333, 411])
        self.assertEqual([w["expected"] for w in windows], [0, 900, 333, 155])
        missed = [w for w in windows if w["peak"] < .975]
        self.assertEqual([w["overlap"] for w in missed], [35.273, 19.106])
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / FAILED.name
            data = json.loads(FAILED.read_bytes())
            data["failure"]["stored_words"][1] = 900
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                counterexample(path)

    def test_matched_ff_repair_has_only_tail_overlap(self):
        trace = load(REPAIR)
        old = counterexample(FAILED)
        self.assertEqual(trace["summary"]["peak_inflight"], 1)
        for prev, now in zip(old["xor"], trace["xor"], strict=True):
            self.assertEqual(prev["read"], now["read"])
            self.assertEqual(prev["expected"], now["stored"])
            self.assertGreater(now["overlap"], prev["overlap"])
            self.assertGreater(now["peak"], .9*trace["vdd"])
        for older, newer in zip(trace["words"][:-1], trace["words"][1:], strict=True):
            self.assertLess(older["valid"], newer["start"])
            self.assertGreater(older["end"], newer["ready"])

    def test_same_repair_at_600_ps(self):
        trace = load(REPAIR.with_name("dot4_ff_period600.json"))
        self.assertTrue(trace["analog"])
        self.assertEqual(trace["summary"]["peak_inflight"], 2)
        self.assertEqual(trace["summary"]["retimed"]["q_words"], [0, 900, 333, 155])
        gaps = [a["first"]-b["ready"] for a,b in zip(trace["words"][:-1], trace["words"][1:], strict=True)]
        self.assertAlmostEqual(min(gaps), 50.930)
        self.assertAlmostEqual(max(gaps), 59.108)

    def test_directed_tt_failure_replay_indices(self):
        windows = counterexample(WITNESS, witness=True)["xor"]
        missing = [(i, w) for i, w in enumerate(windows) if w["expected"] != w["stored"]]
        self.assertEqual([(i, w["replay"], w["expected"], w["stored"]) for i, w in missing],
                         [(2, 104, 249, 505), (6, 3552, 248, 504)])
        for i, w in missing:
            self.assertLess(w["onset"], w["end"])
            self.assertGreater(w["fast"], w["end"])
            self.assertLess(w["peak"], .9)

    def test_matched_tt_repair(self):
        trace = load(WITNESS.with_name("dot4_tt_repair.json"))
        old = counterexample(WITNESS, witness=True)
        self.assertEqual(trace["summary"]["peak_inflight"], 2)
        for prev, now in zip(old["xor"], trace["xor"], strict=True):
            self.assertEqual(prev["read"], now["read"])
            self.assertEqual(prev["expected"], now["stored"])
        self.assertEqual([(w["replay"], w["stored"], w["overlap"]) for w in trace["xor"] if "replay" in w],
                         [(104, 249, 96.193), (3552, 248, 97.133)])

    def test_extracted_eight_stage_edges(self):
        trace = load(LAYOUT.with_name("eight_tt.json"), macro=True)
        self.assertTrue(trace["analog"])
        self.assertEqual(len(trace["drawing"]["cells"]), 73)
        self.assertEqual(trace["activity"].keys(), trace["drawing"]["cells"].keys())
        self.assertEqual(len(trace["spines"][0]), 9)
        self.assertEqual(trace["summary"]["peak_inflight"], 2)
        words = trace["words"]
        self.assertAlmostEqual(min(a["first"]-b["ready"] for a, b in zip(words, words[1:])), 23.9594)
        self.assertAlmostEqual(min(min(a["end"], b["stage"][1]) - max(a["valid"], b["stage"][0])
                                   for a, b in zip(words, words[1:])), 162.9849)

    def test_physical_probes_and_layout(self):
        trace = load(LAYOUT, macro=True)
        self.assertTrue(trace["analog"])
        plan, activity = trace["drawing"], trace["activity"]
        self.assertEqual((plan["width"], plan["height"]), (85560, 32980))
        self.assertEqual(len(plan["cells"]), 52)
        self.assertEqual(set(plan["cells"]), set(activity))
        self.assertEqual(trace["summary"]["peak_inflight"], 1)
        for name, c in plan["cells"].items():
            self.assertTrue(set(c["pins"]) <= plan["labels"].keys())
            if c["kind"] != "surf_rx":
                self.assertEqual(len(activity[name]), 16)
        raw = json.loads(LAYOUT.read_bytes())
        self.assertEqual([x[0] for x in activity["fneg0"]], raw["edges"]["fneg0"]["fall_ps"])
        for i, w in enumerate(trace["words"]):
            value = sum((sum(t < w["read"] for t in activity[f"rx{j}"])%2) << j for j in range(3))
            self.assertEqual([value], w["results"])
        widths = []
        for i in range(15):
            live = [activity[k][i] for k in ("s0", "s1", "s2")]
            live += [activity[k][i+1] for k in ("lo", "cy", "ax", "bx")]
            widths.append(min(b for _, b, _ in live)-max(a for a, _, _ in live))
        self.assertAlmostEqual(min(widths), trace["summary"]["min_stage_overlap_ps"])
        self.assertAlmostEqual(min(widths), 25.5843)

    def test_reject_mismatched_drawing_and_trace(self):
        with TemporaryDirectory() as tmp:
            trace = Path(tmp) / "traces/tt.json"
            trace.parent.mkdir()
            trace.write_bytes(LAYOUT.read_bytes())
            evidence = Path(tmp) / "results.json"
            report = (LAYOUT.parent.parent / "results.json").read_bytes()
            wrong = json.loads(report)
            wrong["geometry"]["drawing_sha256"] = "0"*64
            evidence.write_text(json.dumps(wrong))
            with self.assertRaisesRegex(ValueError, "extracted drawing"):
                load(trace, macro=True)
            evidence.write_bytes(report)
            trace.write_bytes(trace.read_bytes()+b" ")
            with self.assertRaisesRegex(ValueError, "changed passing measurement"):
                load(trace, macro=True)

    def test_every_route_segment_fits_the_mask(self):
        from traceview.surfing.physical import drawing

        plan = drawing()
        self.assertEqual(len(plan["routes"]["f3"]), 6)  # shaper, four loads and one trunk
        for legs in plan["routes"].values():
            for leg in legs:
                layers = ["m4"] if len(leg) == 4 else ["m2", "m3"]
                points = list(zip(leg[::2], leg[1::2], strict=True))
                for layer, (x, y), (u, v) in zip(layers, points[:-1], points[1:], strict=True):
                    rects = iter(plan["layers"][layer])
                    self.assertTrue(any(a <= min(x, u) <= max(x, u) <= c and b <= min(y, v) <= max(y, v) <= d
                                        for a, b, c, d in zip(rects, rects, rects, rects, strict=True)))

    def test_reject_changed_sample_or_mismatched_deck(self):
        path = ADDER / "tt_links.json"
        trace = load(path)
        saved = json.loads(path.read_bytes())
        _, pins = trace["monitors"][0]
        volts = trace["analog"]["uv"][pins[1]]
        volts[:] = [0]*len(volts)
        with self.assertRaises(ValueError):
            validate_voltages(trace["analog"], trace["monitors"], saved["edges"],
                              trace["vdd"], len(trace["words"]))
        with TemporaryDirectory() as tmp:
            altered = Path(tmp) / path.name
            altered.write_text(json.dumps(dict(saved, deck_sha256="0"*64)))
            with self.assertRaisesRegex(ValueError, "stale deck"):
                load(altered)

    def test_portable_page(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.html"
            render([DOT, ADDER / "tt_links.json"], path, failure=FAILED,
                   macros=[LAYOUT.with_name("ff.json")], witness=WITNESS)
            text = path.read_text()
            self.assertNotIn("/* TRACES */", text)
            self.assertNotIn("/* LAYOUT */", text)
            self.assertIn('"kind":"extracted"', text)
            self.assertNotIn("https://", text)
            self.assertNotIn("<script src", text)
