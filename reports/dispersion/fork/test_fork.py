"""Check which paths set the spans, and distinguish lost pulses from late edges."""

from collections import Counter
import csv
from pathlib import Path
import unittest

import numpy as np

from extract import CASES, HERE, VDD, when


def data(name):
    with (HERE/name).open(newline="") as f:
        return list(csv.DictReader(f))


class Fork(unittest.TestCase):
    def test_late_step(self):
        samples=np.genfromtxt(HERE/"late.csv",delimiter=",",names=True)
        t=samples["t_ps"]
        self.assertTrue(np.all(np.diff(t)>0))
        self.assertAlmostEqual(when(t,samples["data"],.9),2792.558,places=2)
        spans={}
        for cell in CASES:
            records=[r for r in data("stream.csv") if r["cell"]==cell]
            self.assertEqual([r["edge"] for r in records],["rise","fall"]*5)
            self.assertTrue(all(r["status"]=="ok" for r in records))
            for frac,key in ((.5,"output_ps"),(.9,"out90_ps")):
                self.assertAlmostEqual(when(t,samples[cell],VDD*frac),float(records[2][key]),places=2)
            self.assertEqual(when(t,samples[cell],1.62)>3200,cell=="dlxtn_1")
            spans[cell]=np.ptp([float(r["output_ps"]) for r in records])
        self.assertAlmostEqual(spans["fixed"]-spans["boost4c32"],335.74,places=2)
        self.assertAlmostEqual(spans["dlxtn_1"],1277.911,places=2)

    def test_pulse_survival(self):
        pulses=[r for r in data("phases.csv") if r["kind"]=="pulse"]
        waves=np.genfromtxt(HERE/"pulse400.csv",delimiter=",",names=True)
        for cell in CASES:
            group=[r for r in pulses if r["cell"]==cell]
            self.assertEqual(len({(r["input_ps"],r["edge"],r["width_ps"]) for r in group}),24)
            for r in group:
                if (r["edge"],r["width_ps"])!=("rise","400"):
                    continue
                v=waves[cell][waves["start_ps"]==float(r["input_ps"])]
                edges=np.count_nonzero(np.diff(v>.9))
                status="lost" if edges<2 else "ok" if v.max()>=1.62 else "runt"
                self.assertEqual(status,r["status"])
        stats=Counter(r["status"] for r in pulses if r["cell"]=="boost4c32")
        self.assertEqual(stats,{"lost":13,"ok":11})
        self.assertAlmostEqual(waves["boost4c32"][waves["start_ps"]==1224.901].max(),.8481,places=4)

    def test_fixed_and_assisted(self):
        phase=[r for r in data("phases.csv") if r["kind"]=="phase"]
        inj={r["case"]:r for r in data("injected.csv")}
        for cell in CASES:
            r=inj[cell]
            times=[float(p["output_ps"]) for p in phase if p["cell"]==cell and
                   ((p["edge"]=="fall" and 1224.901<=float(p["input_ps"])<=2516.651) or
                    (p["edge"]=="rise" and 1307.248<=float(p["input_ps"])<=2792.558))]
            self.assertAlmostEqual(min(times),float(r["proxy_early_ps"]))
            self.assertAlmostEqual(max(times),float(r["proxy_late_ps"]))
            for bit,gate,expected in ((8,491,117),(9,492,131)):
                span,early,late=(f"b{bit}_"+key for key in ("span_ps","early_path","late_path"))
                self.assertEqual(r[late],inj["fixed"][late])
                if cell=="fixed":
                    self.assertIn("wp_proxy",r[early])
                else:
                    self.assertEqual(int(inj["fixed"][span])-int(r[span]),expected)
                    self.assertIn(f"_{gate}_/",r[early])
                    self.assertNotIn("wp_proxy",r[early])

    def test_delay_locations(self):
        cases={r["case"]:r for r in data("results.csv") if r["period_ps"] in ("","3444")}
        designs={r["design"]:r for r in data("../compressors/windows.csv") if r["corner"]=="tt"}
        bits={(r["design"],r["bit"]):r for r in data("../compressors/bits.csv") if r["corner"]=="tt"}
        for model,route,delta in (("raw","csa1",0),("delay","fork1",26),("delay_pair","fork2",3)):
            r=cases[model]
            self.assertEqual(int(r["internal_floor_ps"])-int(designs[route]["internal_floor_ps"]),delta)
            self.assertEqual(designs[route]["feasible"],"False")
            for b in ("8","9"):
                self.assertEqual(int(r[f"b{b}_span_ps"]),int(r[f"b{b}_late_ps"])-int(r[f"b{b}_early_ps"]))
                if model=="raw":
                    self.assertEqual(r[f"b{b}_span_ps"],bits[route,b]["raw_span_ps"])
        self.assertEqual(int(bits["csa1","9"]["raw_span_ps"])-int(bits["fork2","9"]["raw_span_ps"]),360)
        self.assertEqual(int(bits["fork2","8"]["raw_span_ps"])-int(bits["fork1","8"]["raw_span_ps"]),17)
