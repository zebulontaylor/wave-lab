#!/usr/bin/env python3
"""Route a 2×2 tile and a delay sensor, then check automatic clock selection on CAE."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from compare import BUILD, LAB, load_top, read, verify_file
from demo import ARRAY, PYTHON, REPLAY, cae, check, prerequisites
from calibration import autotune

ARCHIVE = LAB / "reports/calibration"
sys.path.insert(0, str(ARCHIVE))
from audit import check_clock_periods, check_control

PHYSICAL = BUILD.parent
KERNELS = {"tiledcsa_wave": "dot4csa_wave", "tiledcompact_wave": "dot4compact_wave"}
TRIAL = (*PYTHON, PHYSICAL / "scripts/trial.py")


def recipe(request, ocv_ppm=None):
    results = read(ARCHIVE / "results.json")
    name = request or results["selected"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or name not in results["layouts"]:
        raise ValueError(f"Unknown calibrated layout {name}")
    layout = results["layouts"][name]
    top = layout["top"]
    check(top in KERNELS and layout["bits"] == [64, 40, 0], f"{name}: expected a 2×2 tile")
    if layout["tile_map"] is not None:
        check(layout["tile_map"]["kernel"] == KERNELS[top], f"{name}: wrong replicated kernel")
    folder = ARCHIVE / name
    record = layout
    if ocv_ppm is not None:
        record = layout.get("ocv", {})
        check(record.get("ocv_ppm") == ocv_ppm, f"{name}: no archived OCV table for {ocv_ppm} ppm")
        folder /= "ocv"
    table_path = folder / "table.json"
    check("table" in record and table_path.is_file(), f"{name}: no calibrated clock table")
    check(autotune.digest(table_path) == record["table"], f"{name}: saved clock table changed")
    check(autotune.digest(ARCHIVE / "plans" / (name + ".json")) == layout["sha256"]["plan.json"],
          f"{name}: saved branch plan changed")
    table = read(table_path)
    check(table.get("ocv_ppm") == ocv_ppm, f"{name}: inconsistent OCV setting")
    clock = {k: table[k] for k in ("step_ps", "jitter_ps", "drift_ppm")}
    if ocv_ppm is not None:
        clock["ocv_ppm"] = ocv_ppm
    return name, layout, clock


def source(top):
    return ARRAY / "rtl" / (top.removesuffix("_wave") + ".sv")


def tile_command(name, layout, plan):
    top = layout["top"]
    kernel = KERNELS[top]
    command = [*TRIAL, "--name", name, "--top", top,
               "--rtl", source(top), "--extra-rtl", source(kernel),
               "--bits", "64", "40", "0", "--core-um", str(layout["core_um"]), "--plan", plan]
    if layout["tile_map"] is not None:
        command.extend(["--tile-map", BUILD / "trials" / (name + "_kernel") / kernel])
    if layout.get("launch_clock_stages"):
        command.extend(["--launch-clock-stages", str(layout["launch_clock_stages"])])
    return command


def prepare(out, name, layout, clock):
    trial = out.name
    top = layout["top"]
    kernel = KERNELS[top]
    build = BUILD / "trials" / trial
    sensor = BUILD / "sensor" / trial
    preflight = BUILD / "gate" / (trial + "_tile")
    gate = BUILD / "gate" / trial
    for path in (build, sensor, preflight, gate):
        check(not path.exists(), f"Build already exists at {path}")
    for rtl in (source(top), source(kernel)):
        verify_file(rtl, layout["sha256"])
    proofs = ([[*PYTHON, "formal/compact.py"]] if top == "tiledcompact_wave" else
              [["yosys", "-s", "formal/dot4csa.ys"], ["./formal/tiled.sh"]])
    with (out / "formal.log").open("x") as log:
        for command in (*proofs, ["yosys", "-s", "calibration/check.ys"],
                        ["yosys", "-s", "calibration/interleaved.ys"]):
            subprocess.run(command, cwd=ARRAY, stdout=log, check=True)
    if layout["tile_map"] is not None:
        subprocess.run([*TRIAL, "--name", trial + "_kernel", "--top", kernel,
                        "--rtl", source(kernel), "--bits", "32", "10", "0"], check=True)
        (out / "kernel").symlink_to(BUILD / "trials" / (trial + "_kernel"), target_is_directory=True)
    plan = ARCHIVE / "plans" / (name + ".json")
    subprocess.run(tile_command(trial, layout, plan), check=True)
    route = build / "route" / top
    load_top(top.removesuffix("_wave"), "wave", True, build)
    for filename in ("plan.json", "mapped.v"):
        verify_file(build / top / filename, layout["sha256"])
    subprocess.run([*PYTHON, PHYSICAL / "sensor/build.py", trial], check=True)
    subprocess.run([*PYTHON, PHYSICAL / "gate/trial.py", route, preflight.name, "--preflight"],
                   check=True)
    for link, path in (("tile", build), ("sensor", sensor), ("preflight", preflight)):
        (out / link).symlink_to(path, target_is_directory=True)
    prepare_gate(out, name, layout, clock)


def extract_bounds(route, preflight, sensor, clock):
    """Use the fresh nominal periods as the reference for the OCV sweep."""
    nominal = autotune.generate(route, preflight, sensor,
                                **{k: v for k, v in clock.items() if k != "ocv_ppm"})
    check(nominal["feasible"], f"No nominal clock table: {nominal['errors']}")
    periods = {row["tag"]: str(row["period_ps"]) for row in nominal["entries"]}
    with (preflight / "bounds.json").open("x") as bounds:
        subprocess.run(["flock", BUILD / "route.lock", *PYTHON, "-m", "variation.bounds",
                        preflight, "--periods", periods["tt"], periods["ff"], periods["ss"],
                        "--jitter-ps", str(clock["jitter_ps"]), "--drift-ppm", str(clock["drift_ppm"])],
                       cwd=REPLAY.parent, stdout=bounds, check=True)


def prepare_gate(out, name, layout, clock):
    route = (out / "tile/route" / layout["top"]).resolve()
    preflight = (out / "preflight").resolve()
    sensor = (out / "sensor").resolve()
    gate = BUILD / "gate" / out.name
    if clock.get("ocv_ppm"):
        extract_bounds(route, preflight, sensor / "results.json", clock)
    # Carry over only the source resolution and error budget. The new measurement
    # determines both the thermometer readings and the period assigned to each.
    table = autotune.generate(route, preflight, sensor / "results.json", **clock)
    table_path = out / "table.json"
    table_path.write_text(json.dumps(table, indent=2) + "\n")
    check(table["feasible"], f"No safe clock table: {table['errors']}")
    subprocess.run([*PYTHON, PHYSICAL / "closedloop/prepare.py", preflight, sensor / "gate",
                    table_path, out.name], check=True)
    (out / "gate").symlink_to(gate, target_is_directory=True)
    (out / "layout.txt").write_text(name + "\n")


def summarize(table, checks, replay):
    entries = {row["tag"]: row for row in table["entries"]}
    check(checks.keys() == entries.keys() == autotune.CORNERS.keys(), "Missing calibrated corner")
    check(table["feasible"] and replay["passed"], "Calibration or continuous replay failed")
    for tag, row in entries.items():
        case = checks[tag]
        measured = case["calibration"]
        result = replay["cases"][tag]
        taps = {sample["normalized"] for sample in measured["samples"]}
        check(case["passed"] and case["words"] == 10000 and len(case["pins"]) == 40
              and measured["clk_code"] == row["clk_code"] and taps == {row["lo"]}
              and measured["period_ps"] == row["period_ps"] == result["period_ps"]
              and measured["first_source_fs"] == result["first_source_fs"]
              and result["launch_clocks_checked"] == 64 and result["latency"] == 2
              and result["passed"] and result["checked_vcs"] and result["captures"] == 400000,
              f"{tag}: incomplete or mismatched automatic clock run")
        print(f"{tag.upper()}  taps {row['lo']:02b}  code {measured['clk_code']}  "
              f"{measured['period_ps']} ps  {case['words']} tiles checked")


def report_area(out, route, clock, saved):
    """Sum separate block estimates. The tile already includes the branch delays."""
    tile = read(route / "trial.json")
    sensor = read(out / "sensor/results.json")
    blocks = dict(tile=tile["area_um2"], sensor=sensor["area_um2"])
    rtl_hash = autotune.digest(out / "gate/controller.sv")
    for module in ("wave_clock", "wave_clock_bridge"):
        check(clock[module]["rtl_sha256"] == rtl_hash, f"{module}: stale controller area")
        blocks[module] = clock[module]["area_um2"]
    pipe = read(LAB / "reports/arithmetic/results.json")["layouts"]["tiled_pipe"]
    references = {"tiled_pipe": pipe["routed_area_um2"]}
    if "compact_cut15" in saved:
        references["tiledcompact_pipe"] = saved["compact_cut15"]["routed_area_um2"]
    report = dict(separate_blocks_um2=blocks, total_excluding_source_um2=sum(blocks.values()),
                  delay_cells=tile["delay_cells"], delay_area_within_tile_um2=tile["delay_area_um2"],
                  registered_tiles_um2=references)
    (out / "area.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Tile {blocks['tile']} µm² including {tile['delay_cells']} delays. "
          f"Separate blocks total {sum(blocks.values())} µm² excluding the clock source.")


def check_launches(out, table):
    """Check the bench's half-cycle input timing at each selected period."""
    for row in table["entries"]:
        tag = row["tag"]
        with (out / f"launch_{tag}.json").open("w") as report:
            subprocess.run([*PYTHON, PHYSICAL / "gate/launch.py", out / "preflight", tag,
                            str(row["period_ps"]), "--jitter-ps", str(table["jitter_ps"]),
                            "--drift-ppm", str(table["drift_ppm"])], stdout=report, check=True)


