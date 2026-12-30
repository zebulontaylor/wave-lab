#!/usr/bin/env python3
"""Balance the carry-save dot product and check its routed receiver traces."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from compare import BUILD, LAB, WORKSPACE, compare, load_top, read, verify_file
from timing.window import solve

sys.path.insert(0, str(LAB / "reports/arithmetic"))
import gate_run
from replay import CORNERS, HERE, audit, check

ARRAY = WORKSPACE / "wave-array"
REPLAY = WORKSPACE / "wave-eda/replay"
TOP = "dot4csa_wave"
# The same TT receiver sees the newer word when the launch period grows to 9 ns.
POINTS = (("tt", 3000, 2), ("ff", 2000, 2), ("tt", 9000, 1))
PYTHON = (sys.executable, "-B")
TRIAL = (*PYTHON, BUILD.parent / "scripts/trial.py", "--top", TOP,
         "--rtl", ARRAY / "rtl/dot4csa.sv", "--bits", "32", "10", "0")


def prerequisites(hashes, regenerate):
    if regenerate:
        try:
            import scipy.optimize
        except ImportError as error:
            raise ValueError("Install SciPy 1.9+ for --regenerate") from error
        check(hasattr(scipy.optimize, "milp"), "Install SciPy 1.9+ for --regenerate")
    tools = ["yosys", "sta", os.getenv("OPENROAD") or "openroad", "ssh", "flock",
             "make", os.getenv("NVCC", "nvcc")]
    missing = [name for name in tools if not shutil.which(name)]
    check(not missing, f"Missing executables: {', '.join(missing)}")
    check(os.getenv("SKY130HD"), "Set SKY130HD to OpenROAD/test/sky130hd")
    pdk = Path(os.environ["SKY130HD"]).resolve()
    check((pdk / "sky130hd.vars").is_file(), f"Missing {pdk}/sky130hd.vars")
    for corner in CORNERS:
        verify_file(pdk / f"sky130_fd_sc_hd__{corner}.lib", hashes)


def timing_report(pipe, wave, baseline, layout):
    scenarios = [compare(pipe, wave, c, baseline, layout) for c in (*CORNERS, "all")]
    points = {}
    for tag, period, latency in POINTS:
        corner, = (c for c in wave["corners"] if c["name"].startswith(tag + "_"))
        pulse = layout["corners"][corner["name"]]["pulse"]["min_period_ps"]
        result = solve(dict(wave, corners=[corner]), latency, period_ps=period)
        key = f"{tag}_{period}"
        check(type(pulse) is int and 0 < pulse <= period, f"{key}: invalid clock pulse margin")
        check(result["feasible"], f"{key}: failed {result['worst_check']} at latency {latency}")
        points[key] = dict(result, pulse_period_margin_ps=period - pulse)
    return dict(pipe=baseline, wave=layout, scenarios=scenarios, points=points)


def check_gate(report, wave, run):
    gate_run.verify(run, report["wave"], wave)
    check(run["cases"].keys() == report["points"].keys(), "Unexpected set of gate cases")
    for key, result in report["points"].items():
        case = run["cases"][key]
        check(case["passed"] and case["expected_latency"] == result["cycles"],
              f"{key}: failed gate check or wrong latency")


def check_replay(run, replay):
    """Bind the replay summary to the exact traces checked by the gate bench."""
    cases = replay["cases"]
    check(replay["passed"] and cases.keys() == run["cases"].keys() | {"pulse", "delay"},
          "Failed or incomplete replay")
    for backend in ("cpu", "cuda"):
        check(replay["overflow_test"][backend]["overflow_detected"], f"{backend}: missed overflow")
    for key, row in cases.items():
        cpu, gpu = row["cpu"], row["cuda"]
        check(row["passed"] and row["checked_vcs"] and row["sample_errors"] == row["trace_errors"] == 0
              and cpu["overflow"] == gpu["overflow"] == 0
              and cpu["transitions"] == gpu["transitions"] and cpu["cancellations"] == gpu["cancellations"],
              f"{key}: CPU/CUDA replay failed or missing VCS comparison")
    for key, gate in run["cases"].items():
        row = cases[key]
        pins = gate["pins"]
        evidence = run["evidence"]
        traces = {pin: evidence[f"{key}_bit{p['bit']}_events.log"] for pin, p in pins.items()}
        check(row["trace_sha256"] == traces and row["sdf_sha256"] == gate["annotation"]["sdf_sha256"]
              and row["stimulus_sha256"] == evidence[f"{key}_stimulus.log"],
              f"{key}: replay used different inputs or traces")
        check(row["words"] == gate["words"] and row["latency"] == gate["expected_latency"]
              and row["period_ps"] == int(key.split("_")[1]) and row["top"] == gate["top"]
              and row["seed"] == gate["seed"] and row["alternate"]["latency"] == 3 - row["latency"]
              and row["alternate"]["mismatches"] == gate["launch"]["other_epoch_mismatches"]
              and all(row[k] == sum(p[k] for p in pins.values()) for k in ("changes", "captures")),
              f"{key}: replay disagrees with gate summary")


def show(report, run):
    print("Pre-filler area (um^2):", report["pipe"]["routed_area_um2"], "registered,",
          report["wave"]["routed_area_um2"], "wave including", report["wave"]["delay_cells"],
          "delay cells")
    print("Corner          Registered min    Two-cycle range including clock pulses (ps)")
    for row in report["scenarios"]:
        p = row["pulse"]
        print(f"{row['corner']:<16}{p['baseline_ps']:>8}          "
              f"{p['lower_ps']}..{p['upper_ps']}  {'open' if p['feasible'] else 'empty'}")
    for key, case in run["cases"].items():
        print(f"{key}: {case['words']} launches matched n - {case['expected_latency']}")
    print("CPU and CUDA replay summaries match CAE VCS.")


def cae(out, project, *args):
    print(f"Running {project} on CAE", flush=True)
    process = subprocess.run([LAB / "scripts/cae.sh", project, *args],
                             stdout=subprocess.PIPE, text=True)
    print(process.stdout, end="", flush=True)
    process.check_returncode()
    prefix = "Local results in "
    folder, = (Path(line.removeprefix(prefix)) for line in process.stdout.splitlines()
               if line.startswith(prefix))
    (out / project).symlink_to(folder, target_is_directory=True)
    return folder


def regenerate_plan(out):
    """Estimate branch delays from an independent, unmodified route."""
    base = BUILD / "trials" / (out.name + "_base")
    subprocess.run([*TRIAL, "--name", base.name], check=True)
    (out / "base").symlink_to(base, target_is_directory=True)
    plan = out / "plan.json"
    with (out / "estimate.json").open("x") as estimate:
        subprocess.run([*PYTHON, "-m", "balance", "--build", base, "--top", TOP,
                        "--tt", "3000", "--slack", "110", "--depth", "6", "--out", plan],
                       cwd=REPLAY.parent, stdout=estimate, check=True)
    return plan


def fresh(layouts, data, regenerate):
    saved = layouts["csa2"]
    prerequisites(saved["sha256"], regenerate)
    (LAB / "build").mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="demo_", dir=LAB / "build"))
    name = out.name
    build = BUILD / "trials" / name
    route = build / "route" / TOP
    gate = BUILD / "gate" / name
    check(not build.exists() and not gate.exists(), f"Trial already exists: {name}")
    print(f"Demo results in {out}", flush=True)
    subprocess.run(["make", "-C", REPLAY, "cuda"], check=True)
    subprocess.run(["yosys", "-ql", out / "formal.log", "formal/dot4csa.ys"],
                   cwd=ARRAY, check=True)
    plan = regenerate_plan(out) if regenerate else HERE / "plans/csa2.json"
    subprocess.run([*TRIAL, "--name", name, "--plan", plan], check=True)
    (out / "physical").symlink_to(build, target_is_directory=True)
    wave, layout = load_top("dot4csa", "wave", True, build)
    trial = read(route / "trial.json")
    verify_file(ARRAY / "rtl/dot4csa.sv", saved["sha256"])
    check(read(build / TOP / "plan.json") == read(plan), "Trial used a different repair")
    if regenerate:
        with (out / "measured.json").open("x") as measured:
            subprocess.run([*PYTHON, "-m", "balance", "--build", (out / "base").resolve(),
                            "--top", TOP, "--tt", "3000", "--ff", "2000", "--plan", plan,
                            "--trial", build], cwd=REPLAY.parent, stdout=measured, check=True)
    else:
        check(trial["sha256"]["mapped.v"] == saved["sha256"]["mapped.v"], "Mapping changed")
        verify_file(build / TOP / "plan.json", saved["sha256"])
    layout["delay_cells"] = trial["delay_cells"]
    report = timing_report(data["cut"], wave, layouts["cut"], layout)
    (out / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    subprocess.run([*PYTHON, BUILD.parent / "gate/trial.py", route, name,
                    *(f"{tag}:{period}:{k}" for tag, period, k in POINTS)], check=True)
    (out / "gate").symlink_to(gate, target_is_directory=True)
    fixtures = cae(out, "wave-fixtures")
    logs = cae(out, "wave-gate", name)
    run = gate_run.collect(name, logs)
    check_gate(report, wave, run)
    subprocess.run([*PYTHON, REPLAY / "continuous.py", "--logs", logs, "--fixture-logs", fixtures,
                    "--trial", gate, "--cuda", "--output", out / "continuous.json"], check=True)
    subprocess.run([*PYTHON, LAB / "traceview/render.py", logs, "-o", out / "traceview.html"],
                   check=True)
    check_replay(run, read(out / "continuous.json"))
    show(report, run)
    print(f"Results in {out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="verify the saved timing, gate and replay summaries offline")
    mode.add_argument("--regenerate", action="store_true",
                      help="route the unmodified kernel and generate the repair using SciPy")
    args = parser.parse_args()
    try:
        results, data = audit(HERE)
        layouts = results["layouts"]
        if args.check:
            report = timing_report(data["cut"], data["csa2"], layouts["cut"], layouts["csa2"])
            run = read(HERE / "gates/csa2.json")
            check_gate(report, data["csa2"], run)
            check_replay(run, read(REPLAY / "results/csa2.json"))
            show(report, run)
        else:
            fresh(layouts, data, args.regenerate)
    except subprocess.CalledProcessError as error:
        print(error, file=sys.stderr)
        return error.returncode if error.returncode > 0 else 128 - error.returncode
    except (OSError, KeyError, ValueError, TypeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    sys.exit(main())
