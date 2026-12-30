"""Check the independent fixtures, evidence and one-shot policy without physical jobs."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __package__:
    from . import assess, challenge, interlock, report_interlock, rtl_cases, streams
    from .run import HERE, digest, load, write
else:
    import assess
    import challenge
    import interlock
    import report_interlock
    import rtl_cases
    import streams
    from run import HERE, digest, load, write


class ManifestFree(unittest.TestCase):
    def test_interlock_evidence(self):
        folder = HERE / "evidence/interlock"
        result = load(folder / "interlock.json")
        for name, key in result["sha256"].items():
            self.assertEqual(digest(folder / name), key)
        case = interlock.fixture()
        summary = result["summary"]
        self.assertEqual(result["inputs_sha256"], digest(assess.COMMITMENT))
        self.assertEqual(result["candidates"][summary["winner"]], summary["graph_sha256"])
        self.assertEqual(result["training"]["energy_lead"]["stage"], "route")
        self.assertEqual(result["training"]["energy"]["violations"], 0)
        for role, name in (("training", "train.hex"), ("holdout", "holdout.hex")):
            leads = report_interlock.check_burst(case, folder / f"{role}.json",
                                                 rtl_cases.inputs(case)[name], summary["spef_sha256"])
            self.assertEqual(leads, result["first_output_lead_ps"][role])
            self.assertGreater(min(leads), 0)
            self.assertEqual(load(folder / f"{role}.json")["errors"], {})
        self.assertEqual(load(folder / "audit.json")["outcome"]["release_code"], summary["release_code"])

    def test_registered_blend(self):
        folder = HERE / "evidence/blend"
        schedule = load(folder / "schedule.json")
        summary = load(folder / "summary.json")
        case = next(c for c in rtl_cases.regions() if c.name == "blend")
        self.assertEqual(digest(folder / "frozen.json"), schedule["frozen_sha256"])
        self.assertEqual(load(folder / "comparison.json")["shared"]["rtl_sha256"],
                         [rtl_cases.hashes()["blend"]["region.sv"]])
        self.assertEqual(load(folder / "mapping.json")["bypasses"]["out[0]"]["launch"], "x[0]")
        self.assertFalse(schedule["trials"][0]["passed"])
        seen = set()
        for role, row in (("training", schedule["trials"][-1]), ("holdout", schedule["holdout"])):
            path = folder / (row["path"] + ".json")
            data = load(path)
            self.assertEqual(digest(path), summary[role]["results_sha256"])
            self.assertEqual(data["graph_sha256"], summary["graph_sha256"])
            self.assertTrue(row["qualified"] and data["passed"] and data["drivers"]["passed"])
            self.assertTrue(data["output"]["passed"] and not data["errors"])
            for key, value in schedule["selected"].items():
                self.assertEqual(row[key], value)
            self.assertEqual(data["useful"], 6)
            for word, result in zip(data["source"]["words"][:6], data["expected"][:6], strict=True):
                self.assertEqual(case.expected(word), result)
                self.assertNotIn(word, seen)
                seen.add(word)

    def test_stream_bursts(self):
        self.assertEqual(streams.hashes(), load(HERE / "streams.json"))
        evidence = load(HERE / "stream-results.json")
        self.assertEqual(evidence["inputs_sha256"], digest(HERE / "streams.json"))
        self.assertEqual(evidence["common_flags"], ["--allow-bypass"])
        boundaries = {"fir3": {127, 128}, "weighted4": {255, 256}, "sad4": {0, 63, 127}}
        for case in streams.regions():
            for mode in assess.MODES:
                row = evidence["cases"][case.name][mode]
                if case.name == "sad4":
                    self.assertEqual(row["status"], "fail")
                    self.assertIn("$_SDFF_PN1_", row["error"])
                else:
                    self.assertEqual(row["process"]["exit"], 0)
                    self.assertIn("cell SAT", row["proof"])
                    self.assertGreater(row["placed_fj"], 0)
            files = streams.inputs(case)
            for burst in ("train.hex", "holdout.hex"):
                pairs = [[int(n, 16) for n in line.split()] for line in files[burst].splitlines()]
                self.assertEqual(len(pairs), 6)
                self.assertLessEqual(boundaries[case.name], {y for _, y in pairs})
                for column, width in enumerate(case.widths):
                    for i in range(width):
                        self.assertEqual({(p[column] >> i) & 1 for p in pairs}, {0, 1})

    def test_committed_bursts(self):
        self.assertEqual(rtl_cases.hashes(), load(assess.COMMITMENT))
        for case in rtl_cases.regions():
            data = rtl_cases.inputs(case)
            words = set()
            for name in ("train.hex", "holdout.hex"):
                rows = [[int(x, 16) for x in line.split()] for line in data[name].splitlines()]
                self.assertEqual(len(rows), 6)
                changed = 0
                for word, expected in rows:
                    self.assertNotIn(word, words)
                    words.add(word)
                    self.assertEqual(case.expected(word), expected)
                    changed |= expected ^ rows[0][1]
                self.assertEqual(changed, (1 << case.widths[1]) - 1)

    def test_hazard_protocol(self):
        # Cover x0, load-use, shift/shift, writeback conflicts, and invalid ID.
        patterns = [
            ((0, 4, 0, 0, 1, 1, 0, 0, 1), (0, 0)),
            ((4, 5, 4, 3, 1, 1, 0, 0, 0), (1, 1)),
            ((4, 5, 3, 5, 1, 0, 1, 1, 0), (0, 2)),
            ((4, 5, 3, 6, 1, 0, 1, 0, 0), (1, 0)),
            ((4, 5, 3, 5, 1, 0, 0, 0, 1), (1, 2)),
            ((4, 5, 4, 5, 0, 1, 0, 0, 1), (0, 3)),
        ]
        case = interlock.fixture()
        for fields, (stall, reads) in patterns:
            packed = sum(x << i for x, i in zip(fields, [0, 5, 10, 15, 20, 21, 22, 23, 24], strict=True))
            self.assertEqual(case.expected(packed), stall | (reads << 1))

    def test_packed_arithmetic(self):
        cases = {case.name: case for case in rtl_cases.regions()}
        self.assertEqual(cases["gain"].expected(0xfff), 136)
        self.assertEqual(cases["distance"].expected(3 | 31 << 5), 28 | 1 << 5)
        self.assertEqual(cases["rotate"].expected(0x81 | 2 << 8), 0x60)
        self.assertEqual(cases["blend"].expected(0x7fff), 185)

    def test_placement_omits_holdout_and_manifest(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            assess.materialize(interlock.fixture(), source)
            self.assertEqual({p.name for p in source.iterdir()}, {"region.sv", "train.hex"})

    def test_saved_comparison(self):
        data = load(HERE / "manifest-free.json")
        report = (HERE / "MANIFEST_FREE.md").read_text()
        self.assertEqual(data["inputs_sha256"], digest(assess.COMMITMENT))
        self.assertEqual(set(data["policy_sha256"]), set(assess.MODES))
        for case in rtl_cases.regions():
            auto, explore = (data["cases"][case.name][mode] for mode in assess.MODES)
            with self.subTest(case=case.name):
                if case.name == "blend":
                    for row in (auto, explore):
                        self.assertEqual(row["status"], "fail")
                        self.assertNotEqual(row["process"]["exit"], 0)
                        self.assertIn("direct register bypass", row["error"])
                        self.assertNotIn("placed_fj", row)
                    continue
                for row in (auto, explore):
                    self.assertEqual(row["status"], "pass")
                    self.assertEqual(row["process"]["exit"], 0)
                    self.assertIn("SAT", row["proof"])
                self.assertEqual(len(explore["recipes"]), 6)
                self.assertLessEqual(len(explore["trials"]), 2)
                winner = explore["trials"][explore["winner"]]
                self.assertEqual(winner["graph_sha256"], explore["graph_sha256"])
                self.assertEqual(winner["nominal_fj"], explore["nominal_fj"])
                self.assertEqual(winner["area_um2"], explore["cell_area_um2"])
                self.assertEqual(auto["screen"]["prediction"], "pass")
                self.assertEqual(explore["screen"]["prediction"], "unsupported TX2")
                fields = [case.name, f"{case.widths[0]}/{case.widths[1]}",
                          f"{auto['depth']} → {explore['depth']}",
                          f"{auto['relays']} → {explore['relays']}",
                          f"{auto['cell_area_um2']:,.0f} → {explore['cell_area_um2']:,.0f}",
                          f"{auto['placed_fj']/1000:.2f} → {explore['placed_fj']/1000:.2f}",
                          f"{auto['process']['wall_s']:.1f} → {explore['process']['wall_s']:.1f}"]
                self.assertIn("| " + " | ".join(fields) + " |", report)
        trials = data["cases"]["rotate"]["explore"]["trials"].values()
        self.assertEqual(len({v["graph_sha256"] for v in trials}), 2)
        self.assertEqual(len({v["placement_sha256"] for v in trials}), 1)

    def test_routed_failure_is_final(self):
        def reject(log, cwd, args):
            self.assertIn("--routed", args)
            self.assertIn("--explore", args)
            self.assertNotIn("--manifest", args)
            if "--stop-after" in args:
                self.assertNotIn("--holdout", args)
                policy = Path(args[-1])
                policy.mkdir()
                write(policy / "policy.json", dict(snapshot_sha256="locked", versions={}))
                return dict(exit=0)
            out = Path(args[-1]).parent
            self.assertIn("--holdout", args)
            self.assertEqual(args[args.index("--expect-policy")+1], digest(out / "policy/policy.json"))
            return dict(exit=3)

        lock = dict(snapshot_sha256="locked", candidates={})
        with TemporaryDirectory() as tmp, patch.object(interlock, "prepare", return_value=lock), \
                patch.object(interlock, "verify"), patch.object(interlock, "measure", side_effect=reject) as cmd, \
                patch("builtins.print"):
            folder = Path(tmp)
            self.assertEqual(interlock.launch(folder, folder, folder), 3)
            self.assertEqual(cmd.call_count, 2)
            self.assertEqual(load(folder / "process.json")["exit"], 3)

    def test_check_measured_burst(self):
        case = next(challenge.unseen())
        path = HERE / "evidence" / case.name / "holdout.json"
        data = load(path)
        words = data["source"]["words"]
        vectors = "".join(f"{w:x} {case.expected(w):x}\n" for w in words)
        network = data["annotation"]["spef_sha256"]
        leads = report_interlock.check_burst(case, path, vectors, network)
        self.assertEqual(len(leads), len(words)-1)
        with self.assertRaisesRegex(ValueError, "wrong stimulus"):
            report_interlock.check_burst(case, path, vectors + "0 0\n", network)
        with self.assertRaisesRegex(ValueError, "network"):
            report_interlock.check_burst(case, path, vectors, "modified")
