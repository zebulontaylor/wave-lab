"""Recheck the reported limits directly from every retained timing row."""

from copy import deepcopy
from shlex import split
import math
import unittest

from gate_run import verify
from replay import HERE, WORKSPACE, audit, digest, inputs, read, route_commands


class ArithmeticTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results, cls.data = audit(HERE)

    def test_period_bounds_and_limiting_slacks(self):
        for row in self.results["scenarios"]:
            for role, cycles in (("pipe", 1), ("wave", 2)):
                label = row[role]
                with self.subTest(layout=label, corner=row["corner"], reference=row["pipe"]):
                    self.check_layout(row, role, cycles, label)

    def check_layout(self, row, role, cycles, label):
        meta = self.results["layouts"][label]
        data = self.data[label]
        u = data["uncertainty_ps"]
        period = row["baseline_ps"]
        at = period * cycles
        pulse_min = 1
        slack = {"setup": {}, "hold": {}, "internal": {}}
        for c in data["corners"]:
            name = c["name"]
            if row["corner"] not in ("all", name):
                continue
            pulse = meta["corners"][name]["pulse"]
            self.assertAlmostEqual(pulse["actual_ps"] - pulse["required_ps"],
                                   pulse["slack_ps"], delta=0.05)
            bound = math.ceil(10_000 - 2 * (pulse["slack_ps"] - u))
            self.assertEqual(bound, pulse["min_period_ps"])
            pulse_min = max(pulse_min, bound)
            for p in c["endpoints"]:
                pin = name, p["name"]
                slack["setup"][pin] = at - p["late_ps"] - p["setup_ps"] - u
                slack["hold"][pin] = period + p["early_ps"] - p["hold_ps"] - u - at
            for p in c.get("internal", []):
                slack["internal"][name, p["name"]] = (
                    period + p["early_ps"] - p["late_ps"] - p["guard_ps"] - u)

        for kind, values in slack.items():
            if values:
                reported = row[role + "_checks"][kind]
                self.assertEqual(values[reported["corner"], reported["node"]], min(values.values()))
                self.assertEqual(reported["slack_ps"], min(values.values()))
        # Move T until a constraint first binds. One ps of T buys two ps
        # of setup for the wave but costs one ps of hold.
        setup = min(slack["setup"].values())
        hold = min(slack["hold"].values())
        if cycles == 1:
            self.assertGreaterEqual(hold, 0)
            self.assertEqual(period, max(pulse_min, period - setup))
        else:
            internal = min(slack["internal"].values())
            data_min = period - min(setup // 2, internal)
            self.assertEqual(row["data_min_ps"], data_min)
            self.assertEqual(row["lower_ps"], max(pulse_min, data_min))
            self.assertEqual(row["upper_ps"], period + hold)
            self.assertEqual(row["any_phase_floor_ps"],
                             max(pulse_min, period - min(setup + hold, internal)))

    def test_rebuild_inputs(self):
        layouts = self.results["layouts"]
        commands = list(route_commands(layouts))
        self.assertEqual(len(commands), len(layouts))
        for cmd, layout in zip(commands, layouts.values()):
            args = split(cmd)
            self.assertEqual(args[args.index("--name") + 1], layout["trial"])
            self.assertEqual(args[args.index("--top") + 1], layout["top"])
            paths = [WORKSPACE / "wave-physical" / arg for arg in args if arg.endswith(".sv")]
            hashes = layout["sha256"]
            self.assertEqual({p.name: digest(p) for p in paths},
                             {k: h for k, h in hashes.items() if k.endswith(".sv")})
            if layout["delay_cells"]:
                path = WORKSPACE / "wave-physical" / args[args.index("--plan") + 1]
                self.assertEqual(digest(path), hashes["plan.json"])

    def test_stale_inputs(self):
        for key in ("timing.json", "small_hd.sv", "plan.json"):
            with self.subTest(file=key):
                layouts = deepcopy(self.results["layouts"])
                layouts["hd25"]["sha256"][key] = "0" * 64
                with self.assertRaisesRegex(ValueError, "changed (timing|RTL|plan)"):
                    inputs(HERE, layouts)

    def test_gate_summaries(self):
        trials = {"b1", "b2", "csa4", "csa5", "hd_raw", "hd25", "hdall50", "hd25cbm", "parity_edges",
                  "dot4_unbalanced", "csa2", "csa2_wrong", "hdall50_trace", "csa2_3050", "tiled2", "tiled2_gate"}
        failures = {
            ("dot4_unbalanced", "tt_3963"): 0,
            ("csa2_wrong", "tt_9000"): 0,
            ("hdall50", "ss_3900"): 198,
            ("hdall50_trace", "ss_3900"): 198,
            ("parity_edges", "tt_773"): 2967,
            ("parity_edges", "ff_490"): 2967,
            ("parity_edges", "ss_3514"): 644,
        }
        saved = {p.stem for p in (HERE / "gates").glob("*.json")}
        self.assertFalse(trials - saved)
        for trial in sorted(saved):
            run = read(HERE / "gates" / (trial + ".json"))
            name = run["layout"]
            with self.subTest(trial=trial):
                verify(run, self.results["layouts"][name], self.data[name])
                self.assertEqual(run["skipped"], [["tt", 2000, 1]] if trial == "hdall50" else [])
                for key, case in run["cases"].items():
                    if (trial, key) == ("tiled2", "ff_2300"):
                        self.assertFalse(case["passed"])
                        self.assertIsNone(case["launch"])
                        self.assertIn("SDF warnings", case["errors"][0])
                        continue
                    bad = failures.pop((trial, key), None)
                    self.assertEqual(case["passed"], bad is None)
                    if bad is not None:
                        self.assertEqual(case["first_bad_launch"]["index"], bad)
                    if case["expected_latency"] != 2:
                        continue
                    tag, period = key.split("_")
                    row = next(r for r in self.results["scenarios"]
                               if r["wave"] == name and r["corner"].startswith(tag + "_"))
                    inside = row["lower_ps"] <= int(period) <= row["upper_ps"]
                    # hdall50 fails inside. The three upper parity probes pass outside.
                    if trial == "parity_edges":
                        self.assertIsNotNone(case["launch"])
                        self.assertLessEqual(row["lower_ps"] - 1, int(period))
                        self.assertLessEqual(int(period), row["upper_ps"] + 1)
                    else:
                        self.assertEqual(inside, bad is None or name == "hdall50")
        self.assertFalse(failures)

    def test_stale_gate_summary(self):
        run = read(HERE / "gates/b1.json")
        run["cases"]["tt_3600"]["pins"]["_552_/D"]["changes"] += 1
        with self.assertRaisesRegex(ValueError, "stale pin summary"):
            verify(run, self.results["layouts"]["b1"], self.data["b1"])
