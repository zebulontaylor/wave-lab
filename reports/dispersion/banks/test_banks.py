"""Offline deck and checker tests. Synthetic signals exercise the checks only."""

from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from banks import archive, bench
from measures import read

STEP = 5
TIME = list(range(0, bench.ROOTS[-1] + bench.READ + 401, STEP))
HERE = Path(__file__).resolve().parent


class Evidence(unittest.TestCase):
    def test_archive(self):
        info, groups = read(HERE)
        cases = {case.tag: case for case in archive.DEFAULT + archive.STRONG}
        self.assertEqual(info["inputs"], list(bench.dot.WORDS))
        self.assertEqual(info["answers"], [bench.dot.run.graph.reference("dot4", w) for w in info["inputs"]])
        with (HERE / "timing.csv").open() as f:
            timing = list(csv.DictReader(f))
        profiles, xor, summary = [], [], []
        for name, group in groups.items():
            case, result = cases[name], info["runs"][name]
            deck = bench.design(case)["deck"]
            self.assertEqual(result["deck_sha256"], sha256(deck.encode()).hexdigest())
            expected = {("input" if not level else "gate", i, j) for level, ids in enumerate(bench.LEVELS)
                        for i in ids for j in range(len(info["inputs"]))}
            expected.update(("relaunch", i, j) for level in case.cuts for i in bench.LEVELS[level]
                            for j in range(len(info["inputs"])))
            self.assertEqual(set(group), expected)
            rows = list(group.values())
            failures = Counter(r["status"] for r in rows if r["status"] != "pass")
            self.assertEqual(result["failures"], dict(failures))
            bad_reads = [j for j, (want, actual) in enumerate(zip(info["answers"], result["stored"], strict=True))
                         if want != actual]
            self.assertEqual(result["read_errors"], bad_reads)
            commands = [dict(r, level=int(r["level"]), weak=int(r["weak"]), min_v=float(r["min_v"]))
                        for r in timing if r["case"] == name]
            weak = sum(r["weak"] for r in commands)
            self.assertEqual(result["weak_timing_pulses"], weak)
            self.assertEqual(result["passed"], not (weak or failures or bad_reads or result["storage_error"]
                                                     or any(b["errors"] for b in result["banks"])))
            profiles.extend(archive.levels(rows, commands, result))
            joins = [r for r in bench.joins(rows, case.cuts) if r["gate"] == 474 or r["output"] != "pass"]
            xor.extend(joins)
            summary.append(archive.summary(case, result, commands, [r for r in joins if r["gate"] == 474]))
        for name, data in (("levels.csv", profiles), ("xor.csv", xor), ("summary.csv", summary)):
            self.assertEqual(bench.analyze.table(data), (HERE / name).read_bytes(), name)


