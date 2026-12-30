"""Check both Hamming screens and the gated and free-running CAE summaries."""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from audit import ARITHMETIC, PHYSICAL, SENSOR, autotune, check, measured, read
sys.path.insert(0, str(PHYSICAL / "clock/fast"))
import raw
import traffic


def table(name, *, inputs=False):
    folder = HERE / name
    layout = read(ARITHMETIC / "results.json")["layouts"][name]
    summary = read(folder / "summary.json")
    check(summary["top"] == "small_hd_wave" and all(
        v == layout[k] if k != "sha256" else v.items() <= layout[k].items()
        for k, v in summary.items()), f"{name}: changed arithmetic layout")
    path = folder / ("launch.json" if inputs else "table.json")
    return autotune.audit(path, ARITHMETIC / f"{name}.json", folder / "summary.json",
                          folder / "directional.json", SENSOR, folder / "manifest.json",
                          launch_inputs=folder / "launch_inputs.json" if inputs else None)


def idle_slack(cal, edges, t, data):
    """Check input setup and hold at reset and around the restart reload, in fs."""
    rises = [r[0] for r in edges[::2]]
    last, first = max(r for r in rises if r < t), min(r for r in rises if r > t)
    ref = 1000*cal["reference_ps"]
    check(ref <= t-cal["unlock_fs"] <= 2*ref and t < cal["next_request_fs"],
          "incorrect reload interval")
    uncertainty = data["uncertainty_ps"]*1000
    margins = []
    for name, pin in data["pins_fs"].items():
        clk = data["clocks_fs"][name]
        for i, wire in enumerate(pin["wire"]):
            setup = max(0, pin["SETUP"][i]+uncertainty)
            hold = max(0, pin["HOLD"][i]+uncertainty)
            margins.extend([rises[0]+clk-1000-wire-setup, t+wire-last-clk-hold,
                            first+clk-t-wire-setup])
    check(min(margins) > 0, "unsafe input transition at reset or reload")
    return min(margins)


def verify():
    rejected = table("hd")
    check(not rejected["feasible"] and not rejected["entries"], "raw design acquired a preset")
    selected = table("hd25cbm")
    check(selected["feasible"], "balanced design lost a preset")
    folder = HERE / "hd25cbm"
    timing_path = ARITHMETIC / "hd25cbm.json"
    timing = read(timing_path)
    sensor = read(SENSOR)
    gated = read(folder / "measured.json")
    free = read(folder / "ungated.json")
    measured.verify(gated, folder, timing, sensor, selected, timing_path=timing_path)
    measured.verify(free, folder, timing, sensor, selected, generator=raw.bench, timing_path=timing_path)
    launch = table("hd25cbm", inputs=True)
    check(launch["entries"] == selected["entries"], "launch check changed the presets")
    logs = read(folder / "traffic.json")
    inputs = read(folder / "launch_inputs.json")
    for tag, case in free["cases"].items():
        cal = case["calibration"]
        check(cal == gated["cases"][tag]["calibration"], f"{tag}: different calibration sequence")
        row = launch["scenarios"][tag]["point"]["launch"]
        check(row["passed"] and row["launch_bits"] == 24 and row["checked_edges"] == 48 and
              row["period_ps"] == cal["period_ps"] and
              all(row["worst"][k][k+"_slack_fs"] > 0 for k in ("setup", "hold")),
              f"{tag}: input timing failed")
        observation = logs[tag]
        insertion = case["pins"][free["manifest"]["captures"][0]+"/D"]["insertion_fs"]
        edges, reads = traffic.schedule(cal, insertion)
        idle_slack(cal, edges, observation["reload_fs"], inputs[tag])
        check(observation["raw_rises"] == len(edges)//2 and observation["insertion_fs"] == insertion
              and observation["checked_words"] == case["words"]
              and observation["restart_reads"] == cal["restart_words"]
              and observation["held_reads"] == len(reads)-case["words"]-cal["restart_words"]
              and observation["warmup_rises"] == sum(r[0] < cal["first_source_fs"] for r in edges[4::2])
              and min(observation["min_stable_before_fs"], observation["min_stable_after_fs"]) > 0,
              f"{tag}: incomplete valid or read checks")
    return selected


if __name__ == "__main__":
    result = verify()
    print("hd rejected. hd25cbm passed the gated and free-running checks.")
    for entry in result["entries"]:
        print(f"{entry['tag']} taps={entry['lo']:02b} code={entry['clk_code']} "
              f"period={entry['period_ps']} ps")
