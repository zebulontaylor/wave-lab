"""Screen a routed compact tile, then archive and recheck the chosen CAE run."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
CAL = HERE.parents[1]
sys.path.insert(0, str(CAL))
from audit import (ARITHMETIC, BUILD, PHYSICAL, SENSOR, audit_layout, autotune, check,
                   check_clock_periods, check_control, digest, measured, read)
from calibration import aperture, ocv
from variation import bounds
import capture

EDA = PHYSICAL.parent / "wave-eda"
# The arithmetic archive's replay.py shares a name with wave-eda/replay.
sys.path.insert(0, str(EDA / "replay"))
from cases import _words
from gate.check import reference as tile_value

TOP = "tiledcompact_wave"
CONTROL = "tile_cm3100"
TAGS = ("tt", "ff", "ss")
PPM = 50000
CLOCK = dict(jitter_ps=5, drift_ppm=1000, skew_ps=20)
REPORTS = ("manifest.json", "directional.json", "bounds.json",
           "launch_inputs.json", "validation.json")


def reference():
    return read(CAL / CONTROL / "ocv/table.json")


def periods():
    ref = reference()
    return {tag: ref["scenarios"][tag]["point"]["period_ps"] for tag in TAGS}


def check_workload(run):
    """Regenerate every stimulus log, including its per-layout drive times."""
    manifest = run["manifest"]
    seed = read(CAL / CONTROL / "manifest.json")["seed"]
    check(manifest["seed"] == seed and manifest["top"] == TOP and manifest["words"] == 10000,
          "changed benchmark")
    vectors = [(w, tile_value(TOP, w)) for w in _words(TOP, 64, 10000, int(seed, 16))]
    for tag in TAGS:
        case = run["cases"][tag]
        cal = case["calibration"]
        capture = case["pins"][manifest["captures"][0] + "/D"]
        first = cal["first_source_fs"] + capture["insertion_fs"]
        period = cal["period_ps"] * 1000
        log = sha256()
        for i, (word, value) in enumerate(vectors):
            time = 1000 if i == 0 else first + (i - 1) * period + period // 2
            log.update(f"W {time} {i} {word:016x} {value:010x}\n".encode())
        check(log.hexdigest() == run["evidence"][tag + "_stimulus.log"],
              f"{tag}: stimulus differs from the reference workload")


def input_limits(inputs, manifest, table):
    """Allow each D wire to move against the local clock, with signed checks fixed."""
    hashes = table["sha256"].copy()
    nominal = aperture.bind(inputs, manifest, 20, hashes)
    penalties = {}
    for tag, row in inputs.items():
        longest = max(max(p["wire"]) for p in row["pins_fs"].values())
        penalties[tag] = CLOCK["skew_ps"] * 1000 + (longest * PPM + bounds.PPM - 1) // bounds.PPM

    def check_inputs(tag, period):
        report = nominal(tag, period, CLOCK["jitter_ps"], CLOCK["drift_ppm"])
        check(report["checked_edges"] == 128, "expected 64 two-polarity launch checks")
        worst = report["worst"]
        # Penalizing every pin by the longest wire variation is conservative.
        extra = penalties[tag]
        setup, hold = (worst[k][k + "_slack_fs"] - extra for k in ("setup", "hold"))
        return dict(extra_fs=extra, setup_fs=setup, hold_fs=hold,
                    setup_pin=worst["setup"]["pin"], hold_pin=worst["hold"]["pin"],
                    passed=min(setup, hold) > 0)

    return check_inputs


def bank_sensitivity(inputs, checks, launch):
    """Apply a further common launch shift in either direction, keeping capture clocks fixed."""
    clocks = inputs["clocks_fs"]
    reference = clocks[inputs["capture"]]
    spread = max(abs(clk - reference) for clk in clocks.values())
    shift = (spread * PPM + bounds.PPM - 1) // bounds.PPM
    return dict(max_offset_fs=spread, shift_fs=shift,
                endpoint_fs=min(checks[k]["slack_fs"] for k in ("setup", "hold")) - shift,
                launch_fs=min(launch[k] for k in ("setup_fs", "hold_fs")) - shift)


def evaluate(table, constraints, inputs, manifest):
    """Separate the data-path period window from the launch drive restriction."""
    check(table["ocv_ppm"] == PPM and table["step_ps"] == 100 and
          all(table[k] == v for k, v in CLOCK.items()), "wrong preset policy")
    check(constraints["clock"] == CLOCK and constraints["cycles"] == 2 and
          constraints["uncertainty_ps"] == 20, "changed variation assumptions")
    launch = input_limits(inputs, manifest, table)
    joint = table.get("launch_aware", False)
    ok = table["feasible"]
    report = {}
    for tag, target in periods().items():
        data = constraints["corners"][tag]
        rows = data["rows"]
        scenario = table["scenarios"][tag]
        selected = scenario["point"]
        period = selected["period_ps"] if selected else target
        checks = ocv.checks(rows, period, PPM, CLOCK["jitter_ps"], CLOCK["drift_ppm"])
        check(data["calibrated"]["period_ps"] == target, "use the comparison periods for the sweep")
        aperture_at_code = launch(tag, period)
        ok = ok and bool(selected) and aperture_at_code["passed"]
        # Each non-hold requirement is a lower bound. Next-wave hold sets the upper bound.
        grid = {p: ocv.checks(rows, p, PPM, CLOCK["jitter_ps"], CLOCK["drift_ppm"])
                for p in bounds.GRID}
        lower = next((p for p, row in grid.items()
                      if all(v["passed"] for k, v in row.items() if k != "hold")), None)
        upper = max((p for p, row in grid.items() if row["hold"]["passed"]), default=None)
        legal = [p for p, row in grid.items() if all(v["passed"] for v in row.values())]
        allowed = [p for p in legal if launch(tag, p)["passed"]]
        codes = allowed if joint else legal
        check((legal[0] if legal else None) == data["fastest_ps_by_ppm"][str(PPM)],
              f"{tag}: inconsistent variation sweep")
        check(len(codes) == scenario["candidates"] and bool(codes) == bool(selected),
              f"{tag}: inconsistent passing code count")
        if selected:
            check(selected["ocv_checks"] == checks and period == codes[0], "inconsistent selector")
            if joint:
                check(selected["launch"]["ocv"] == aperture_at_code, "inconsistent input check")
        budget = bounds.available(period, 2, **CLOCK)
        report[tag] = dict(target_ps=target, selected_ps=period if selected else None,
                           lower_grid_ps=lower, upper_grid_ps=upper, legal_ps=allowed,
                           evaluated_ps=period, checks=checks, launch=aperture_at_code,
                           at_reference=dict(checks=grid[target], launch=launch(tag, target)),
                           extra_shift=bank_sensitivity(inputs[tag], checks, aperture_at_code),
                           symmetric=bounds.tolerance(rows, budget),
                           skew_limit_ps=bounds.skew_limit(rows, budget, CLOCK["skew_ps"], PPM))
    if table["feasible"]:
        control = check_control(read(CAL / "results.json")["controller"], read(SENSOR))
        check_clock_periods(table, control)
    return dict(accepted=ok, corners=report)


def display(name, result):
    for tag, row in result["corners"].items():
        values = {k: v["slack_fs"] for k, v in row["checks"].items()}
        values.update(input_setup=row["launch"]["setup_fs"], input_hold=row["launch"]["hold_fs"])
        print(f"{name} {tag} {row['evaluated_ps']} ps, data limits "
              f"{row['lower_grid_ps']}..{row['upper_grid_ps']}, input-qualified {row['legal_ps']}")
        print("  " + "  ".join(f"{k} {v / 1000:+.3f}" for k, v in values.items()) + " ps")
        for k, v in row["checks"].items():
            if not v["passed"]:
                print(f"  {k} at {v['node']}")
    print("PASS" if result["accepted"] else "REJECT")


def preflight(name, launch_aware):
    """Work in a fresh gate build. STA uses the original netlist and SPEF read-only."""
    gate = BUILD / "gate" / name
    route = BUILD / "trials" / name / "route" / TOP
    check(not gate.exists(), f"{gate} exists, choose a new build")
    trial = read(route / "trial.json")
    check(trial["top"] == TOP and trial["bits"] == [64, 40, 0], "unexpected tile")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([sys.executable, "-B", "gate/trial.py", str(route), name, "--preflight"],
                   cwd=PHYSICAL, env=env, check=True)
    copyfile(route / "summary.json", gate / "summary.json")
    # Bounds may return 1 on an infeasible comparison point. Its rows still
    # cover all codes, including valid choices at a different period.
    run = subprocess.run([sys.executable, "-B", "-m", "variation.bounds", str(gate),
                          "--periods", *map(str, periods().values())],
                         cwd=EDA, env=env, stdout=subprocess.PIPE)
    if run.returncode not in (0, 1):
        run.check_returncode()
    constraints = json.loads(run.stdout)
    (gate / "bounds.json").write_bytes(run.stdout)
    table = autotune.generate(route, gate, SENSOR, ocv_ppm=PPM, launch_aware=launch_aware)
    capture.save(gate / "ocv_table.json", table)
    inputs = aperture.extract(gate, TAGS)
    (gate / "launch_inputs.json").write_bytes(aperture.encode(inputs))
    result = evaluate(table, constraints, inputs, read(gate / "manifest.json"))
    capture.save(gate / "validation.json", result)
    return result


def comparator():
    """Repeat the launch screen on the frozen comparison inputs."""
    base = CAL / CONTROL
    check_workload(read(base / "ocv/measured.json"))
    table = reference()
    path = EDA / f"variation/results/{CONTROL}_bounds.json"
    check(digest(path) == table["sha256"]["bounds.json"], "changed comparison constraints")
    autotune.audit(base / "ocv/table.json", base / "timing.json", base / "summary.json",
                   base / "directional.json", SENSOR, base / "manifest.json",
                   ocv_ppm=PPM, ocv_bounds=path)
    data = read(path)
    # The historical reference reported nominal presets under 'calibrated'.
    # Re-evaluate those same verified rows at the ±5% policy's selected codes.
    for tag, target in periods().items():
        row = data["corners"][tag]
        row.update(bounds.sweep(row["rows"], 2, target, CLOCK))
    return evaluate(table, data, read(HERE / "reference_inputs.json"), read(base / "manifest.json"))


def verify_static(folder, live=False):
    path = folder / ("ocv_table.json" if live else "ocv/table.json")
    launch = folder / "launch_inputs.json" if read(path).get("launch_aware") else None
    table = autotune.audit(path, folder / "timing.json",
                           folder / "summary.json", folder / "directional.json",
                           SENSOR, folder / "manifest.json", launch_inputs=launch, ocv_ppm=PPM,
                           ocv_bounds=folder / "bounds.json")
    inputs = read(folder / "launch_inputs.json")
    if live:
        check(aperture.extract(folder, TAGS) == inputs, "launch inputs differ from the SDF")
    result = evaluate(table, read(folder / "bounds.json"), inputs, read(folder / "manifest.json"))
    check(result == read(folder / "validation.json"), "different static checks")
    return result


def compare_layout(layout):
    ref = read(CAL / "results.json")["layouts"][CONTROL]
    check(layout["top"] == TOP and layout["sha256"]["base.v"] == ref["sha256"]["base.v"]
          and layout["area_um2"] < ref["area_um2"], "different kernel or no area saving")


def prepare(name):
    gate = BUILD / "gate" / name
    result = verify_static(gate, live=True)
    check(result["accepted"], "closed-loop trial requires passing static and input checks")
    with TemporaryDirectory(dir=BUILD / "gate") as tmp:
        compare_layout(capture.tile(Path(tmp), name, top=TOP))
    combined = "auto_" + name + "_ocv"
    subprocess.run([sys.executable, "-B", "closedloop/prepare.py", str(gate),
                    "build/sensor/monitor1/gate", str(gate / "ocv_table.json"), combined],
                   cwd=PHYSICAL, check=True)
    print(f"From wave-lab run ./scripts/cae.sh wave-closedloop {combined}")
    return result


def verify(root, name):
    folder = root / name
    layout = read(folder / "layout.json")
    timing = audit_layout(root, name, layout, read(ARITHMETIC / "results.json")["layouts"])
    compare_layout(layout)
    result = verify_static(folder)
    check(result["accepted"], "unqualified clock table")
    check({f: digest(folder / f) for f in REPORTS} == layout["validation_sha256"],
          "changed static evidence")
    ocv_dir = folder / "ocv"
    check(digest(ocv_dir / "table.json") == layout["ocv"]["table"]
          and digest(ocv_dir / "measured.json") == layout["ocv"]["measured"], "different CAE run")
    run = read(ocv_dir / "measured.json")
    check_workload(run)
    measured.verify(run, folder, timing, read(SENSOR), read(ocv_dir / "table.json"), ocv_dir)
    return result


def archive(name, logs):
    gate = BUILD / "gate" / name
    check(not (HERE / name).exists() and not (HERE / "plans" / f"{name}.json").exists(),
          "archive already exists")
    check(verify_static(gate, live=True)["accepted"], "static rejection")
    with TemporaryDirectory(dir=HERE) as tmp:
        root = Path(tmp)
        layout = capture.tile(root, name, top=TOP)
        folder = root / name
        for filename in REPORTS:
            copyfile(gate / filename, folder / filename)
        layout["validation_sha256"] = {f: digest(folder / f) for f in REPORTS}
        capture.measured(root, layout, name, logs, ocv_ppm=PPM)
        check(layout["ocv"]["table"] == digest(gate / "ocv_table.json"),
              "CAE used another calibration table")
        capture.save(folder / "layout.json", layout)
        result = verify(root, name)
        (HERE / "plans").mkdir(exist_ok=True)
        (root / "plans" / f"{name}.json").rename(HERE / "plans" / f"{name}.json")
        folder.rename(HERE / name)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "prepare", "archive", "verify", "reference"))
    parser.add_argument("name", nargs="?")
    parser.add_argument("--logs", type=Path)
    parser.add_argument("--launch-aware", action="store_true",
                        help="filter input timing while selecting ±5%% clock codes")
    args = parser.parse_args()
    if args.action != "reference" and not re.fullmatch(r"tile_[a-zA-Z0-9_]+", args.name or ""):
        parser.error("supply a tile trial name")
    if bool(args.logs) != (args.action == "archive"):
        parser.error("use --logs only with archive")
    if args.launch_aware and args.action != "preflight":
        parser.error("use --launch-aware only with preflight")
    try:
        if args.action == "reference":
            result = comparator()
        elif args.action == "verify":
            result = verify(HERE, args.name)
        elif args.action == "archive":
            result = archive(args.name, args.logs.resolve())
        elif args.action == "prepare":
            result = prepare(args.name)
        else:
            result = preflight(args.name, args.launch_aware)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    display(args.name or CONTROL, result)
    return 0 if result["accepted"] else 1


if __name__ == "__main__":
    sys.exit(main())
