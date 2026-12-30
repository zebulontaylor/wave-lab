#!/usr/bin/env python3
"""Check a custom wave block, route it and test sensor-selected clock periods on CAE."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from calibrated import BUILD, LAB, PHYSICAL, PYTHON, REPLAY, TRIAL, check_clock_periods, read
from demo import cae

sys.path.insert(0, str(PHYSICAL))
from gate import custom as adapter

EDA = REPLAY.parent


def ss_target(value):
    if value == "auto":
        return value
    period = int(value)
    if period <= 0:
        raise argparse.ArgumentTypeError("use a positive SS target in ps or auto")
    return period


def estimate_ss(table):
    """Seed one repair with the original SS preset or the first grid point above its floors."""
    ss = table["scenarios"]["ss"]
    if ss["point"]:
        return ss["point"]["period_ps"]
    step = table["step_ps"]
    low = max(ss["min_period_ps"], ss["pulse_min_period_ps"], ss["directional_min_period_ps"])
    return ((low + step - 1) // step) * step


def repair_target(args, table):
    """Return the planner's period and extra endpoint margin, both in ps."""
    if args.ss != "auto":
        return args.ss, args.slack or 0
    target = estimate_ss(table)
    if args.strategy == "mixed" and args.slack is None and not table["scenarios"]["ss"]["point"]:
        # Re-routing can move a pulse bound past the next grid point. The
        # mixed solver reserves endpoint slack on both sides of each pulse.
        step = table["step_ps"]
        return target + 2 * step, step
    return target, args.slack or 0


def screen(args, out, top, widths, sensor, plan=None):
    directory = out / ("repaired" if plan else "original")
    directory.mkdir()
    name = f"{out.name}_{directory.name}"
    build, gate = BUILD / "trials" / name, BUILD / "gate" / name
    route = build / "route" / top
    (directory / "trial").symlink_to(build, target_is_directory=True)
    command = [*TRIAL, "--name", name, "--top", top, "--rtl", args.rtl,
               "--bits", *map(str, widths), "0", "--core-um", str(args.core_um)]
    if plan:
        command.extend(["--plan", plan])
    subprocess.run(command, check=True)
    subprocess.run([*PYTHON, EDA / "frontend/check_wave.py", args.manifest, "--mapped",
                    build / top / "mapped.json", "--out", directory / "mapped.json"], check=True)
    (directory / "gate").symlink_to(gate, target_is_directory=True)
    subprocess.run([*PYTHON, PHYSICAL / "gate/trial.py", route, name, "--preflight",
                    "--manifest", args.manifest, "--vectors", args.vectors], check=True)
    table = directory / "table.json"
    with table.open("x") as report:
        run = subprocess.run([*PYTHON, "-m", "calibration.autotune", route, "--gate", gate,
                              "--sensor", sensor / "results.json", "--launch-aware"],
                             cwd=EDA, stdout=report)
    # Exit 1 with a complete rejected table is the one condition that allows repair.
    if run.returncode not in (0, 1) or not table.stat().st_size:
        run.check_returncode()
    data = read(table)
    if data["feasible"] is not (run.returncode == 0):
        raise ValueError(f"Inconsistent calibration status in {table}")
    trial = read(route / "trial.json")
    print(f"{directory.name} area {trial['area_um2']} µm², {trial['delay_cells']} delay cells")
    for tag, row in data["scenarios"].items():
        window = trial["windows"][row["corner"]]
        low, high = window["min_period_ps"], window["max_period_ps"]
        bounds = f"{low}..{high} ps" if high is not None else f"at least {low} ps"
        if high is not None and low > high:
            bounds = f"empty (minimum {low} ps > maximum {high} ps)"
        point = row["point"]
        choice = f"preset {point['period_ps']} ps" if point else f"rejected by {row['rejected_by']}"
        if row["rejected_by"] == "directional_pulse":
            choice += f" (minimum {row['directional_min_period_ps']} ps)"
        print(f"{tag.upper()} static window {bounds}, {choice}")
    if not data["feasible"]:
        print(f"No safe clock table at {table}: {', '.join(data['errors'])}", flush=True)
    return directory, data


