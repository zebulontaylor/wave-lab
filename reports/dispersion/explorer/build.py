"""Package the saved timing bounds into one offline HTML file."""

import argparse
from base64 import b64encode
import csv
import gzip
import json
from math import isclose
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
REPORT = HERE.parent
OUTPUT = REPORT.parents[1] / "build/dispersion.html"
sys.path.insert(0, str(REPORT))
from matched import analyze as measured
PULSE_CASES = ("full", "logic", "cut", "cut_logic", "original", "off", "fanout2", "cut_off",
               "cut10", "cut10_logic", "shuffled")


def band(low, high, width, tolerance=1e-8):
    """Keep the exported width even when subtraction loses precision."""
    if width < 0 or not isclose(high - low, width, abs_tol=tolerance):
        raise ValueError(f"Invalid band [{low}, {high}] with width {width}")
    return {"lo": low, "hi": high, "width": width}


def pulsed(folder):
    """Keep complete levels only, including a second sample at each register cut."""
    report = json.loads((folder / "results.json").read_text())
    answers = report["answers"]
    cases = {}
    for name in PULSE_CASES:
        if name not in report["runs"]:
            continue
        run = report["runs"][name]
        cases[name] = {
            "read": run["read_ps"], "stored": run["stored"], "passed": run["passed"],
            "active": run["assisted"], "points": [], "xor": {},
            "bank_errors": run.get("register", {}).get("errors", []),
            "storage_error": run.get("storage_error"),
        }
    if not cases:
        raise ValueError(f"No supported dot-product schedules in {folder}")
    with (folder / "levels.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            name = row["case"]
            if name not in PULSE_CASES:
                continue
            if name not in cases:
                raise ValueError(f"Missing run summary for {name}")
            case = cases[name]
            depth = int(row["level"])
            # Record the bank even when an earlier pulse failure leaves no valid relaunch.
            if row["kind"] == "relaunch":
                if "cut" in case or not 0 < depth < 15:
                    raise ValueError(f"Unexpected relaunch in {name}")
                case["cut"] = {"level": depth, "pins": int(row["pins"])}
            if "failure" in case:
                continue
            if row["kind"] == "relaunch" and len(case["points"]) != depth + 1:
                raise ValueError(f"Missing incoming pulses in {name}")
            if row["kind"] != "relaunch" and len(case["points"]) != depth:
                raise ValueError(f"Missing level in {name}")
            bank_failed = row["kind"] == "relaunch" and case["bank_errors"]
            if row["complete"] != "True" or bank_failed:
                case["failure"] = {
                    "level": depth, "kind": row["kind"],
                    "missing": int(row["missing"]), "runt": int(row["runt"]),
                    "bad": int(row["events"]) - int(row["valid"]),
                }
                continue
            point = {
                "arrival": band(*(float(row[k]) for k in ("early_ps", "late_ps", "span_ps"))),
                "widest": float(row["max_word_ps"]),
            }
            if row["kind"] == "relaunch":
                case["restart"] = point
            else:
                case["points"].append(point)
    with (folder / "xor.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            if row["case"] not in cases:
                continue
            cases[row["case"]]["xor"][row["launch"]] = {
                "skew": float(row["skew_ps"]) if row["skew_ps"] else None,
                "overlap": float(row["overlap_ps"]) if row["overlap_ps"] else None,
                "peak": float(row["peak_v"]), "status": row["output"],
            }
    for name, case in cases.items():
        if set(case["xor"]) != {str(i) for i in range(len(answers))} or len(case["stored"]) != len(answers):
            raise ValueError(f"Missing word in {name}")
        run = report["runs"][name]
        if ("register" in run) != ("cut" in case):
            raise ValueError(f"Missing register evidence for {name}")
        expected = run["first_bad_level"]
        failure = case.get("failure", {})
        # A bank can fail its storage checks before any pulse fails.
        bank_first = failure.get("kind") == "relaunch" and case["bank_errors"]
        if expected != failure.get("level") and not (
                bank_first and (expected is None or expected > failure["level"])):
            raise ValueError(f"First failure differs in {name}")
        if not failure and len(case["points"]) != 16:
            raise ValueError(f"Incomplete pulse data in {name}")
        if run["passed"] and (failure or case["bank_errors"] or case["storage_error"]
                              or case["stored"] != answers):
            raise ValueError(f"Conflicting pass status in {name}")
    return {"period": report["period_ps"], "answers": answers, "cases": cases,
            "missing": [name for name in PULSE_CASES if name not in cases]}


def replay():
    """Pool launch offsets without confusing a paired shift with overall spread."""
    folder = REPORT / "tree_replay"
    report = json.loads((folder / "summary.json").read_text())
    words = report["streams"]["holdout"]["words"]
    runs = {}
    for name, trials in report["runs"]["holdout"].items():
        design = report["designs"][name]
        runs[name] = {
            "active": len(design["fast_ids"]),
            "failed": [trial["invalid_words"] for trial in trials],
            "clipped": [trial["clipped_words"] for trial in trials],
            "points": [],
        }
        if design["cut"]:
            # Replay starts all 21 transmitters together after the capture edge.
            runs[name]["cut"] = {"level": design["cut"]}
            at = (report["period_ps"] * design["capture_cycles"] / 2
                  + report["tx_rise_ps"] + design["relaunch_shift_ps"])
            runs[name]["restart"] = {"arrival": band(at, at, 0), "pooled": band(at, at, 0), "shift": 0}
    groups = {}
    with (folder / "levels.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            if row["split"] != "holdout":
                continue
            key = (row["design"], int(row["level"]))
            groups.setdefault(key, {})[int(row["offset_ps"])] = row
    for (name, level), group in sorted(groups.items()):
        series = runs[name]["points"]
        if level != len(series) or sorted(group) != report["offsets_ps"]:
            raise ValueError(f"Missing launch offsets in {name}, level {level}")
        nominal = group[0]
        if int(nominal["words"]) != words:
            raise ValueError(f"Different holdout count in {name}")
        series.append({
            # Three separate values are rounded to six decimal places.
            "arrival": band(*(float(nominal[k]) for k in ("arrival_min_ps", "arrival_max_ps", "span_ps")),
                            tolerance=1.5e-6),
            "pooled": band(min(float(r["arrival_min_ps"]) for r in group.values()),
                           max(float(r["arrival_max_ps"]) for r in group.values()),
                           float(nominal["pooled_span_ps"]), tolerance=1.5e-6),
            "shift": float(nominal["shift_abs_max_ps"]),
        })
    return {"words": words, "runs": runs, "offsets": report["offsets_ps"]}


def words():
    """Keep every D transition in launch order, including edges on unchanged pins."""
    vectors = measured.stream()
    designs = {}
    for case in measured.load(measured.HERE):
        if case["corner"] != "tt" or case["period_ps"] != measured.MATCHED_PS:
            continue
        name = case["design"]
        if name in designs or not case["report"]["passed"]:
            raise ValueError(f"Duplicate or failed matched case {name}")
        # Reconstruct the original stimulus and pin logs before packing their offsets.
        sums = measured.measured(case, vectors)
        packed = bytearray()
        for launch in range(1, len(sums)):
            mask = sums[launch - 1] ^ sums[launch]
            for bit, pin in enumerate(case["transitions"]):
                events = pin[launch]
                if len(events) % 2 != (mask >> bit) & 1:
                    raise ValueError(f"Wrong edge count for {name}, launch {launch}, bit {bit}")
                # Each interval stores one count byte followed by 24-bit offsets in fs.
                packed.append(len(events))
                for time in events:
                    packed.extend(time.to_bytes(3, "little"))
        designs[name] = b64encode(gzip.compress(packed, mtime=0)).decode("ascii")
    if len(designs) != 9:
        raise ValueError("Expected nine TT layouts at the matched period")
    return {"sums": [total for _, total in vectors], "designs": designs, "period": measured.MATCHED_PS}


def forks():
    """Keep numeric samples and route IDs. The sweep stores full paths separately."""
    modes = {"fixed": [], "early": []}
    seen = set()
    with (REPORT / "saturation/sweep.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            mode = row["mode"]
            a, b = int(row["d493_ps"]), int(row["d492_ps"])
            key = (mode, a, b)
            if key in seen:
                raise ValueError(f"Duplicate fork setting {key}")
            seen.add(key)
            sample = [a, b]
            for bit in ("b8", "b9"):
                lo, hi = int(row[f"{bit}_early_ps"]), int(row[f"{bit}_late_ps"])
                band(lo, hi, int(row[f"{bit}_span_ps"]))
                sample.extend((lo, hi))
                for sense in ("early", "late"):
                    via = row[f"{bit}_{sense}_via"]
                    sample.append(0 if via == "other" else int(via))
            floor = int(row["internal_floor_ps"])
            if floor != int(row["limiting_late_ps"]) - int(row["limiting_early_ps"]) + 40:
                raise ValueError(f"Unexpected internal floor at {key}")
            pin = int(row["limiting_pin"].split("_")[1])
            sample.extend((floor, pin, int(row["fork493_span_ps"]), int(row["fork492_span_ps"])))
            modes[mode].append(sample)
    for rows in modes.values():
        rows.sort()
        if not rows or rows[0][:2] != [0, 0]:
            raise ValueError("Missing fork sweep baseline")
    return modes


def dot():
    """Read static pin envelopes in launch time, retaining local logic depth."""
    folder = REPORT / "tree_sta"
    layouts = {}
    with (folder / "layouts.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            layouts[row["design"]] = {
                "period": int(row["period_ps"]),
                "legal": row["legal"].lower() == "true",
                "levels": [],
                "bits": {},
            }
    with (folder / "windows.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            if row["corner"] == "tt":
                layouts[row["design"]]["window"] = [
                    int(row["min_period_ps"]), int(row["max_period_ps"]) if row["max_period_ps"] else None
                ]
    with (folder / "levels.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            layout = layouts[row["design"]]
            if row["point"] == "output_Q" and not layout["legal"]:
                continue
            layout["levels"].append({
                "point": row["point"], "stage": int(row["stage"]), "depth": int(row["depth"]),
                "arrival": band(*(float(row[k]) for k in ("early_ps", "late_ps", "span_ps"))),
                "widest": float(row["max_pin_span_ps"]), "pins": int(row["pins"]),
            })
    with (folder / "bits.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            layouts[row["design"]]["bits"][row["bit"]] = {
                "setup": int(row["setup_slack_ps"]), "hold": int(row["hold_slack_ps"]),
                "early": int(row["earliest_capture_ps"]), "late": int(row["latest_capture_ps"]),
            }
    for name, row in layouts.items():
        if set(row["bits"]) != {str(i) for i in range(10)}:
            raise ValueError(f"Missing output bit in {name}")
        lo, hi = row["window"]
        if row["legal"] != (row["period"] >= lo and (hi is None or row["period"] <= hi)):
            raise ValueError(f"Unexpected clock status in {name}")
    return layouts


def adder():
    """Match the two transmitter settings by signal and launch."""
    levels = {fast: [[] for _ in range(6)] for fast in ("off", "on")}
    with (REPORT / "arithmetic/macro.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            levels[row["fast"]][int(row["level"])].append(row)
    result = {}
    for first in (0, 1):
        result[first] = {}
        for fast, groups in levels.items():
            series = []
            for group in groups:
                rows = [r for r in group if int(r["launch"]) >= first]
                values = [float(r[key]) for r in rows for key in ("early_ps", "late_ps")]
                low, high = min(values), max(values)
                largest = max(rows, key=lambda r: abs(float(r["shift_ps"])))
                series.append({
                    "arrival": band(low, high, high - low),
                    "shift": abs(float(largest["shift_ps"])),
                    "signal": largest["signal"],
                    "launch": int(largest["launch"]),
                })
            result[first][fast] = series
    return result


def chain():
    """Summarize the nine launch offsets, stopping at the first failed reset."""
    runs = {f"{corner}_{mode}" for corner in ("tt", "ff", "ss") for mode in ("ground", "every")}
    runs.update(("tt_every2", "tt_every4", "tt_stale", "ff_tracked", "ss_tracked"))
    trials = {name: [{} for _ in range(25)] for name in sorted(runs)}
    schedules = {}
    for source in ("chain", "tracking"):
        with (REPORT / source / "events.csv").open(newline="") as file:
            for row in csv.DictReader(file):
                name = row["run"]
                if name not in trials:
                    continue
                depth = int(row["depth"])
                launch = int(row["launch"])
                schedule = schedules.setdefault(name, {"step": float(row["hop_ps"])})
                if row["reset_margin_ps"] and float(row["reset_margin_ps"]) <= 0:
                    first = schedule.get("failure", [25, 0])
                    schedule["failure"] = min(first, [depth, launch])
                if row["role"] == "trial":
                    trials[name][depth][float(row["offset_ps"])] = float(row["latency_ps"])
    for name, stages in trials.items():
        schedule = schedules[name]
        schedule["series"] = []
        for depth, offsets in enumerate(stages):
            if sorted(offsets) != list(range(-80, 81, 20)):
                raise ValueError(f"Missing trial offsets in {name}, stage {depth}")
            if depth >= schedule.get("failure", [25])[0]:
                continue
            low, high = min(offsets.values()), max(offsets.values())
            schedule["series"].append({"arrival": band(low, high, high - low)})
    return schedules


def bounds():
    checks = json.loads((REPORT / "bounds/checks.json").read_text())
    corners = {
        corner: {"hop": row["hop_ps"], "slow": row["ground_delay_ps"], "cases": {}}
        for corner, row in checks["corners"].items()
    }
    with (REPORT / "bounds/series.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            corner = corners[row["corner"]]
            case = corner["cases"].setdefault(row["error_pct"], {})
            series = case.setdefault(row["model"], [])
            if int(row["stage"]) != len(series):
                raise ValueError(f"Unexpected stage in {row}")
            series.append({
                frame: band(*(float(row[f"{frame}_{key}_ps"]) for key in ("lo", "hi", "span")))
                for frame in ("arrival", "phase")
            })
    for name, corner in corners.items():
        for error, case in corner["cases"].items():
            status = checks["corners"][name]["error_pct"][error]["status"]
            if (status != "certified" or set(case) != {"surf", "flat_s", "flat_f"}
                    or any(len(series) != 37 for series in case.values())):
                raise ValueError(f"Incomplete bounds for {name} at {error}%")
    return corners


def sparse():
    data = json.loads((REPORT / "sparse/results.json").read_text())
    if data["trace_columns"] != ["stage", "lo_ps", "hi_ps", "width_ps"]:
        raise ValueError("Unexpected sparse trace columns")
    strides = data["corners"]["tt"]["strides"]
    for stride in strides.values():
        for error in ("e0", "e2"):
            case = stride[error]
            # Only the first 97 samples cover consecutive gates for every stride.
            trace = case.pop("trace")[:97]
            if [row[0] for row in trace] != list(range(97)):
                raise ValueError("Missing TT stage in the sparse trace")
            case["series"] = [{"phase": band(*row[1:])} for row in trace]
    return strides


def routed():
    corners = {}
    with (REPORT / "routed/envelopes.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            name = row["corner"][:2]
            corner = corners.setdefault(name, {"condition": row["corner"], "layouts": {}})
            periods = corner["layouts"].setdefault(row["design"], {})
            pins = periods.setdefault(row["period_ps"], {})
            pins[row["point"]] = {
                "arrival": band(*(int(row[k]) for k in ("early_ps", "late_ps", "span_ps"))),
                "widest": int(row["max_pin_span_ps"]),
                "pins": int(row["pins"]),
            }
    return corners


def render(dot_dir):
    data = {
        "pulse": pulsed(dot_dir), "replay": replay(),
        "words": words(),
        "fork": forks(),
        "dot": dot(), "adder": adder(), "chain": chain(),
        "bounds": bounds(), "sparse": sparse(), "routed": routed(),
    }
    template = (HERE / "explorer.html").read_text()
    script = (HERE / "explorer.js").read_text()
    word_script = (HERE / "words.js").read_text()
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False)
    return template.replace("/* SCRIPT */", script).replace("/* WORDS */", word_script).replace("/* DATA */", payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dot-dir", type=Path, default=REPORT / "dot",
                        help="read a preview of the pulsed dot product from this directory")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="write the HTML here")
    parser.add_argument("--check", action="store_true", help="compare with the existing HTML")
    args = parser.parse_args()
    html = render(args.dot_dir)
    if args.check:
        if not args.output.exists() or args.output.read_bytes() != html.encode():
            parser.error(f"Rebuild {args.output} by running this script without --check")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(html)
    print(args.output)


if __name__ == "__main__":
    main()
