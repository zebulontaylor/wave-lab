"""Replay the coarse rejection and verify the fine-grid closed-loop evidence."""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
TILE = HERE.parent / "tile_cskew2"
sys.path.insert(0, str(HERE.parent))
from audit import (SENSOR, autotune, check, check_clock_periods, check_control,
                   digest, measured, read)
from calibration import ocv


def table(filename, step):
    return autotune.audit(HERE / filename, TILE / "timing.json", TILE / "summary.json",
                          TILE / "directional.json", SENSOR, TILE / "manifest.json",
                          launch_inputs=HERE / "launch_inputs.json", step_ps=step)


def combined(folder, inputs):
    return autotune.audit(HERE / "combined" / (folder.name + ".json"), folder / "timing.json",
                          folder / "summary.json", folder / "directional.json", SENSOR,
                          folder / "manifest.json", launch_inputs=inputs / "launch_inputs.json",
                          ocv_ppm=50000, ocv_bounds=inputs / "bounds.json")


def verify_combined(control):
    folder = HERE.parent / "robust/validation/tile_r3"
    selected = combined(folder, folder)
    check_clock_periods(selected, control)
    original = read(folder / "ocv/table.json")
    check(selected["entries"] == original["entries"], "different sensor presets on tile_r3")
    independent = read(folder / "validation.json")
    for tag, row in selected["scenarios"].items():
        saved = independent["corners"][tag]
        point = row["point"]
        check(point["launch"]["ocv"] == saved["launch"] and point["ocv_checks"] == saved["checks"]
              and row["candidates"] == len(saved["legal_ps"])
              and point["period_ps"] == min(saved["legal_ps"]),
              f"{tag}: combined selector disagrees with the independent input screen")
    rejected = combined(TILE, HERE)
    check(not rejected["feasible"] and not rejected["entries"], "expected tile_cskew2 rejection")
    for tag, period, hold in (("tt", 3300, -30082), ("ff", 2100, -65004)):
        row = rejected["scenarios"][tag]
        first = row["first_rejected_launch"]
        check(row["rejected_by"] == "launch_aperture" and first["period_ps"] == period
              and first["hold_fs"] == hold, f"{tag}: unexpected launch hold rejection")
    check(rejected["scenarios"]["ss"]["rejected_by"] == "ocv", "expected SS data rejection")
    print("Combined ±5% checks passed on tile_r3 and rejected tile_cskew2")


def verify():
    coarse = table("rejected100.json", 100)
    check(not coarse["feasible"] and not coarse["entries"]
          and coarse["errors"] == ["ss: launch_aperture"], "expected a coarse-grid SS rejection")
    fine = table("table.json", 10)
    check(fine["feasible"] and digest(HERE / "launch_inputs.json") ==
          fine["sha256"]["launch_inputs.json"], "different input timing or failed fine search")
    sensor = read(SENSOR)
    control = check_control(read(HERE.parent / "results.json")["controller"], sensor)
    check_clock_periods(fine, control)
    timing = read(TILE / "timing.json")
    measured.verify(read(HERE / "measured.json"), TILE, timing, sensor, fine, HERE)

    summary = read(TILE / "summary.json")
    pulses = {c["corner"]: c["pulse_min_period_ps"] for c in fine["scenarios"].values()}
    variation, _ = ocv.load(summary, timing, pulses, read(TILE / "directional.json"),
                            50000, HERE / "bounds.json")
    for tag, row in fine["scenarios"].items():
        point = row["point"]
        report = point["launch"]
        check(report["passed"] and report["launch_bits"] == 64 and report["checked_edges"] == 128,
              f"{tag}: incomplete input aperture")
        hold = report["worst"]["hold"]["hold_slack_fs"]
        capture = point["checks"]["hold"]["slack_ps"] * 1000
        stressed = variation[tag]["calibrated"]
        check(stressed["period_ps"] == point["period_ps"] and
              stressed["guarded"]["hold"]["slack_fs"] == capture - 20000,
              f"{tag}: different period or skew guard")
        check(not stressed["stress"]["50000"]["passed"], f"{tag}: unexpected ±5% result")
        print(f"{tag} {point['period_ps']} ps, {row['candidates']} choices, "
              f"input hold {hold} fs, receiver hold {capture} fs")
    check(fine["scenarios"]["ss"]["candidates"] == 1, "expected exactly one SS code")
    verify_combined(control)


if __name__ == "__main__":
    verify()