class Deck(unittest.TestCase):
    def test_tx_drive_and_skew(self):
        case = bench.Case("off", phases=(1170, 2550), tx_drive=4.8, skew=(419, 420, 40))
        deck = bench.design(case)["deck"]
        self.assertEqual(deck.count("surf_tap wn=4.8"), 1)
        self.assertIn("Xb1_0 restart1 b1_neg1 b1_0 vdd surf_tap wn=4.8", deck)
        self.assertIn("Xskew_0 skewclk skew_neg1 skew_0 vdd surf_tap wn=2.4", deck)
        self.assertIn("+ 2945.0p 0 2975.0p 1.8", deck)
        wires = [line.split() for line in deck.splitlines() if line.startswith("R")]
        self.assertCountEqual([p[2] for p in wires if p[2].startswith("cmd")],
                              [f"cmd{i}" for c in case.cuts for i in bench.LEVELS[c]])
        for i in (419, 420):
            self.assertIn(f"Cdummy{i} dummy{i} 0 6f", deck)
            self.assertIn(f"skewtx_l0 cmd{i} 8.929", deck)
        self.assertEqual(deck.count("Cpadf"), 452)

    def test_connectivity_and_loading(self):
        for cuts in ((5, 10), (1, 2), (3, 6), (13, 14)):
            for mode, off in (("off", 452), ("full", 0), ("logic", 214)):
                d = bench.design(bench.Case(mode, cuts))
                lines = [line.split() for line in d["deck"].splitlines() if line.startswith(("X", "C", "R"))]
                devices = {line[0]: line[1:] for line in lines}
                self.assertEqual(len(lines), len(devices))
                self.assertEqual(sum(k.startswith("Cpadf") for k in devices), off)
                taps = [v[2] for v in devices.values() if "surf_tap" in v]
                self.assertCountEqual(taps, [*d["pins"]["taps"], "b1_0", "b2_0"])
                bank = {i for cut in cuts for i in bench.LEVELS[cut]}
                self.assertCountEqual([v[1] for k, v in devices.items() if k.startswith("Rrtx")
                                       and v[1].startswith("cmd")], [f"cmd{i}" for i in bank])
                for k, cut in enumerate(cuts, 1):
                    for i in bench.LEVELS[cut]:
                        self.assertEqual(devices[f"Xff{i}"], [f"mid{k}", f"md{i}", "0", "0",
                                                              "vdd", "vdd", f"mq{i}", "dfxtp_1"])
                        self.assertEqual(devices[f"Xread{i}"], [f"t{i}", f"n{i}", "clear", f"md{i}",
                                                                 "vdd", "surf_rx"])
                        self.assertEqual(devices[f"Xput{i}"], [f"mq{i}", f"cmd{i}", f"rt{i}",
                                                                f"rn{i}", "vdd", "surf_tx"])
                        for rail in "tn":
                            self.assertEqual(devices[f"Cwire{rail}{i}"][-1], "3f")
                            self.assertEqual(devices[f"Cr{rail}{i}"][-1], "1f")
                for node in bench.dot.GRAPH["nodes"]:
                    i = node["id"]
                    args = [("r" if j in bank else "") + rail for j in node["args"]
                            for rail in bench.dot.run.rail(j)]
                    self.assertEqual(devices[f"Xg{i}"][:-5], args)
                    fast = f"f{i}" if bench.dot.Case(mode).active(node) else "0"
                    self.assertEqual(devices[f"Xg{i}"][-5], fast)

    def test_bad_options(self):
        for cuts in ((0, 5), (10, 5), (5, 5), (5, 15)):
            with self.assertRaises(ValueError):
                bench.Case("off", cuts)
        for phases in ((0, 1250), (2500, 1250), (1250, 4000)):
            with self.assertRaises(ValueError):
                bench.Case("off", phases=phases)
        for skew in ((419, 419, 40), (273, 420, 40), (419, 420, 0)):
            with self.assertRaises(ValueError):
                bench.Case("off", skew=skew)


def waveform(changes, initial=0):
    """Produce 30 ps ramps centered on the requested transitions."""
    values = [1.8 * initial] * len(TIME)
    for t, bit in changes:
        i = t // STEP
        end = bit * 1.8
        start = values[i-3]
        values[i-3:i+3] = [start + (end-start)*j/6 for j in range(6)]
        values[i+3:] = [end] * (len(values)-i-3)
    return values


def pulses(delay, width=150, mask=None):
    edges = [(r + delay + dt, bit) for j, r in enumerate(bench.ROOTS)
             if mask is None or mask[j] for dt, bit in ((0, 1), (width, 0))]
    return waveform(edges)


