"""Check exact case selection, measured-input propagation and local timing errors."""
import csv
import gzip
from pathlib import Path
import tempfile
import unittest

import numpy as np

import replay as r
import residuals as residual


class ResidualTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = residual.ARCHIVE
        if not cls.path.is_file():
            cls.path = r.HERE.parents[2] / "build/dispersion/tmp/prelim/pulses.csv.gz"
        with (r.HERE / "residuals.csv").open() as f:
            cls.rows = list(csv.DictReader(f))

    def test_counts_and_decomposition(self):
        self.assertEqual(len(self.rows), 3*8*452)
        keys = {(row["case"], row["launch"], row["gate"]) for row in self.rows}
        self.assertEqual(len(keys), len(self.rows))
        self.assertEqual({row["case"] for row in self.rows}, set(residual.CASES))
        for row in self.rows:
            error = float(row["local_error_ps"]) + float(row["inherited_ps"])
            self.assertAlmostEqual(error, float(row["projected_error_ps"]), places=5)
            if row["op"] == "sbuf" and row["assisted"] == "0":
                self.assertEqual(row["phase_ps"], "")
                self.assertEqual(row["tap_ps"], "")
            if row["case"] == "cut" and row["level"] == "9":
                self.assertEqual(row["inherited_ps"], "0.0")
                self.assertEqual(row["relaunch_input"], "1")

    def test_extremes(self):
        expected = {"full": (60.89, 53.141, 56.971), "logic": (68.807, 46.992, 63.060),
                    "cut": (52.539, 38.053, 48.467)}
        for name, result in expected.items():
            end = [row for row in self.rows if row["case"] == name and row["level"] == "15"]
            self.assertEqual(len(end), 80)
            for key, width in zip(("measured", "projected", "local"), result, strict=True):
                self.assertAlmostEqual(np.ptp([float(row[key+"_ps"]) for row in end]), width, places=3)
        logic = [row for row in self.rows if row["case"] == "logic" and row["gate"] == "483"]
        self.assertEqual(max(logic, key=lambda row: float(row["measured_ps"]))["launch"], "0")
        self.assertEqual(min(logic, key=lambda row: float(row["measured_ps"]))["launch"], "7")

    def test_exact_case_filtering(self):
        build = r.HERE.parents[2] / "build"
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="dispersion-tree-replay-residuals-", dir=build) as dest:
            path = Path(dest) / "test.csv.gz"
            with gzip.open(self.path, "rt") as source, gzip.open(path, "wt") as target:
                target.write(source.read())
                target.write("full_tx+35,0,input,0,0,0,,,,,,missing\n")
                target.write("logic_warm,0,input,0,0,0,,,,,,missing\n")
            self.assertEqual(residual.load(path), residual.load(self.path))
            with gzip.open(path, "at") as target:
                target.write("full,0,input,0,0,0,,,,,,missing\n")
            with self.assertRaises(ValueError):
                residual.load(path)

    def test_scalar_projection(self):
        # The reference solver needs absolute time, including the launch epoch.
        bursts = residual.load(self.path)
        for name in ("full", "logic"):
            data = bursts[name]
            inputs, pulses = [], []
            for i, word in enumerate(residual.WORDS):
                tx = [data["input", n, i][0] for n in r.INPUTS]
                inputs.append(dict(word=word, rise_ps=[p.rise_ps+i*r.PERIOD for p in tx],
                                   width_ps=[p.width_ps for p in tx]))
                taps = [data["input" if n in r.INPUTS else "gate", n, i][1]+i*r.PERIOD
                        for n in range(r.SIZE)]
                pulses.append(dict(rise_ps=taps, width_ps=200))
            timing = dict(corner="tt", period_ps=r.PERIOD, per_node=True, pulses=pulses)
            # In the mixed case, full assistance is not the correct control.
            # Ground the buffer rows by replacing their phase curves with their
            # existing unassisted delay and width, preserving the skew fit.
            cells = r.CELLS
            if name == "logic":
                cells = dict(cells, cells=[
                    dict(row, delay_ps=[row["unassisted_ps"]]*len(row["phase_ps"]),
                         width_ps=[row["unassisted_width_ps"]]*len(row["phase_ps"]))
                    if row["op"] == "sbuf" else row for row in cells["cells"]])
            result = r.model.replay(r.GRAPH, cells, timing, inputs, trace=True)
            for row in self.rows:
                if row["case"] != name:
                    continue
                i, n = int(row["launch"]), int(row["gate"])
                actual = result["trace"][i][n]["rise_ps"] - i*r.PERIOD
                self.assertAlmostEqual(float(row["projected_ps"]), actual, places=5)


if __name__ == "__main__":
    unittest.main()
