"""Verify the physical path and pulse summaries against the saved fast24 evidence."""

import csv
from hashlib import sha256
import json
import tarfile
import unittest

import analyze


def events(name):
    with (analyze.HERE / name).open() as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        for key in row:
            if key not in ("relay", "label"):
                row[key] = float(row[key]) if row[key] else None
        for key in ("stage", "launch", "pe", "period_ps"):
            row[key] = int(row[key])
    return rows


class Int8Test(unittest.TestCase):
    def test_staged_metadata(self):
        import array_pe
        with tarfile.open(analyze.ARCHIVE) as archive:
            meta = json.load(archive.extractfile("surf/transient/meta.json"))
            cells = archive.extractfile("surf/cells.tsv").read()
        expected = meta.pop("area_um2")
        for pe in range(4):
            staged = dict(meta, pe=pe)
            array_pe.check_meta(staged, cells)
            self.assertAlmostEqual(staged["area_um2"], expected)
            array_pe.check_meta(staged, cells)
            with self.assertRaises(ValueError):
                array_pe.check_meta(dict(staged, area_um2=0), cells)
        with self.assertRaises(ValueError):
            array_pe.check_meta(meta, cells + b"\n")

    def test_outputs(self):
        for name, content in analyze.exports():
            with self.subTest(name=name):
                self.assertEqual((analyze.HERE / name).read_text(), content)

    def test_boundaries(self):
        rows = analyze.build()
        all_pes = {(r["design"], r["point"]): r for r in rows["levels.csv"] if r["pe"] == "all"}
        for design in ("pipe", "surf"):
            for stage, count in ((0, 436), (1, 39)):
                gates = [r for r in rows["levels.csv"] if r["design"] == design and
                         r["stage"] == stage and r["point"] == "logic" and r["pe"] == "all"]
                self.assertEqual(sum(r["pins"] for r in gates), count * 4)
            self.assertEqual(all_pes[design, "capture_Q"]["pins"], 64)
        self.assertEqual(all_pes["pipe", "cut_D"]["span_ps"], 2675.121)
        self.assertEqual(all_pes["pipe", "cut_Q"]["span_ps"], 195.665)
        self.assertEqual(all_pes["surf", "internal_X"]["span_ps"], 125.595)
        self.assertEqual(all_pes["surf", "output_X"]["span_ps"], 82.456)
        self.assertEqual(sum(r["extrapolated"] for r in rows["relays.csv"]), 90)
        limits = {r["mode"]: r["radius_ps"] for r in rows["uncertainty.csv"]}
        self.assertEqual((limits["shared"], limits["per_bank"]), (152, 76))

    def test_pulses(self):
        with (analyze.HERE / "pulses.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        for period in ("3400", "3200", "3000"):
            events = [r for r in rows if r["period_ps"] == period]
            self.assertEqual(len(events), 128)
            self.assertEqual(len({(r["launch"], r["relay"]) for r in events}), 128)
            for row in events:
                order = ["e50_ps", "x10_ps", "x50_ps", "x90_ps", "fast_fall50_ps",
                         "fall90_ps", "fall50_ps", "fall10_ps"]
                times = [float(row[key]) for key in order]
                self.assertEqual(times, sorted(times))
                self.assertEqual(bool(row["sdf_x_ps"]), period == "3400")
                if period == "3400":
                    self.assertLess(float(row["x90_ps"]), float(row["model_ready_ps"]))

    def test_transient_snapshot(self):
        import array_pe
        import transient
        rows = events("pulses.csv")
        with (analyze.HERE / "transient.csv").open() as stream:
            expected = list(csv.DictReader(stream))
        actual = list(transient.summarize(rows))
        self.assertEqual(len(actual), len(expected))
        for computed, saved in zip(actual, expected):
            for field, value in computed.items():
                self.assertEqual(str(value) if value is not None else "", saved[field])
        # The four-PE reader must reproduce the control without labelling a
        # partial array as complete. The heavier bit 1 sees these same launches.
        control = [r for r in rows if r["period_ps"] == 3400]
        summary = list(array_pe.by_stage(control))
        self.assertEqual({r["pe"] for r in summary}, {3})
        for row in summary:
            if row["launch"] == "all":
                self.assertEqual(row["x50_span_ps"], [94.045, 17.101][row["stage"]])
        self.assertEqual([r["launch"] for r in control if r["relay"] == "pe3_l1_19"], [3, 4, 6])

    def test_array_replay(self):
        import array_pe

        evidence = json.loads((analyze.HERE / "array_evidence.json").read_text())
        for name, digest in evidence["csv_sha256"].items():
            self.assertEqual(sha256((analyze.HERE / name).read_bytes()).hexdigest(), digest)
        with tarfile.open(analyze.ARCHIVE) as archive:
            meta = json.load(archive.extractfile("surf/transient/meta.json"))
            result = json.load(archive.extractfile("surf/transient/results.json"))
        self.assertEqual(evidence["route_sha256"], meta["route_sha256"])
        self.assertEqual(evidence["scalar_launch_ps"], meta["scalar_launch_ps"])
        self.assertEqual(evidence["read_ps"], meta["read_ps"])
        products = [a * b & 65535 for a, b in evidence["operands"]]
        self.assertEqual(products, meta["expected_words"])
        cuts = evidence["cuts"]
        self.assertEqual([c["pe"] for c in cuts], list(range(4)))
        self.assertEqual(cuts[3]["samples_sha256"], result["samples_sha256"])
        self.assertEqual(cuts[3]["deck_sha256"], meta["sha256"]["run.sp"])
        self.assertEqual([c["forward_loads"] for c in cuts], [16, 8, 8, 0])
        self.assertEqual([len(c["diodes"]) for c in cuts], [0, 4, 9, 0])
        self.assertEqual(cuts[1]["diodes"]["antenna_3"], "o1")
        for cut in cuts:
            self.assertEqual(cut["products"], products)
            self.assertGreaterEqual(min(cut["read_margin_ps"]), result["read_guard_ps"])

        rows = events("array_pulses.csv")
        self.assertEqual(len(rows), 512)
        self.assertEqual([r for r in rows if r["pe"] == 3],
                         [r for r in events("pulses.csv") if r["period_ps"] == 3400])
        active = {(pe, stage, pulse["name"], launch)
                  for pe in range(4) for stage, bank in enumerate(meta["stages"])
                  for pulse in bank["pulses"] for launch, high in enumerate(pulse["values"]) if high}
        digital = {r["relay"]: r for r in analyze.build()["relays.csv"]}
        for row in rows:
            pe, stage, launch = row["pe"], row["stage"], row["launch"]
            self.assertEqual(row["period_ps"], evidence["period_ps"])
            name = row["relay"].removeprefix(f"pe{pe}_")
            active.remove((pe, stage, name, launch))
            ref = digital[row["relay"]]
            self.assertEqual((row["label"], row["load_ff"]), (ref["label"], ref["load_ff"]))
            self.assertEqual((row["sdf_e_ps"], row["sdf_x_ps"], row["sdf_e_to_x_ps"]),
                             (ref["e_rise_ps"], ref["x_rise_ps"], ref["x_delay_ps"]))
            self.assertEqual(row["model_ready_ps"], ref["x_ready_ps"])
            self.assertLess(row["x90_ps"], ref["x_ready_ps"])
            self.assertAlmostEqual(row["x50_ps"] - row["e50_ps"], row["e_to_x50_ps"], delta=.0011)
            self.assertAlmostEqual(row["fall50_ps"] - row["x50_ps"], row["width50_ps"], delta=.0011)
        self.assertFalse(active)
        with (analyze.HERE / "array_summary.csv").open() as stream:
            expected = list(csv.DictReader(stream))
        actual = [{k: str(v) if v is not None else "" for k, v in row.items()}
                  for row in array_pe.by_stage(rows)]
        self.assertEqual(actual, expected)
        output, = [r for r in actual if r["pe"] == r["launch"] == "all" and r["stage"] == "1"]
        self.assertEqual((output["x50_span_ps"], output["x90_span_ps"]), ("82.973", "195.906"))


if __name__ == "__main__":
    unittest.main()