class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = bench.Case("off")
        cls.deck = bench.design(cls.case)
        truth = [bench.analyze.expected(bench.dot.GRAPH, w) for w in bench.dot.WORDS]
        signals = {"clk": pulses(0, 500), "clear": waveform([(115, 0)], 1)}
        for k, phase in enumerate(cls.case.phases, 1):
            signals[f"mid{k}"] = pulses(phase, 500)
            signals[f"restart{k}"] = pulses(phase+170, 500)
            signals[f"b{k}_0"] = pulses(phase+270)
        for level, ids in enumerate(bench.LEVELS):
            start = 5 * ((level-1) // 5) if level else 0
            tap = (start // 5)*1420 + 200 + (level-start)*100
            signals[f"b0_{level}"] = pulses(tap)
            for i in ids:
                bits = [word[i] for word in truth]
                signals[f"f{i}"] = signals[f"b0_{level}"]
                signals[f"t{i}"] = pulses(tap+70, mask=bits)
                signals[f"n{i}"] = pulses(tap+70, mask=[1-b for b in bits])
                if level in cls.case.cuts:
                    phase = cls.case.phases[cls.case.cuts.index(level)]
                    signals[f"cmd{i}"] = pulses(phase+370)
                    signals[f"rt{i}"] = pulses(phase+440, mask=bits)
                    signals[f"rn{i}"] = pulses(phase+440, mask=[1-b for b in bits])
                    signals[f"md{i}"] = waveform(zip([r+tap+170 for r in bench.ROOTS], bits))
                    signals[f"mq{i}"] = waveform(zip([r+phase+200 for r in bench.ROOTS], bits))
                if i in bench.dot.GRAPH["outputs"]:
                    q = bench.dot.GRAPH["outputs"].index(i)
                    signals[f"q{q}"] = waveform(zip([r+tap+170 for r in bench.ROOTS], bits))
        cls.signals = signals

    def test_clean_trace(self):
        rows, result = bench.measure(self.case, self.deck, TIME, self.signals)
        self.assertTrue(result["passed"], result)
        self.assertEqual(len(rows), 8 * (32+452+40+15))
        self.assertEqual(len(list(bench.joins(rows, self.case.cuts))), 8 * 238)
        self.assertEqual(result["stored"], result["answers"])
        for bank in result["banks"]:
            self.assertGreater(min(bank["slack_ps"].values()), 0)

    def test_missing_relaunch(self):
        i = bench.LEVELS[5][0]
        signals = dict(self.signals)
        start = (bench.ROOTS[0] + self.case.phases[0]) // STEP
        count = bench.dot.PERIOD // STEP
        for pin in (f"rt{i}", f"rn{i}"):
            signals[pin] = signals[pin].copy()
            signals[pin][start:start+count] = [0] * count
        _, result = bench.measure(self.case, self.deck, TIME, signals)
        self.assertFalse(result["passed"])
        self.assertEqual(result["failures"], {"missing": 1})
        self.assertEqual(result["first_bad_event"]["kind"], "relaunch")
        self.assertEqual(result["stored"], result["answers"])

    def test_weak_command_archive(self):
        signals = dict(self.signals)
        pin = "cmd273"
        signals[pin] = [v * .85 for v in signals[pin]]
        with self.assertRaisesRegex(ValueError, pin):
            bench.measure(self.case, self.deck, TIME, signals)
        timing = []
        rows, result = bench.measure(self.case, self.deck, TIME, signals, timing=timing)
        self.assertFalse(result["passed"])
        self.assertEqual(result["weak_timing_pulses"], 8)
        self.assertEqual(result["first_weak_timing"]["pin"], pin)
        self.assertEqual(result["stored"], result["answers"])
        self.assertFalse(result["failures"])
        levels = list(archive.levels(rows, timing, result))
        self.assertTrue(levels[5]["complete"])
        self.assertEqual(levels[6]["weak_timing"], 8)
        self.assertTrue(all(not r["complete"] and r["span_ps"] is None for r in levels[6:]))

    def test_insufficient_tx_lead(self):
        i = bench.LEVELS[10][0]
        signals = dict(self.signals)
        signals[f"cmd{i}"] = pulses(2500+220)
        _, result = bench.measure(self.case, self.deck, TIME, signals)
        self.assertFalse(result["passed"])
        self.assertFalse(result["banks"][0]["errors"])
        self.assertLess(result["banks"][1]["slack_ps"]["tx_lead"], 0)

    def test_skew_timing(self):
        case = bench.Case("off", skew=(419, 420, 40))
        signals = dict(self.signals, skewclk=pulses(2710, 500), skew_0=pulses(2810))
        offset = case.skew[-1] // STEP
        for i in (419, 420):
            for pin in (f"cmd{i}", f"rt{i}", f"rn{i}"):
                signals[pin] = [0] * offset + signals[pin][:-offset]
        _, result = bench.measure(case, bench.design(case), TIME, signals)
        self.assertTrue(result["passed"], result)
        signals["skewclk"] = pulses(2670, 500)
        with self.assertRaisesRegex(ValueError, "wrong skew clock schedule"):
            bench.measure(case, bench.design(case), TIME, signals)


if __name__ == "__main__":
    unittest.main()