def prepare(args, out, top, widths):
    sensor = args.sensor or BUILD / "sensor" / out.name
    (out / "sensor").symlink_to(sensor, target_is_directory=True)
    if not args.sensor:
        subprocess.run([*PYTHON, PHYSICAL / "sensor/build.py", out.name], check=True)
    subprocess.run([*PYTHON, PHYSICAL / "sensor/check.py", sensor / "results.json"], check=True)
    directory, data = screen(args, out, top, widths, sensor)
    if not data["feasible"] and args.ss:
        plan = out / "plan.json"
        target, slack = repair_target(args, data)
        print(f"Trying one {args.strategy} repair at SS {target} ps with {slack} ps margin", flush=True)
        result = subprocess.run([*PYTHON, "-m", "balance", "--build", (directory / "trial").resolve(),
                                 "--top", top, "--strategy", args.strategy, "--ss", str(target),
                                 "--slack", str(slack), "--out", plan], cwd=EDA, capture_output=True)
        if result.stdout:
            (out / "estimate.json").write_bytes(result.stdout)
        if result.stderr:
            (out / "planner.log").write_bytes(result.stderr)
            print(result.stderr.decode(errors="replace"), file=sys.stderr, end="")
        result.check_returncode()
        directory, data = screen(args, out, top, widths, sensor, plan)
    if not data["feasible"]:
        if not args.ss:
            print("Use --ss PS to try a repair or change the RTL and measure again.")
        return None
    check_clock_periods(data, read(PHYSICAL / "clock/results.json"))
    (out / "table.json").symlink_to(directory / "table.json")
    gate = BUILD / "gate" / out.name
    subprocess.run([*PYTHON, PHYSICAL / "closedloop/prepare.py", (directory / "gate").resolve(),
                    sensor / "gate", out / "table.json", gate.name], check=True)
    (out / "gate").symlink_to(gate, target_is_directory=True)
    return gate


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Use Python 3.10+ and Yosys. Routing also needs OpenROAD, sta, SKY130HD and flock. "
        "See the wave-lab README for tool paths, CAE access and optional GPURTL replay. "
        "An infeasible table exits 1 and keeps the reports. Without --ss the script tries only the original layout."))
    parser.add_argument("--rtl", required=True, type=Path, help="SystemVerilog source with one _wave top")
    parser.add_argument("--manifest", required=True, type=Path, help="frontend JSON with clk and whole data ports")
    parser.add_argument("--vectors", required=True, type=Path, help="two port headers and 10,000 hex input/answer pairs")
    parser.add_argument("--sensor", type=Path, help="reuse a sensor build containing results.json and gate/")
    parser.add_argument("--core-um", type=int, default=130, help="square core width in µm (default 130)")
    parser.add_argument("--ss", type=ss_target, metavar="PS|auto",
                        help="if calibration fails, try one repair at this SS target in ps. "
                             "auto uses the original SS preset or rounds the measured floors up to the grid")
    parser.add_argument("--strategy", choices=("greedy", "milp", "mixed"), default="greedy",
                        help="default greedy. milp needs NumPy and SciPy 1.9+, mixed needs OR-Tools CP-SAT")
    parser.add_argument("--slack", type=int, help="extra planning margin in ps. With --ss auto --strategy mixed "
                        "and no SS preset, the default reserves one grid step and raises the target by "
                        "two steps for pulse checks. Otherwise the default is zero.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-only", action="store_true", help="validate RTL structure and vectors without routing")
    mode.add_argument("--prepare-only", action="store_true", help="stop before CAE")
    mode.add_argument("--replay", choices=("cpu", "cuda"), help="compare CPU or CPU and CUDA traces with VCS")
    args = parser.parse_args()
    if (args.slack is not None and args.slack < 0) or args.core_um <= 0:
        parser.error("use positive --core-um and nonnegative --slack")
    if args.slack and not args.ss:
        parser.error("--slack requires --ss")
    try:
        spec, report = adapter.validate_inputs([args.rtl], args.manifest, args.vectors)
        top = report["top"]
        widths = adapter.widths(spec)
        print(f"Checked {top} structure and vector format, {widths[0]} inputs and {widths[1]} outputs")
        if args.check_only:
            return 0
        if not os.environ.get("SKY130HD"):
            parser.error("set SKY130HD to OpenROAD/test/sky130hd")
        if args.sensor:
            args.sensor = args.sensor.resolve(strict=True)
        (LAB / "build").mkdir(exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="custom_", dir=LAB / "build"))
        print(f"Saving results in {out}", flush=True)
        (out / "frontend.json").write_text(json.dumps(report, indent=2) + "\n")
        gate = prepare(args, out, top, widths)
        if not gate:
            return 1
        print(f"Prepared ./scripts/cae.sh wave-closedloop {gate.name}", flush=True)
        if not args.prepare_only:
            logs = cae(out, "wave-closedloop", gate.name)
            if args.replay:
                subprocess.run(["make", "-C", REPLAY, args.replay], check=True)
                subprocess.run([*PYTHON, REPLAY / "continuous.py", "--closed-loop", "--apertures",
                                "--trial", gate, "--logs", logs, "--output", out / "continuous.json",
                                *(["--cuda"] if args.replay == "cuda" else [])], check=True)
    except subprocess.CalledProcessError as error:
        print(error, file=sys.stderr)
        return error.returncode if error.returncode > 0 else 128 - error.returncode
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    sys.exit(main())
