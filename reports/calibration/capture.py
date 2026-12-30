"""Save a tile's measured route, edit plan and optional preset gate checks."""

from collections import Counter
import json
from shutil import copyfile

from audit import (ARITHMETIC, BUILD, SENSOR, TOP, audit_layout, check, digest,
                   gate_run, read, reference_periods, verify_fixed)
from compare import load_top
from calibration import autotune


def save(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def tile(root, name, fixed=None, top=TOP):
    trial = BUILD / "trials" / name
    mapped, routed = trial / top, trial / "route" / top
    design, variant = top.rsplit("_", 1)
    timing, summary = load_top(design, variant, True, trial)
    layout = read(routed / "trial.json")
    hashes = layout["sha256"]
    check(summary["sha256"].items() <= hashes.items() and summary["routed_area_um2"] == layout["area_um2"],
          f"{name}: stale manifest")
    layout["tile_map"] = None
    if "tile_map.json" in hashes:
        check(digest(mapped / "tile_map.json") == hashes["tile_map.json"], "stale tile map")
        layout["tile_map"] = read(mapped / "tile_map.json")
    extra = ("base.v", "base.json", "plan.json") if variant == "wave" else ()
    for filename in ("mapped.json", "stats.json", *extra):
        check(digest(mapped / filename) == hashes[filename], f"{name}: changed {filename}")
    for filename in ("summary.json", "openroad.log", "route.tcl", "equivalence.json"):
        check(digest(routed / filename) == hashes[filename], f"{name}: changed {filename}")
    layout["proofs"] = dict(route=read(routed / "equivalence.json"))
    if variant == "wave":
        layout["proofs"]["edit"] = read(mapped / "equivalence.json")
    for key in ("flops", "endpoints", "internal_pins", "routed_area_um2"):
        layout[key] = summary[key]
    netlist = read(mapped / "mapped.json")["modules"]
    counts = Counter(c["type"] for n, c in netlist[top]["cells"].items() if n.startswith("wp_delay_"))
    area = sum(float(netlist[t]["attributes"]["area"]) * count for t, count in counts.items())
    layout.setdefault("delay_area_um2", round(area, 6))
    layout.setdefault("delay_cell_counts", dict(counts))
    check(counts == layout["delay_cell_counts"] and round(area, 6) == layout["delay_area_um2"],
          f"{name}: wrong delay inventory")
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (root / "plans").mkdir(exist_ok=True)
    if variant == "wave":
        copyfile(mapped / "plan.json", root / "plans" / (name + ".json"))
    else:
        layout["periods"] = reference_periods(summary, routed / "timing.json")
    for filename in ("timing.json", "summary.json"):
        copyfile(routed / filename, folder / filename)
    if layout.get("launch_clock_stages"):
        for corner in layout["clock"]:
            (folder / corner).mkdir(exist_ok=True)
            copyfile(routed / corner / "clock.tsv", folder / corner / "clock.tsv")
        copyfile(BUILD / "gate" / name / "manifest.json", folder / "manifest.json")
    audit_layout(root, name, layout, read(ARITHMETIC / "results.json")["layouts"])
    if fixed:
        run = gate_run.collect(name, fixed)
        save(folder / "fixed.json", run)
        layout["fixed"] = digest(folder / "fixed.json")
        copyfile(BUILD / "gate" / name / "manifest.json", folder / "manifest.json")
        if variant == "wave":
            characterize(root, layout, name)
        verify_fixed(folder, layout, timing, read(folder / "table.json") if variant == "wave" else None)
    return layout


def characterize(root, layout, name, gate=None):
    route = BUILD / "trials" / name / "route" / layout["top"]
    gate = gate or BUILD / "gate" / name
    folder = root / name
    table = autotune.generate(route, gate, SENSOR)
    check(table["feasible"], f"{name}: {table['errors']}")
    for filename in ("manifest.json", "directional.json"):
        copyfile(gate / filename, folder / filename)
    save(folder / "table.json", table)
    layout["table"] = digest(folder / "table.json")


def measured(root, layout, name, logs, *, ocv_ppm=None, generator=None, latency=2):
    import sys
    import measured as evidence
    sys.path.insert(0, str(BUILD.parent / "closedloop"))
    import check_run
    folder = root / name
    summary = (logs / "summary.log").read_text()
    check(f"VCS {gate_run.BASELINE}  top gate_tb" in summary and "Regression exit code 0" in summary
          and "Log transfer exit code 0, validation exit code 0" in summary, "unsuccessful CAE run")
    cases = read(logs / "pin_checks.json")
    check(cases == check_run.check(logs, logs), "cannot reconstruct pin checks")
    for case in cases.values():
        check(f"PASS gate_tb period_ps={case['calibration']['period_ps']} expect_cycles={latency} "
              f"checked=10000 other_epoch_mismatches={case['other_epoch_mismatches']}" in summary,
              "missing CAE launch checks")
    files = sorted(logs.glob("*.log")) + [logs / f for f in ("pin_checks.json", "inputs.sha256", "checks.sha256")]
    run = dict(compiler=gate_run.BASELINE, trial=(logs / "inputs.sha256").read_text().split()[1].split("/")[-2],
               manifest=read(logs / "manifest.json"), sensor_manifest=read(logs / "sensor_manifest.json"),
               evidence={f.name: digest(f) for f in files if f.name != "connect.log"}, cases=cases)
    dest = folder
    if ocv_ppm:
        dest = folder / "ocv"
        dest.mkdir(exist_ok=True)
        copyfile(logs / "table.json", dest / "table.json")
        layout["ocv"] = dict(ocv_ppm=ocv_ppm, table=digest(dest / "table.json"))
        layout = layout["ocv"]
    evidence.verify(run, folder, read(folder / "timing.json"), read(SENSOR), read(dest / "table.json"),
                    dest, generator=generator or evidence.bench, latency=latency)
    save(dest / "measured.json", run)
    layout["measured"] = digest(dest / "measured.json")


def controller(logs):
    from measured import CLOCK
    sources = {p.name: digest(p) for p in sorted(CLOCK.iterdir()) if p.suffix in (".sv", ".ys")}
    staged = {f.split("/")[-1]: h for h, f in
              (line.split() for line in (logs / "inputs.sha256").read_text().splitlines())}
    summary = (logs / "summary.log").read_text()
    check(staged == {k: sources[k] for k in ("wave_clock.sv", "wave_clock_tb.sv")} and
          f"VCS {gate_run.BASELINE}  top wave_clock_tb" in summary and
          "PASS wave_clock_tb (83 launches, 3 codes, 20 rejected cases)" in summary and
          "Regression exit code 0" in summary, "unexpected clock regression")
    hashes = {"summary.log": digest(logs / "summary.log")}
    for f, count in (("proof.log", 5), ("interleaved.log", 1)):
        path = CLOCK.parent / "build/calibration" / f
        text = path.read_text()
        check(text.count("SAT proof finished - no model found: SUCCESS!") == count and
              text.count("SAT solving finished - model found:") == int(count == 1), "unexpected SAT result")
        hashes[f] = digest(path)
    return dict(sources=sources, logs=hashes, compiler=gate_run.BASELINE,
                launches=83, codes=3, rejected=20, proofs=6, witnesses=1,
                physical=digest(BUILD.parent / "clock/results.json"), joint=digest(SENSOR.parent / "integrated.json"))


def fallback(root, layout, name, logs):
    trial = name + "_fallback"
    run = gate_run.collect(trial, logs)
    run["manifest"] = read(logs / "manifest.json")
    gate_run.verify(run, layout, read(root / name / "timing.json"))
    path = root / name / "fallback.json"
    save(path, run)
    layout["fallback"] = digest(path)


def manual(root, layout, name, logs):
    trial = name + "_fixed"
    run = gate_run.collect(trial, logs)
    run["manifest"] = read(logs / "manifest.json")
    gate_run.verify(run, layout, read(root / name / "timing.json"))
    path = root / name / "fixed.json"
    save(path, run)
    layout["fixed"] = digest(path)


def check_inputs(root, name, layout, extras=()):
    from gate import launch
    folder = root / name
    table = read(folder / "table.json")
    requested = [(p["tag"], p["period_ps"]) for p in table["entries"]]
    readings = {f"{tag}_{period}": launch.report(BUILD / "gate" / name, tag, period)
                for tag, period in [*requested, *extras]}
    save(folder / "launch.json", readings)
    layout["launch"] = digest(folder / "launch.json")
    if not all(readings[f"{tag}_{period}"]["passed"] for tag, period in requested):
        layout["launch_rejection"] = layout.pop("table")
