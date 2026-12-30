"""Check the saved calibration against routed bounds and measured clock edges."""

from collections import Counter
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ARITHMETIC = HERE.parent / "arithmetic"
sys.path.insert(0, str(ARITHMETIC))
import gate_run
import measured
from replay import BUILD, CORNERS, WORKSPACE, check, digest, read
from timing.window import solve
from calibration import autotune, divider

PHYSICAL = BUILD.parent
SENSOR = PHYSICAL / "sensor/results.json"
CLOCKS = PHYSICAL / "clock/results.json"
TOP = "tiledcsa_wave"
FIRST = "tile_joint2"
CUT = "compact_cut15"


def audit_layout(root, name, layout, reference):
    folder = root / name
    h = layout["sha256"]
    top = layout["top"]
    design, variant = top.rsplit("_", 1)
    pipe = variant == "pipe"
    middle = 60 if pipe else 0
    dot = design.startswith("dot4")
    inputs, outputs = (32, 10) if dot else (64, 40)
    registers = inputs + outputs + middle
    check(top in (TOP, "tiledcompact_wave", "tiledcompact_pipe", "dot4compact_wave", "dot4csa_wave"),
          f"{name}: unknown design")
    kernel = "dot4compact" if design.endswith("compact") else "dot4csa"
    for filename in {design + ".sv", kernel + ".sv"}:
        check(digest(WORKSPACE / "wave-array/rtl" / filename) == h[filename], f"{name}: changed RTL")
    check(layout["bits"] == [inputs, outputs, middle], f"{name}: wrong boundary")
    check(layout["routed_area_um2"] == layout["area_um2"], f"{name}: wrong cell area")
    if pipe:
        check(layout["delay_cells"] == 0 and layout["tile_map"]["width_per_dot"] == 15,
              "wrong compact cut")
    else:
        plan_path = root / "plans" / (name + ".json")
        check(digest(plan_path) == h["plan.json"], f"{name}: changed plan")
        plan = read(plan_path)
        check(plan["top"] == top and plan["mapped_sha256"] == h["base.v"], f"{name}: wrong plan base")
        counts = Counter()
        for e in plan["edits"]:
            if "count" in e:
                counts[e["cell"]] += e["count"]
        check(counts == layout["delay_cell_counts"] and sum(counts.values()) == layout["delay_cells"],
              f"{name}: delay cells differ from plan")
        check(0 < layout["delay_area_um2"] < layout["mapped_area_um2"], f"{name}: wrong cell area")
    if dot:
        check(layout["tile_map"] is None and
              (kernel == "dot4compact" or h["base.v"] == reference["csa"]["sha256"]["mapped.v"]),
              f"{name}: wrong kernel")
    elif layout["tile_map"] is None:
        check(top == TOP and h["base.v"] == reference["tiledcsa"]["sha256"]["mapped.v"], f"{name}: stale mapping")
    else:
        clone = layout["tile_map"]
        rtl = clone["rtl_equivalence"]
        check(gate_run.json_digest(clone) == h["tile_map.json"] and
              clone["kernel"] == kernel + "_wave" and clone["top"] == top and
              clone["kernel_sha256"][kernel + ".sv"] == h[kernel + ".sv"] and
              clone["kernel_sha256"]["sky130_fd_sc_hd__tt_025C_1v80.lib"] ==
              h["sky130_fd_sc_hd__tt_025C_1v80.lib"] and
              (kernel == "dot4compact" or
               clone["kernel_sha256"].items() <= reference["csa"]["sha256"].items()) and
              rtl["equivalent"] and rtl["top"] == top and rtl["registers"] == registers and
              rtl["output_bits"] == outputs and rtl["mapped_sha256"] == h["mapped.v" if pipe else "base.v"] and
              rtl["rtl_sha256"].items() <= h.items(), f"{name}: invalid replicated mapping")
        if kernel == "dot4compact":
            check(rtl["capture_edge"] == (3 if pipe else 2) and len(rtl["proof_sha256"]) == 64,
                  "wrong compact proof latency")
    for key, before, after in (("edit", "base.v", "mapped.v"), ("route", "mapped.v", "routed.v")):
        if pipe and key == "edit":
            continue
        proof = layout["proofs"][key]
        check(proof["equivalent"] and proof["top"] == top and proof["registers"] == registers and
              proof["output_bits"] == outputs and proof["base_sha256"] == h[before] and
              proof["edited_sha256"] == h[after] and proof["routed"] == (key == "route") and
              proof.get("plan_sha256") == (h["plan.json"] if key == "edit" else None),
              f"{name}: invalid {key} proof")
    check(gate_run.json_digest(layout["proofs"]["route"]) == h["equivalence.json"],
          f"{name}: changed route proof")
    for filename in ("summary.json", "timing.json"):
        check(digest(folder / filename) == h[filename], f"{name}: changed {filename}")
    summary, timing = (read(folder / f) for f in ("summary.json", "timing.json"))
    check(summary["sha256"].items() <= h.items() and summary["top"] == top and
          summary["flops"] == layout["clock_sinks"] == registers and summary["endpoints"] == outputs + middle,
          f"{name}: wrong route")
    check(timing["uncertainty_ps"] == 20 and {c["name"] for c in timing["corners"]} == set(CORNERS),
          f"{name}: wrong timing corners or uncertainty")
    stages = layout.get("launch_clock_stages", 0)
    check(layout["proofs"]["route"].get("launch_clock_stages", 0) == stages,
          "changed launch clock stages")
    if stages:
        sys.path.insert(0, str(PHYSICAL / "scripts"))
        from screen import clock_ranges
        manifest = read(folder / "manifest.json")
        clocks = {p + "/CLK" for p in manifest["launches"] + manifest["captures"]}
        endpoints = {p + "/D" for p in manifest["captures"]}
        for corner in CORNERS:
            filename = corner + "/clock.tsv"
            check(digest(folder / filename) == h[filename] and
                  clock_ranges(folder / filename, clocks, endpoints) == layout["clock"][corner]
                  == summary["corners"][corner]["clock"], "inconsistent launch and capture clocks")
    pulses = divider.pulse_limits(summary, h["timing.json"], set(CORNERS))
    for c in timing["corners"]:
        lib = "sky130_fd_sc_hd__" + c["name"] + ".lib"
        check(h[lib] == reference["tiled_pipe"]["sha256"][lib], f"{name}: changed {lib}")
        internal = c.get("internal", [])
        check(len(c["endpoints"]) == 2 * (outputs + middle) and len(internal) == summary["internal_pins"]
              and all(node["guard_ps"] == 20 for node in internal), f"{name}: wrong coverage")
    for tag in (*CORNERS, "all"):
        chosen = [c for c in timing["corners"] if tag == "all" or c["name"] == tag]
        pulse = max(pulses[c["name"]] for c in chosen)
        bounds = solve(dict(timing, corners=chosen), 1 if pipe else 2)
        lower = max(pulse, bounds["min_period_ps"])
        upper = bounds["max_period_ps"]
        check(layout["windows"][tag] == dict(min_period_ps=lower, max_period_ps=upper,
              feasible=bounds["window_feasible"] and (upper is None or lower <= upper),
              pulse_floor_ps=pulse, data_floor_ps=bounds["min_period_ps"]),
              f"{name}: stale {tag} window")
    return timing


