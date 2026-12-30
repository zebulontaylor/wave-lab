"""Recompute the compact clock choices from the archived joint constraints."""

from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "wave-physical"))
from strobe.integrate.__main__ import select


def digest(name):
    return sha256((HERE / name).read_bytes()).hexdigest()


def check():
    data = json.loads((HERE / "results.json").read_text())
    plan = json.loads((HERE / "plan.json").read_text())
    table = json.loads((HERE / "settings.json").read_text())
    assert plan["top"] == data["top"] == table["top"] == "dot4compact_wave"
    assert digest("plan.json") == data["plan_sha256"]
    programs = data["programs"]
    assert digest("settings.json") == programs["fast"]["settings_sha256"]
    assert table["ocv_ppm"] == 50000 and table["skew_ps"] == 20
    assert table["step_ps"] == 10 and table["capture_cycles"] == 2
    assert table["route"] == dict(routed=1, drc=0, antenna=0)
    assert min(e["sensor_margin_fs"] for e in table["entries"]) >= 50000
    tags = {"tt", "ff", "ss"}
    vectors = set()
    for name in ("control", "fast", "reserve"):
        result = programs[name]
        log = (HERE / f"{name}.txt").read_text()
        assert "Regression exit code 0" in log and "validation exit code 0" in log
        assert set(result["corners"]) == tags
        assert result["reserve_ps"] == dict(control=0, fast=25, reserve=50)[name]
        for tag, corner in result["corners"].items():
            period = corner["period_ps"]
            vectors.add(corner["vectors_sha256"])
            assert corner["words"] == 10000 and corner["vcs_passed"]
            assert f"PASS {tag}_{period} 10 pins × 10000 captures" in log
            tests = corner["stress"]
            assert len(tests) == 13 and tests["nominal"] == [0, 0]
            if name == "control":
                assert tests["strobe_setup"][0] > 0
                assert data["control_at_50000_ppm"][tag]["original_margin_fs"] < 0
                continue
            assert all(errors == [0, 0] for errors in tests.values())
            assert result["routed_sha256"] == table["sha256"]["routed.v"]
            assert result["spef_sha256"] == table["sha256"]["routed.spef"]
            assert result["area_um2"] == table["area_um2"]
            assert result["delay_cells"] == sum(e["count"] for e in plan["edits"])
            assert result["checked_ppm"] == table["ocv_ppm"]
            scenario = table["scenarios"][tag]
            codes = scenario["codes"]
            clock = dict(table, original_step_ps=table["step_ps"], margin_ps=result["reserve_ps"])
            point = select(scenario["corner"], codes, clock)["point"]
            assert point and all(point[k] == corner[k] for k in ("code", "period_ps", "margin_fs"))
            assert min(point["margins_fs"].values()) >= 1000 * result["reserve_ps"]
            assert codes[point["code"]]["sdf_sha256"] == corner["sdf_sha256"]
    assert len(vectors) == 1
    assert all(data["control_at_50000_ppm"][t]["fastest_ps"] is None for t in ("ff", "ss"))
    print("Compact dot timing, stress and CAE summaries agree for all three settings.")


if __name__ == "__main__":
    check()
