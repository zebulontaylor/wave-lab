"""Apply the archived 100 ps tile constraints to GDS-based source clock crossings."""

import json

from . import stage


def report():
    _, manifest = stage.expected("control")
    rows = stage.read(stage.BOUNDS)["corners"]
    table = stage.read(stage.TILE / "ocv/table.json")
    diagnostics = stage.read(stage.CLOCK / "diagnostics.json")
    inputs = {"diagnostics.json": stage.digest(stage.CLOCK / "diagnostics.json")}
    corners = {}
    for tag in stage.TAGS:
        adjusted = stage.CLOCK / "adjusted" / f"{tag}.json"
        inputs[f"adjusted/{tag}.json"] = stage.digest(adjusted)
        code = manifest["cases"][tag]["code"]
        cases = {}
        for name in ("gds", "short", "adjusted"):
            source = stage.read(adjusted) if name == "adjusted" else diagnostics[f"{tag}_{name}"]
            pairs = stage.edges(source, tag, code, name)
            checks = stage.screen(pairs, rows[tag]["rows"], table["scenarios"][tag]["point"])
            cases[name] = dict(pulses=len(pairs), period_fs=checks["period_fs"],
                               shortest_pair_fs=checks["two_period_fs"][0],
                               high_slack_fs=checks["high_slack_fs"], low_slack_fs=checks["low_slack_fs"])
            for key in ("nominal", "data_50000ppm_skew_20ps"):
                cases[name][key] = {k: v["slack_fs"] for k, v in checks[key].items()}
        corners[tag] = dict(code=code, cases=cases)
    return dict(input_transition_ps=100, slack_units="fs", bounds_sha256=manifest["bounds_sha256"],
                sensor_run_sha256=manifest["sensor_run_sha256"], source_sha256=inputs, corners=corners)


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