def reference_periods(ref, path=ARITHMETIC / "tiled_pipe.json"):
    """Use the same period grid and source errors for the registered tile."""
    timing = read(path)
    periods = {}
    pulses = divider.pulse_limits(ref, digest(path), set(CORNERS))
    for corner in timing["corners"]:
        label = corner["name"]
        bounds = divider.sweep(dict(timing, corners=[corner]), 1, 50, 512, 5, 1000, pulses[label])
        periods[label[:2]] = dict(raw_ps=bounds["min_period_ps"], grid_ps=bounds["fastest"]["period_ps"])
    return periods


def audit_table(folder, layout, table_dir=None, **clock):
    path = (table_dir or folder) / "table.json"
    table = autotune.audit(path, folder / "timing.json", folder / "summary.json",
                           folder / "directional.json", SENSOR, folder / "manifest.json", **clock)
    key = "table" if table["feasible"] else "rejection"
    if "launch_rejection" in layout:
        check(table["feasible"] and "table" not in layout, "ambiguous launch rejection")
        key = "launch_rejection"
    check(digest(path) == layout[key],
          f"{folder.name}: invalid table")
    return table


def check_control(record, sensor):
    from sensor.check import check_integrated
    integrated = SENSOR.parent / "integrated.json"
    check(record["joint"] == digest(integrated), "joint route changed")
    check_integrated(read(integrated))
    check(record["physical"] == digest(CLOCKS), "clock routes changed")
    check([record[k] for k in ("compiler", "launches", "codes", "rejected", "proofs", "witnesses")]
          == [gate_run.BASELINE, 83, 3, 20, 6, 1], "invalid controller test")
    for file in ("wave_clock.sv", "wave_clock_tb.sv", "clock_check.sv", "check.ys",
                 "interleaved.sv", "interleaved.ys"):
        check(record["sources"][file] == digest(measured.CLOCK / file), f"changed {file}")
    for file in ("summary.log", "proof.log", "interleaved.log"):
        check(len(record["logs"][file]) == 64, f"missing {file} hash")
    control = read(CLOCKS)
    for name in ("wave_clock", "wave_clock_bridge"):
        circuit = control[name]
        check(circuit["rtl_sha256"] == record["sources"]["wave_clock.sv"] and
              circuit["uncertainty_ps"] == 20, f"stale {name} result")
        for corner in CORNERS:
            lib = f"sky130_fd_sc_hd__{corner}.lib"
            row = circuit["corners"][corner]["0"]
            check(circuit["sha256"][lib] == sensor["sha256"][lib] and row["hold_slack_ps"] >= 0 and
                  row["min_period_ps"] == max(row["pulse_floor_ps"], row["data_floor_ps"]),
                  "inconsistent controller timing")
    return control


