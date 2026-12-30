"""Replay every saved timing interval from the winning paths and TT checks."""

import csv
import gzip
from itertools import groupby
import json
import unittest

import sweep


def data_for(rows):
    data = {}
    for row in rows:
        k = sweep.key(row)
        if k in data:
            raise ValueError(f"Duplicate arrival at {k}")
        row["arrival_ps"] = float(row["arrival_ps"])
        row["slew_ps"] = float(row["slew_ps"])
        path = row["path"].split()
        if not path[0].endswith("/Q") or path[-1] != row["pin"]:
            raise ValueError(f"Invalid path at {k}")
        forks = [str(sweep.FORKS[p][0]) for p in path if p in sweep.FORKS]
        if (forks or ["other"]) != [row["via"]]:
            raise ValueError(f"Incorrect fork at {k}")
        data[k] = row
    if data.keys() != sweep.KEYS:
        raise ValueError(f"Missing or unexpected pin checks {data.keys() ^ sweep.KEYS}")
    return data


class ArchiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = sweep.HERE
        with (cls.home / "sweep.csv").open() as stream:
            cls.rows = list(csv.DictReader(stream))
        with (cls.home / "checks.tsv").open() as stream:
            cls.checks = {sweep.key(r): r for r in csv.DictReader(stream, delimiter="\t")
                          if sweep.setting(r) == sweep.ZERO}
        cls.timing = json.loads((sweep.LAB / "reports/arithmetic/csa.json").read_text())
        with gzip.open(sweep.ARCHIVE / "pins.json.gz") as stream:
            cls.pins = json.load(stream)["csa"]

    def test_hashes(self):
        manifest = json.loads((self.home / "manifest.json").read_text())
        source = json.loads((sweep.ARCHIVE / "sources.json").read_text())
        self.assertEqual(manifest["points"], len(self.rows))
        self.assertEqual(manifest["corner"], sweep.TT)
        self.assertTrue(manifest["opensta"].startswith("OpenSTA 2.7.0 "))
        for name, digest in manifest["outputs"].items():
            self.assertEqual(sweep.screen.digest(self.home / name), digest)
        for path in (self.home / "sweep.py", self.home / "sweep.tcl",
                     sweep.PHYSICAL / "scripts/measure.tcl", sweep.ARCHIVE / "pins.json.gz"):
            self.assertEqual(sweep.screen.digest(path), manifest["sha256"][path.name])
        for name, digest in source["layouts"]["csa"]["sha256"].items():
            if name in manifest["sha256"]:
                self.assertEqual(manifest["sha256"][name], digest)

    def test_replay(self):
        self.assertEqual([sweep.setting(row) for row in self.rows], sweep.grid())
        corner = self.timing["corners"][0]
        unchanged = {p["name"]: (p["early_ps"], p["late_ps"]) for p in corner["internal"]
                     if p["name"] not in sweep.GATES}
        probes = {}
        with gzip.open(self.home / "paths.csv.gz", "rt") as stream:
            groups = groupby(csv.DictReader(stream), sweep.setting)
            for saved, (point, records) in zip(self.rows, groups, strict=True):
                self.assertEqual(sweep.setting(saved), point)
                data = data_for(records)
                if point == sweep.ZERO:
                    raw = data
                    reference = sweep.check_raw(raw, self.pins)
                sweep.check_sample(point, data, raw)
                self.check_envelopes(point, data)
                if point in sweep.PROBES:
                    probes[point] = data
                result = sweep.summarize(point, data, self.checks, unchanged,
                                         self.timing["uncertainty_ps"])
                self.assertEqual(saved, {k: str(v) for k, v in result.items()
                                         if not k.endswith("_path")})
        probes[sweep.RESTORED] = raw
        sweep.validate_probes(self.home, self.checks, probes)
        with (self.home / "wires.csv").open() as stream:
            for saved, expected in zip(csv.DictReader(stream),
                                       sweep.wire_rows(reference, raw, raw), strict=True):
                self.assertEqual(saved, {k: str(v) for k, v in expected.items()})

    def check_envelopes(self, point, data):
        # Subtract the offset from each winning arrival to recover its
        # intercept. The extremum across branches must match OpenSTA.
        mode, a, b = point
        early = (min(1496.896 + a, 1728.002),
                 min(1360.625 + a, 1605.327 + b, 1711.662))
        if mode == "early":
            a = b = 0
        late = (max(4531.129, 3118.490 + a, 3796.841 + b),
                max(4487.239, 3173.291 + a, 3851.642 + b))
        for i, pin in enumerate(sweep.RECEIVERS.values()):
            for sense, expected in (("min", early[i]), ("max", late[i])):
                actual = sweep.extreme(data, pin, sense)["arrival_ps"]
                self.assertAlmostEqual(actual, expected, delta=0.001, msg=str(point))

    def test_path_switches(self):
        axis = [r for r in self.rows if r["mode"] == "fixed" and r["d492_ps"] == "0"]
        for bit, changes in ((8, [(0, "493"), (232, "other")]),
                             (9, [(0, "493"), (246, "492")])):
            groups = groupby(axis, lambda row: row[f"b{bit}_early_via"])
            self.assertEqual([(int(next(g)["d493_ps"]), via) for via, g in groups], changes)
        pairs = [r for r in self.rows if r["mode"] == "fixed" and r["d493_ps"] == r["d492_ps"]]
        for bit, switch in ((8, 740), (9, 640)):
            first = next(r for r in pairs if r[f"b{bit}_late_via"] == "492")
            self.assertEqual(int(first["d493_ps"]), switch)
        grid = {(int(r["d493_ps"]), int(r["d492_ps"])): r for r in self.rows
                if r["mode"] == "fixed" and int(r["d493_ps"]) % 10 == 0
                and int(r["d493_ps"]) <= 500 and int(r["d492_ps"]) <= 500}
        self.assertEqual(len(grid), 51 * 51)
        for (a, b), row in grid.items():
            self.assertEqual(row["internal_floor_ps"] == "2845", a >= 330 and b >= 80)
            self.assertEqual(row["b8_span_ps"] == "2804", a >= 240)
            self.assertEqual(row["b9_span_ps"] == "2777", a >= 360 and b >= 110)


if __name__ == "__main__":
    unittest.main()
