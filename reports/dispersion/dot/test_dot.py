"""Verify the event archives without rerunning a simulator."""

from collections import Counter
import csv
from hashlib import sha256
import json
import unittest

from analyze import expected, low_edges, profiles, table
from bench import Case, GRAPH, HERE, PERIOD, SHUFFLED, design
from campaign import CONTROLS
from measures import build, read, rectangle


def dot(word):
    low = [(word >> i) & 15 for i in (0,4,8,12)]
    high = [(word >> i) & 15 for i in (16,20,24,28)]
    return sum(a*b for a,b in zip(low,high,strict=True))


class Timing(unittest.TestCase):
    def test_crossings(self):
        lo,hi = low_edges([0.,5.,10.,15.,20.], [0.,.6,1.7,.6,0.],2,3)
        self.assertAlmostEqual(lo,1.5)
        self.assertAlmostEqual(hi,18.5)

    def test_same_budget(self):
        nodes = GRAPH["nodes"]
        by_op = Counter(g["op"] for g in nodes)
        self.assertEqual(by_op, {"sbuf":214, "sxor":114, "smaj":54, "sand":70})
        self.assertEqual(len(Case("cut").bank),21)
        self.assertEqual(len(Case("cut10").bank),15)
        self.assertEqual(len(SHUFFLED),238)
        def counts(name):
            return Counter(g["level"] for g in nodes if Case(name).active(g))
        self.assertEqual(counts("logic"),counts("shuffled"))
        self.assertEqual(counts("logic"),counts("cut10_logic"))
        self.assertEqual(sum(counts("fanout2").values()),238)
        self.assertEqual(counts("swap_a"),counts("swap_b"))
        self.assertEqual({g["id"] for g in nodes if Case("swap_a").active(g)!=Case("swap_b").active(g)},
                         {430,433})

    def test_components(self):
        self.assertEqual(rectangle([[1,1],[2,2]])["word_pct"],100)
        self.assertEqual(rectangle([[1,2],[1,2]])["pin_pct"],100)
        self.assertEqual(rectangle([[1,2],[2,1]])["residual_pct"],100)
        self.assertIsNone(rectangle([[1,1],[1,1]])["word_pct"])
        r = rectangle([[0,4],[1,5]])
        self.assertEqual((r["max_word_ps"], r["max_pin_ps"], r["span_ps"]),(4,1,5))

    def test_no_survivor_bias(self):
        _, groups = read(HERE)
        rows = list(profiles(groups["off"].values()))
        self.assertEqual(rows[6]["runt"],2)
        self.assertTrue(all(r["span_ps"] is not None for r in rows[:6]))
        self.assertTrue(all(r["span_ps"] is None for r in rows[6:]))
        bank = list(profiles(groups["cut"].values(),["cut"]))
        self.assertTrue(bank[8]["complete"])
        self.assertTrue(all(not r["complete"] for r in bank[9:]))

    def test_sums_and_guards(self):
        for kind, cases in CONTROLS.items():
            path = HERE if kind=="nominal" else HERE/kind
            info, groups = read(path)
            words = list(cases[0].words)
            self.assertEqual(info["inputs"],words)
            self.assertEqual(info["answers"],list(map(dot, words)))
            self.assertEqual(info["period_ps"], PERIOD)
            self.assertEqual(set(groups),{case.tag for case in cases})
            truth = [expected(GRAPH,w) for w in words]
            for case in cases:
                with self.subTest(case=case.tag):
                    run = info["runs"][case.tag]
                    group = groups[case.tag]
                    self.assertEqual(sha256(design(case)["deck"].encode()).hexdigest(),run["deck_sha256"])
                    self.assertEqual(run["assisted"],sum(case.active(g) for g in GRAPH["nodes"]))
                    nets = {("input",n) for n in GRAPH["inputs"]} | {("gate",n["id"]) for n in GRAPH["nodes"]}
                    if case.cut:
                        nets |= {("relaunch",n) for n in case.bank}
                    self.assertEqual(set(group),{(k,n,j) for k,n in nets for j in range(len(words))})
                    levels = {n["id"]:n["level"] for n in GRAPH["nodes"]}
                    failures = Counter()
                    for (source,g,j),r in group.items():
                        self.assertEqual(r["bit"],truth[j][g])
                        self.assertEqual(r["level"],levels.get(g,0))
                        if source=="gate" and g in GRAPH["outputs"]:
                            self.assertEqual(r["bit"], (dot(words[j]) >> GRAPH["outputs"].index(g)) & 1)
                        if r["status"] != "pass":
                            failures[r["status"]] += 1
                        if r["status"]=="missing":
                            self.assertIsNone(r["arrival_ps"])
                            continue
                        self.assertLess(abs(r["arrival_ps"]-r["tap_ps"]), PERIOD/2)
                        self.assertLess(r["rise10_ps"],r["arrival_ps"])
                        self.assertGreater(r["fall10_ps"],r["arrival_ps"]+r["width_ps"])
                        if r["status"]=="pass":
                            self.assertEqual(r["actual"],r["bit"])
                            self.assertGreaterEqual(r["peak_v"],1.62)
                        if r["status"]=="runt":
                            self.assertLess(r["peak_v"],1.62)
                    self.assertEqual(run["failures"],dict(failures))
                    bad = [i for i,(w,r) in enumerate(zip(words,run["stored"],strict=True)) if dot(w)!=r]
                    self.assertEqual(run["read_errors"],bad)
                    self.assertEqual(run["passed"],not (bad or failures or run.get("storage_error")
                                                        or run.get("register",{}).get("errors")))
                    if run["passed"]:
                        lo,hi = run["read_window_ps"]
                        self.assertLess(lo,case.read)
                        self.assertGreater(hi,case.read)
                        if case.cut:
                            self.assertGreaterEqual(min(run["register"]["slack_ps"].values()),0)

    def test_tables(self):
        for name in CONTROLS:
            path = HERE if name=="nominal" else HERE/name
            for file,rows in build(path):
                if not rows:
                    continue
                self.assertEqual(table(rows),(path/file).read_bytes(),file)
                if file!="summary.csv":
                    continue
                for row in rows:
                    u,v,w = (row[k] for k in ("max_word_ps","max_pin_ps","span_ps"))
                    self.assertTrue(max(u,v)<=w<=u+v+.001)
                    self.assertAlmostEqual(sum(row[k+"_pct"] for k in ("pin","word","residual")),100,places=2)
                    self.assertGreater(row["quiet_ps"],0)

    def test_bit_eight(self):
        info = json.loads((HERE/"results.json").read_bytes())
        words = info["answers"]
        observed = info["runs"]["original"]["stored"]
        self.assertEqual([v-w for v,w in zip(observed, words,strict=True)],[0,0,256,0,0,0,256,0])
        with (HERE/"xor.csv").open() as f:
            missed = [r for r in csv.DictReader(f) if r["case"]=="original" and r["output"]=="missing"]
        self.assertEqual([int(r["launch"]) for r in missed],[2,6])
        self.assertTrue(all(float(r["peak_v"]) < .9 and r["inputs_ok"]=="True" for r in missed))


if __name__ == "__main__":
    unittest.main()