def check_clock_periods(table, control):
    """Check full data periods and half-cycle pulses against separate block routes."""
    def short(t):
        return t - divider.error(t, table["jitter_ps"], table["drift_ppm"])

    ref = table["reference_ps"]
    check(table["feasible"] and set(table["scenarios"]) == set(measured.TAGS), "incomplete table")
    for c, row in table["scenarios"].items():
        point = row["point"]
        for block, period, half in (("wave_clock", short(ref), short(ref // 2)),
                                    ("wave_clock_bridge", point["short_ps"], point["short_half_ps"])):
            derate = "5" if table.get("ocv_ppm") == 50000 else "0"
            constraints = control[block]["corners"][row["corner"]][derate]
            check(constraints["data_floor_ps"] <= period and constraints["pulse_floor_ps"] <= 2 * half,
                  f"{block}: {c} duration too short")


def verify_fixed(folder, layout, timing, table=None):
    path = folder / "fixed.json"
    check(digest(path) == layout["fixed"], f"{folder.name}: changed fixed run")
    run = read(path)
    manifest = read(folder / "manifest.json")
    if "manifest" in run:
        check(run["manifest"] == dict(manifest, sha256=run["manifest"]["sha256"]) and
              gate_run.json_digest(run["manifest"]) == run["inputs"]["manifest.json"],
              "changed manual gate manifest")
    else:
        check(run["inputs"]["manifest.json"] == digest(folder / "manifest.json"),
              "changed fixed gate manifest")
    if layout["top"].endswith("_pipe"):
        # The registered build also times 60 middle flops. Only the final 40
        # pins have simulator traces. Keep every midpoint in the STA analysis.
        captures = {f"{inst}/D:{edge}" for inst in manifest["captures"] for edge in ("rise", "fall")}
        check(len(captures) == 80 and len(manifest["middles"]) == 60, "wrong registered pin groups")
        corners = [dict(c, endpoints=[e for e in c["endpoints"] if e["name"] in captures])
                   for c in timing["corners"]]
        timing = dict(timing, corners=corners)
        layout = dict(layout, endpoints=40)
        keys = {f"{tag}_{p['grid_ps']}" for tag, p in layout["periods"].items()}
    else:
        check(table is not None, "missing calibrated periods")
        keys = {f"{e['tag']}_{e['period_ps']}" for e in table["entries"]}
    if "launch_rejection" in layout:
        keys = {"tt_3500", "ff_2220", "ss_13330"}
    elif folder.name == "tile_area52":
        keys.add("ff_1800")
    if table:
        for key in keys:
            tag, setting = key.split("_")
            period = int(setting)
            point = table["scenarios"][tag]
            delta = divider.error(period, table["jitter_ps"], table["drift_ppm"])
            half_error = divider.error(period // 2, table["jitter_ps"], table["drift_ppm"])
            check(point["min_period_ps"] <= period - delta and period + delta <= point["max_period_ps"]
                  and period - 2 * half_error >= point["pulse_min_period_ps"],
                  f"{folder.name}: fixed {key} outside guarded window")
    gate_run.verify(run, layout, timing)
    check(all(p["passed"] and p["expected_latency"] == 2 for p in run["cases"].values())
          and not run["skipped"], f"{folder.name}: incomplete fixed run")
    check(keys == run["cases"].keys(), f"{folder.name}: wrong preset periods")


def verify_fallback(folder, layout, timing):
    path = folder / "fallback.json"
    check(digest(path) == layout["fallback"], "changed fallback run")
    run = read(path)
    manifest = read(folder / "manifest.json")
    check(run["manifest"] == dict(manifest, sha256=run["manifest"]["sha256"]) and
          gate_run.json_digest(run["manifest"]) == run["inputs"]["manifest.json"],
          "changed fallback route")
    gate_run.verify(run, layout, timing)
    check(run["cases"].keys() == {tag + "_24300" for tag in measured.TAGS} and
          all(p["passed"] and p["expected_latency"] == 1 for p in run["cases"].values()) and
          solve(timing, 1, period_ps=24300)["feasible"], "invalid single-cycle fallback")


def verify_inputs(folder, layout, table):
    path = folder / "launch.json"
    check(digest(path) == layout["launch"], "changed launch setup or hold")
    readings = read(path)
    expected = {f"{p['tag']}_{p['period_ps']}" for p in table["entries"]}
    check(all(readings[key]["passed"] for key in expected) == ("table" in layout),
          "launch result disagrees with preset status")
    if "fixed" in layout:
        for key in read(folder / "fixed.json")["cases"]:
            check(readings[key]["passed"], "failed launch check at manual setting")
    annotations = read(folder / "manifest.json")["annotation"]
    for key, row in readings.items():
        tag, period = key.split("_")
        h = annotations[tag]
        check(row["sdf_sha256"] == h["sdf_sha256"] and row["raw_sdf_sha256"] == h["raw_sdf_sha256"]
              and row["period_ps"] == int(period) and row["corner"] == tag and
              row["launch_bits"] == 64 and row["checked_edges"] == 128 and
              row["uncertainty_ps"] == 20 and row["jitter_ps"] == 5 and row["drift_ppm"] == 1000 and
              row["passed"] == all(row["worst"][k][k + "_slack_fs"] > 0 for k in ("setup", "hold")),
              f"{key}: invalid input timing")


def audit(root=HERE):
    result = read(root / "results.json")
    ref = read(ARITHMETIC / "results.json")["layouts"]
    check(reference_periods(ref["tiled_pipe"]) == result["registered"], "changed registered comparison")
    sensor = read(SENSOR)
    control = check_control(result["controller"], sensor)
    check(result["dot_reference"] == reference_periods(ref["cut"], ARITHMETIC / "cut.json"),
          "changed single-dot comparison")
    cut = result[CUT]
    cut_timing = audit_layout(root, CUT, cut, ref)
    check(reference_periods(read(root / CUT / "summary.json"), root / CUT / "timing.json")
          == cut["periods"], "stale compact comparison")
    verify_fixed(root / CUT, cut, cut_timing)
    check({"ocv", "fallback", "launch"} <= result["layouts"]["tile_cm3100"].keys(),
          "missing compact timing policy")
    for key in {FIRST, "tile_clone_robust", "tile_cm2700", "tile_cm3100", "tile_cskew1", result["selected"]}:
        check("measured" in result["layouts"][key], f"{key}: no closed-loop evidence")
    for name, layout in {**result["dots"], **result["layouts"]}.items():
        timing = audit_layout(root, name, layout, ref)
        if layout["top"] == "dot4compact_wave":
            check(layout["sha256"]["base.v"] == result[CUT]["tile_map"]["kernel_sha256"]["mapped.v"],
                  "different compact dot template")
        if layout["top"] == "tiledcompact_wave":
            check(layout["tile_map"]["kernel_sha256"] == result[CUT]["tile_map"]["kernel_sha256"],
                  "different compact kernel")
        folder = root / name
        if "rejection" in layout:
            check(not audit_table(folder, layout)["feasible"], f"{name}: expected rejection")
        table = audit_table(folder, layout) if "table" in layout or "launch_rejection" in layout else None
        if "launch" in layout or layout.get("launch_clock_stages"):
            verify_inputs(folder, layout, table)
        if table:
            check(table["feasible"], f"{name}: no clock table")
            check_clock_periods(table, control)
        if "measured" in layout:
            path = folder / "measured.json"
            check(table and digest(path) == layout["measured"], f"{name}: missing or changed feedback run")
            measured.verify(read(path), folder, timing, sensor, table)
        if "ocv" in layout:
            data = layout["ocv"]
            dest = folder / "ocv"
            guarded = audit_table(folder, data, dest, ocv_ppm=data["ocv_ppm"])
            check_clock_periods(guarded, control)
            check(data["ocv_ppm"] == 50000 and digest(dest / "measured.json") == data["measured"],
                  "wrong OCV evidence")
            measured.verify(read(dest / "measured.json"), folder, timing, sensor, guarded, dest)
        if "fallback" in layout:
            verify_fallback(folder, layout, timing)
        if "fixed" in layout:
            verify_fixed(folder, layout, timing, table)
    return result


def show(result, root=HERE):
    ref = read(ARITHMETIC / "results.json")["layouts"]["tiled_pipe"]["routed_area_um2"]
    support = read(SENSOR)["area_um2"] + sum(b["area_um2"] for b in read(CLOCKS).values())
    print("Layout                tile um²   TT / FF / SS (ps)      evidence")
    print(f"{'tiled_pipe':20} {ref:8.0f}   " +
          " / ".join(str(result["registered"][tag]["grid_ps"]) for tag in measured.TAGS) + "     STA")
    cut = result[CUT]
    print(f"{CUT:20} {cut['area_um2']:8.0f}   " +
          " / ".join(str(cut["periods"][tag]["grid_ps"]) for tag in measured.TAGS) + "     preset VCS")
    for name, layout in result["layouts"].items():
        if "table" in layout:
            rows = read(root / name / "table.json")["scenarios"]
            periods = " / ".join(str(rows[tag]["point"]["period_ps"]) for tag in measured.TAGS)
            mode = "closed loop" if "measured" in layout else ("preset VCS" if "fixed" in layout else "STA")
        elif "launch_rejection" in layout and "fixed" in layout:
            periods = " / ".join(k.split("_")[1] for k in read(root / name / "fixed.json")["cases"])
            mode = "manual VCS, failed 100 ps grid"
        else:
            periods, mode = "no full table", "rejected"
        print(f"{name:20} {layout['area_um2']:8.0f}   {periods:22}   {mode}")
    key = result["selected"]
    area = result["layouts"][key]["area_um2"]
    print(f"{key} + sensor, controller and bridge = {area:.0f} + {support:.0f} = {area + support:.0f} um²")
    if "ocv" in result["layouts"][key]:
        ocv = read(root / key / "ocv/table.json")["scenarios"]
        print("±5% model, closed loop at nominal SDF (ps): " +
              " / ".join(str(ocv[t]["point"]["period_ps"]) for t in measured.TAGS))
    if "fallback" in result["layouts"][key]:
        print("One-cycle fallback, preset VCS at 24300 ps for all three corners")
    cases = read(root / key / "measured.json")["cases"]
    for tag in measured.TAGS:
        cal = cases[tag]["calibration"]
        p = cal["period_ps"]
        print(f"PASS {tag} taps={cal['samples'][0]['normalized']:02b} code={cal['clk_code']} "
              f"period={p} ps latency={2*p} ps {4e6/p:.1f} Mdot/s, 10000 words + 4 on restart")


if __name__ == "__main__":
    try:
        show(audit())
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        sys.exit(str(exc))