def validate(out):
    ocv_ppm = read(out / "table.json").get("ocv_ppm")
    name, layout, clock = recipe((out / "layout.txt").read_text().strip(), ocv_ppm)
    route = out / "tile/route" / layout["top"]
    gate = out / "gate"
    check(gate.resolve() == BUILD / "gate" / out.name, "Unexpected combined gate directory")
    verify_file(out / "tile" / layout["top"] / "plan.json", layout["sha256"])
    table = autotune.generate(route, out / "preflight", out / "sensor/results.json", **clock)
    autotune.compare(out / "table.json", table)
    autotune.compare(gate / "table.json", table)
    check(table["feasible"], f"{name}: no valid clock settings")
    saved = read(ARCHIVE / "results.json")
    control = check_control(saved["controller"], read(out / "sensor/results.json"))
    check_clock_periods(table, control)
    check_launches(out, table)
    report_area(out, route, control, saved)
    logs = (out / "wave-closedloop").resolve()
    if not logs.exists():
        print(f"To retry after a CAE failure, run python3 -B scripts/calibrated.py --resume build/{out.name}",
              flush=True)
        logs = cae(out, "wave-closedloop", out.name)
    result = out / "continuous.json"
    subprocess.run([*PYTHON, REPLAY / "continuous.py", "--trial", gate, "--logs", logs,
                    "--closed-loop", "--cuda", "--apertures", "--output", result], check=True)
    summarize(table, read(logs / "pin_checks.json"), read(result))
    viewer = out / "traceview.html"
    subprocess.run([*PYTHON, LAB / "traceview/render.py", logs, "-o", viewer], check=True)
    print(f"Open {viewer}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--layout", help="calibrated layout from reports/calibration/results.json")
    mode.add_argument("--resume", type=Path, help="retry a prepared run after a CAE or replay failure")
    parser.add_argument("--ocv-ppm", type=int,
                        help="apply the layout's archived variation budget (e.g. 50000)")
    args = parser.parse_args()
    if args.resume and args.ocv_ppm is not None:
        parser.error("--resume reuses the prepared run's variation budget")
    try:
        if args.resume:
            out = args.resume.resolve(strict=True)
        else:
            name, layout, clock = recipe(args.layout, args.ocv_ppm)
            prerequisites(layout["sha256"], False)
            (LAB / "build").mkdir(exist_ok=True)
            out = Path(tempfile.mkdtemp(prefix="calibrated_", dir=LAB / "build"))
            print(f"Building {name} in {out}", flush=True)
        subprocess.run(["make", "-C", REPLAY, "cuda"], check=True)
        if not args.resume:
            prepare(out, name, layout, clock)
        validate(out)
    except subprocess.CalledProcessError as error:
        print(error, file=sys.stderr)
        return error.returncode if error.returncode > 0 else 128 - error.returncode
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    sys.exit(main())
