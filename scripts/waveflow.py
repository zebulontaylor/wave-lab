#!/usr/bin/env python3
"""Balance a registered wave region, select clock settings and verify the best route."""

import argparse
import csv
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

LAB = Path(__file__).resolve().parents[1]
PHYSICAL = LAB.parent / "wave-physical"
EDA = LAB.parent / "wave-eda"
ARRAY = LAB.parent / "wave-array"
BUILD = PHYSICAL / "build"
PYTHON = (sys.executable, "-B")
TAGS = ("tt", "ff", "ss")
EXAMPLES = ("small_hd", "binary_dot", "dot4csa")
sys.path[:0] = [str(PHYSICAL), str(EDA), str(LAB / "scripts")]
from gate import custom
from balance.physical import read, digest


def dump(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


def tools():
    """Use configured tools first, then the lab's local OpenROAD checkout."""
    root = Path(os.getenv("OPENROAD_ROOT", LAB.parent.parent / "AccumulatorEvaluation/OpenROAD"))
    if not shutil.which("openroad") and (root / "build/bin/openroad").is_file():
        os.environ.setdefault("OPENROAD", str(root / "build/bin/openroad"))
    if (root / "test/sky130hd").is_dir():
        os.environ.setdefault("SKY130HD", str(root / "test/sky130hd"))
    yaml = LAB.parent.parent / "SiliconBadgers-rtl-ppa/build/ppa/yaml-build"
    if (yaml / "libyaml-cpp.so.0.7").exists():
        os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [os.getenv("LD_LIBRARY_PATH"), str(yaml)]))
    deps = LAB / "build/waveflow-deps"
    if deps.is_dir():
        os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [str(deps), os.getenv("PYTHONPATH")]))
    readers = Path(os.getenv("GPURTL", LAB.parent.parent / "GPURTL"))
    if any(not (readers / source).is_file() for source in ("sdf/sdf.py", "cells/liberty.py")):
        raise ValueError("Set GPURTL to the checkout with the SDF and Liberty readers")
    missing = [tool for tool in ("yosys", "sta", "flock", os.getenv("OPENROAD", "openroad"))
               if not shutil.which(tool)]
    if missing or not (Path(os.getenv("SKY130HD", ".")) / "sky130hd.vars").is_file():
        raise ValueError(f"Check OPENROAD, SKY130HD and PATH in wave-lab/README.md. Missing tools {missing}")


def run(cmd, log, *, cwd=LAB, stdout=None, allow=()):
    cmd = list(map(str, cmd))
    with log.open("w") as stream:
        print(subprocess.list2cmdline(cmd), file=stream, flush=True)
        proc = subprocess.run(cmd, cwd=cwd, stdout=stdout or stream, stderr=stream)
    if proc.returncode and proc.returncode not in allow:
        print(f"{log}\n{log.read_text(errors='replace')[-1600:]}", file=sys.stderr)
        proc.check_returncode()
    return proc.returncode


@dataclass
class Block:
    rtl: Path
    manifest: Path
    vectors: Path
    top: str
    widths: tuple
    core: int


def inputs(out, rtl, manifest=None, vectors=None, top=None, core=130):
    rtl = rtl.resolve(strict=True)
    if manifest is None:
        from wave_inputs import prepare_inputs
        manifest, vectors = prepare_inputs(rtl, out / "inputs", top=top)
    else:
        manifest, vectors = manifest.resolve(strict=True), vectors.resolve(strict=True)
    spec, report = custom.validate_inputs([rtl], manifest, vectors)
    if top and report["top"] != top:
        raise ValueError("Requested top differs from the manifest")
    dump(out / "frontend.json", report)
    block = Block(rtl, manifest, vectors, report["top"], custom.widths(spec), core)
    dump(out / "inputs.json", dict(top=block.top, widths=block.widths, core_um=core,
                                   files={str(p): digest(p) for p in (rtl, manifest, vectors)}))
    return block


def example(out, name, core):
    """Rebuild the published control and use identical words for every candidate."""
    folder = LAB / "examples" / name
    rtl = (folder if name == "binary_dot" else ARRAY / "rtl") / f"{name}.sv"
    manifest = (folder if name == "binary_dot" else EDA / "frontend") / f"{name}.json"
    vectors = out / "vectors.txt"
    if name in ("dot4csa", "dot4compact"):
        import random
        rng = random.Random(0xD074)
        with vectors.open("x") as stream:
            print("launch a:16 b:16\ncapture sum:10", file=stream)
            for i in range(10000):
                a, b = [(0, 0), (65535, 65535), (1, 1), (0, 65535)][i] if i < 4 else (
                    rng.getrandbits(16), rng.getrandbits(16))
                total = sum(((a >> j) & 15) * ((b >> j) & 15) for j in range(0, 16, 4))
                print(f"{b:04x}{a:04x} {total:03x}", file=stream)
        plan = LAB / ("reports/arithmetic/plans/csa5.json" if name == "dot4csa"
                      else "reports/calibration/plans/compact_mix1.json")
    else:
        with vectors.open("x") as stream:
            subprocess.run([*PYTHON, folder / "vectors.py"], stdout=stream, check=True)
        plan = folder / "results/plan.json"
    return inputs(out, rtl, manifest, vectors, core=core), plan


def route(out, block, label, plan=None, parent=None):
    start = time.monotonic()
    stage = out / label
    stage.mkdir()
    name = f"{out.parent.name}_{out.name}_{label}"
    build = BUILD / "trials" / name
    gate = BUILD / "gate" / name
    location = build / "route" / block.top
    (stage / "trial").symlink_to(build, target_is_directory=True)
    (stage / "gate").symlink_to(gate, target_is_directory=True)
    command = [*PYTHON, PHYSICAL / "scripts/trial.py", "--name", name, "--top", block.top,
               "--rtl", block.rtl, "--bits", *block.widths, 0, "--core-um", block.core]
    if plan:
        command.extend(["--plan", plan])
    if parent:
        command.extend(["--seed-trial", (parent / "trial").resolve(strict=True)])
    print(f"  Routing {label}", flush=True)
    run(command, stage / "route.log")
    run([*PYTHON, EDA / "frontend/check_wave.py", block.manifest, "--mapped",
         build / block.top / "mapped.json", "--out", stage / "mapped.json"], stage / "check.log")
    run([*PYTHON, PHYSICAL / "gate/trial.py", location, name, "--preflight",
         "--manifest", block.manifest, "--vectors", block.vectors], stage / "export.log")
    trial = read(location / "trial.json")
    elapsed = round(time.monotonic() - start, 3)
    dump(stage / "physical.json", dict(elapsed_s=elapsed, trial=trial))
    print(f"  {label} used {trial['area_um2']} µm², {trial['delay_cells']} delay cells ({elapsed}s)",
          flush=True)
    return stage


SENSOR = PHYSICAL / "sensor/results.json"
STROBE = PHYSICAL / "strobe/results.json"


def measure(stage, options, *, strobe=STROBE):
    from calibration import programmable, autotune
    physical = read(stage / "physical.json")
    trial = physical["trial"]
    location = (stage / "trial/route" / trial["top"]).resolve(strict=True)
    gate = (stage / "gate").resolve(strict=True)
    if read(location / "trial.json") != trial:
        raise ValueError(f"{stage}: changed physical trial")
    clock = dict(step_ps=options.step_ps, margin_ps=options.margin_ps)
    mode = "programmable" if strobe else "fixed"
    if options.ocv_ppm:
        bounds = stage / "bounds.json"
        if not bounds.exists():
            dump(bounds, programmable.extract_bounds(gate))
        # Route the physical clock with its nominal model. The joint analysis
        # below derives fresh variation bounds from each routed code.
        if strobe and not (stage / "programmable.json").exists():
            nominal = programmable.generate(location, gate, strobe, sensor=SENSOR, sample_at_edge=True,
                                            step_ps=options.step_ps)
            dump(stage / "programmable.json", nominal)
        clock.update(ocv_ppm=options.ocv_ppm, ocv_bounds=bounds)
    table = programmable.generate(location, gate, strobe, sensor=SENSOR, sample_at_edge=True, **clock)
    filename = "programmable_ocv" if strobe and options.ocv_ppm else mode
    dump(stage / f"{filename}.json", table)
    if stage.name == "baseline" and not strobe:
        # The old controller selected an interior point for nominal timing.
        # Keep that number alongside a comparison on the same fastest-code policy.
        legacy = autotune.generate(location, gate, SENSOR, launch_aware=True,
                                   step_ps=options.step_ps)
        dump(stage / "legacy.json", legacy)
    cost = read(strobe)["area_um2"] if strobe else 0
    return record(stage.name, mode, physical, table, cost)


def record(label, mode, physical, table, cost):
    trial = physical["trial"]
    points = {tag: table["scenarios"][tag]["point"] for tag in TAGS}
    if table["feasible"] and (not all(points.values()) or len(table["entries"]) != len(TAGS)):
        raise ValueError("Calibration accepted an incomplete table")
    periods = {tag: p and p["period_ps"] for tag, p in points.items()}
    return dict(layout=label, mode=mode, feasible=table["feasible"], errors=table["errors"],
                periods_ps=periods, codes={t: p and p["code"] for t, p in points.items()},
                phase_ps={t: p and p["phase_ps"] for t, p in points.items()},
                margin_fs={t: p and p["margin_fs"] for t, p in points.items()},
                limiting_check={t: (p or table["scenarios"][t]["closest"])["limiting_check"]
                                for t, p in points.items()},
                delay_cells=trial["delay_cells"], data_area_um2=trial["area_um2"],
                strobe_area_um2=cost, area_um2=trial["area_um2"] + cost,
                route_s=physical["elapsed_s"], reuse=trial.get("reuse"),
                routed_sha256=trial["sha256"]["routed.v"])


def rank(row, objective):
    """Compare only complete layouts. No mixing the best corner of different routes."""
    if not row["feasible"]:
        raise ValueError("Cannot rank a failed clock table")
    periods = math.prod(row["periods_ps"].values())
    area = row["area_um2"]
    criteria = {"tt": (row["periods_ps"]["tt"], periods, area), "throughput": (periods, area), "area": (area, periods),
                "efficiency": (periods * area**3, periods)}
    return (*criteria[objective], -min(row["margin_fs"].values()), row["layout"], row["mode"])


def best(rows, objective, mode=None):
    eligible = [r for r in rows if r["feasible"] and (not mode or r["mode"] == mode)]
    return min(eligible, key=lambda r: rank(r, objective), default=None)


def verify(out, row):
    stage, mode = out / row["layout"], row["mode"]
    key = row.get("tuning", mode)
    target = stage / f"{key}_vcs.json"
    settings = settings_path(stage, key)
    gate = (stage / "gate").resolve(strict=True)
    name = f"{gate.name}_{mode}_{os.urandom(4).hex()}"
    destination = BUILD / "gate" / name
    module = "gate.integrated" if mode == "integrated" else "gate.programmable"
    command = [*PYTHON, "-m", module, gate, name, settings, "--run"]
    print(f"  CAE VCS {row['layout']} {mode} {row['periods_ps']}", flush=True)
    try:
        run(command, stage / f"{key}_vcs.log", cwd=PHYSICAL)
    finally:
        if (destination / "result.json").exists():
            shutil.copyfile(destination / "result.json", target)
    return check_result(out, row, target, settings)


def check_result(out, row, target, settings):
    result = read(target)
    key = "integrated_sha256" if row["mode"] == "integrated" else "settings_sha256"
    gate = out / row["layout"] / "gate"
    if (result["settings"][key] != digest(settings) or
            result["settings"]["preflight_sha256"] != digest(gate / "manifest.json")):
        raise ValueError("Gate verification used different clock settings")
    manifest = read(gate / "manifest.json")
    table = read(settings)
    if not table["feasible"] or set(row["periods_ps"]) != set(TAGS):
        raise ValueError("Incomplete clock program")
    for tag in TAGS:
        point = table["scenarios"][tag]["point"]
        if (point["period_ps"], point["code"]) != (row["periods_ps"][tag], row["codes"][tag]):
            raise ValueError(f"{tag}: changed period or code")
    stage = gate.parent
    route_dir = stage / ("joint" if row["mode"] == "integrated" else "trial") / "route" / manifest["top"]
    hashes = table["sha256"] if row["mode"] == "integrated" else manifest["source_sha256"]
    if (row["routed_sha256"] != table["sha256"]["routed.v"]
            or any(digest(route_dir / f) != hashes[f] for f in ("routed.v", "routed.spef"))):
        raise ValueError("Routed design changed after clock selection")
    expected = {f"{tag}_{period}" for tag, period in row["periods_ps"].items()}
    if (not result["passed"] or result["exit_code"] or set(result["cases"]) != expected or
            not all(c["passed"] and c["words"] == 10000 and c["expected_latency"] == 2
                    and c["sha256"]["vectors.hex"] == digest(gate / "vectors.hex")
                    and c["top"] == manifest["top"] and len(c["pins"]) == len(manifest["captures"])
                    and all(pin["captures"] == 10000 for pin in c["pins"].values())
                    and c["other_epoch_mismatches"] > 0 and c["first_bad_launch"] is None
                    for c in result["cases"].values())):
        raise ValueError(f"Incomplete CAE verification in {target}")
    return dict(verified=True, logs=result["logs"], result=str(target.relative_to(out)),
                settings_sha256=digest(settings), words_per_corner=10000)


def plan_next(out, block, history, label, options, fixed):
    """Ask for a complete replacement plan on the unchanged original mapping."""
    proposal = out / "plans"
    proposal.mkdir(exist_ok=True)
    plan = proposal / f"{label}.json"
    report = proposal / f"{label}_estimate.json"
    table = "programmable_ocv.json" if options.ocv_ppm else "programmable.json"
    command = [*PYTHON, "-m", "balance.incremental", "--build", (history[0] / "trial").resolve(),
               "--top", block.top, "--time-limit", options.time_limit, "--strobe", STROBE,
               "--out", plan, "--table", history[-1] / table]
    index = int(label[5:])
    padding = None
    if options.ocv_ppm:
        # Try different allowances for error in the placement estimate.
        # The measured timing reserve stays the same for every route.
        padding = (30000, 0, 15000, 0)[(index - 1) % 4]
        command.extend(["--ocv-ppm", options.ocv_ppm, "--margin-ps", options.margin_ps,
                        "--padding-ppm", padding])
        joint = settings_path(history[-1], "integrated_ocv")
        if joint.is_file():
            command.extend(["--joint", joint])
    repair = len(history) > 1 and index % 4 == 0
    if repair:
        command.append("--repair")
    elif fixed:
        command.append("--fixed-only")
    for stage in history[1:]:
        command.extend(["--trial", (stage / "trial").resolve()])
    start = time.monotonic()
    with report.open("x") as output:
        code = run(command, proposal / f"{label}.log", cwd=EDA, stdout=output, allow=(1,))
    if code and not report.stat().st_size:
        raise subprocess.CalledProcessError(code, command)
    estimate = read(report)
    if estimate["parent"] != str((history[-1] / "trial").resolve()):
        raise ValueError("Planner used the wrong physical seed")
    if (code, estimate["status"], plan.is_file()) not in ((0, "proposal", True), (1, "no_proposal", False)):
        raise ValueError("Inconsistent planner result")
    print(f"  {label} {estimate['solver']} {estimate.get('reason', '')}", flush=True)
    attempt = dict(label=label, fixed_only=fixed and not repair, receiver_only=repair,
                   status=estimate["status"], solver=estimate["solver"],
                   elapsed_s=round(time.monotonic() - start, 3))
    if padding is not None:
        attempt["padding_ppm"] = padding
    return plan if not code else None, attempt


def evaluate(stage, options):
    rows = [measure(stage, options, strobe=clock) for clock in (None, STROBE)]
    for row in rows:
        print(f"  {stage.name} {row['mode']} TT/FF/SS "
              + "/".join(str(p or "—") for p in row["periods_ps"].values()) + " ps", flush=True)
    return rows


def search(out, block, options):
    history = [out / "original"]
    rows = evaluate(history[0], options)
    if not options.ocv_ppm:
        rows.extend(one_pass(out, block, options))
    attempts = []
    for i in range(1, options.iterations + 1):
        label = f"round{i}"
        # A phase-aware proposal can still win with a fixed clock. Keep the
        # fixed-only search for area comparisons and the nominal flow.
        fixed = i % 2 == 0 and (not options.ocv_ppm or options.objective == "area")
        plan, attempt = plan_next(out, block, history, label, options, fixed)
        attempts.append(attempt)
        if not plan:
            if len(attempts) >= 2 and attempts[-2]["status"] == "no_proposal":
                break
            continue
        stage = route(out, block, label, plan, history[-1])
        history.append(stage)
        rows.extend(evaluate(stage, options))
        if options.ocv_ppm:
            # Feed the actual clock branches into the next placement estimate.
            rows.append(integrate(stage, options))
        dump(out / "search.json", dict(rows=rows, attempts=attempts))
    return rows, attempts


def one_pass(out, block, options):
    """Keep the existing mixed solver's automatic SS repair in the candidate set."""
    from calibration import autotune
    stage = out / "original"
    trial = (stage / "trial").resolve()
    initial = autotune.generate(trial / "route" / block.top, (stage / "gate").resolve(), SENSOR,
                                launch_aware=True, step_ps=options.step_ps)
    if initial["feasible"]:
        return []
    ss = initial["scenarios"]["ss"]
    step = options.step_ps
    floor = max(ss[key] for key in ("min_period_ps", "directional_min_period_ps", "pulse_min_period_ps"))
    target = ss["point"]["period_ps"] if ss["point"] else (math.ceil(floor / step) + 2) * step
    slack = 0 if ss["point"] else step
    plan = out / "auto.json"
    command = [*PYTHON, "-m", "balance", "--build", trial, "--top", block.top, "--ss", target,
               "--strategy", "mixed", "--time-limit", options.time_limit, "--slack", slack, "--out", plan]
    log = out / "auto.log"
    with (out / "auto_estimate.json").open("x") as report:
        status = run(command, log, cwd=EDA, stdout=report, allow=(1, 2))
    if status:
        # The original CLI also uses argparse's error status for an infeasible model.
        if status != 2 or not any(s in log.read_text() for s in (
                "INFEASIBLE", "UNKNOWN", "no edits needed", "insufficient estimated", "pulse risk")):
            raise subprocess.CalledProcessError(status, command)
        print(f"  No one-pass proposal at {target} ps. See {log}", flush=True)
        return []
    return evaluate(route(out, block, "auto", plan), options)


def settings_path(stage, mode):
    if mode in ("integrated", "integrated_ocv", "retuned"):
        return stage / "joint" / f"{mode}.json"
    return stage / f"{mode}.json"


def check_interface(stage, table, row):
    """Only promote joint layouts that the controller can drain and sample."""
    if not row["feasible"]:
        return row
    from strobe.integrate.drain import bounds
    netlist = stage / "joint/route" / table["top"] / "routed.v"
    windows = {tag: bounds(table, netlist, tag) for tag in TAGS}
    for tag, w in windows.items():
        if (w["sample_after_ps"] >= w["sample_before_ps"] or w["drain_cycles"] > 4
                or w["input_after_ps"] >= w["input_before_ps"]):
            row["feasible"] = False
            row["errors"] = [*row["errors"], f"{tag}: unusable I/O window or drain length"]
    row["interface"] = windows
    return row


def joint_row(stage, elapsed, options=None):
    table = read(settings_path(stage, "integrated"))
    physical = read(stage / "physical.json")
    top = physical["trial"]["top"]
    hashes = table["sha256"]
    if (not table["integrated"] or top != table["top"] or
            hashes["trial.json"] != digest(stage / "trial/route" / top / "trial.json") or
            hashes["programmable.json"] != digest(stage / "programmable.json") or
            any(hashes[f] != digest(stage / "joint/route" / top / f) for f in ("routed.v", "routed.spef"))):
        raise ValueError(f"{stage}: joint timing does not match the trial and clock search")
    if options and options.ocv_ppm:
        from strobe.integrate.variation import generate
        table = generate(settings_path(stage, "integrated"), ocv_ppm=options.ocv_ppm,
                         margin_ps=options.margin_ps, step_ps=options.step_ps)
        dump(settings_path(stage, "integrated_ocv"), table)
    row = record(stage.name, "integrated", physical, table, table["area_delta_um2"])
    if options and options.ocv_ppm:
        row["tuning"] = "integrated_ocv"
    row.update(routed_sha256=hashes["routed.v"], joint_s=elapsed, original_feasible=table["original_feasible"])
    if row["area_um2"] != table["area_um2"]:
        raise ValueError("Inconsistent integrated area")
    return check_interface(stage, table, row)


def integrate(stage, options=None):
    start = time.monotonic()
    print(f"  Routing clock and datapath together for {stage.name}", flush=True)
    run([*PYTHON, "-m", "strobe.integrate", "--trial", (stage / "trial").resolve(),
         "--programmable", stage / "programmable.json", "--out", stage / "joint"],
        stage / "joint.log", cwd=PHYSICAL)
    row = joint_row(stage, round(time.monotonic() - start, 3), options)
    print(f"  {stage.name} integrated {row['periods_ps']} ps", flush=True)
    return row


def write_witnesses(folder, corners):
    """Keep both edge extremes even when neither is on the widest launch."""
    columns = ["corner", "code", "reason", "from_hex", "to_hex", "width_fs", "first_fs",
               "last_fs", "first_pin", "last_pin", "transitions", "glitches"]
    path = folder / "spice_pairs.csv"
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, columns, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for tag, source in corners.items():
            data = source.get("search", source)
            pairs = {}
            targets = [(f"width {i}", w) for i, w in enumerate(data["witnesses"], 1)]
            targets.extend((key, data[key]) for key in ("earliest", "latest"))
            for reason, row in targets:
                if not row:
                    continue
                pair = row["from_hex"], row["to_hex"]
                if pair in pairs:
                    pairs[pair]["reason"] += ", " + reason
                else:
                    pairs[pair] = dict(row, corner=tag, code=source["code"], reason=reason)
            writer.writerows(pairs.values())
    tmp.replace(path)


def simulate_width(out, report, corners, *, baseline=False, explore=4):
    """Screen a physical layout without invoking the remote gate simulator."""
    row = report["baseline" if baseline else "selected"]
    if not row or not row["feasible"]:
        raise ValueError("Width simulation needs a selected physical design")
    stage = out / row["layout"]
    key = row.get("tuning", row["mode"])
    settings = settings_path(stage, key)
    folder = stage if baseline else out / "selected"
    if not baseline and digest(settings) != digest(folder / "settings.json"):
        raise ValueError("Clock program changed before width simulation")
    clock = read(settings)
    if clock["sha256"]["routed.v"] != row["routed_sha256"]:
        raise ValueError("Width simulation requested a different layout")
    cmd = [*PYTHON, "-m", "width", stage / "gate", "--settings", settings, "--explore", explore]
    for tag in corners:
        cmd.extend(["--corner", tag])
    path = folder / "wave_width.json"
    pending = folder / "wave_width.tmp.json"
    pending.unlink(missing_ok=True)
    run([*cmd, "--output", pending], folder / "wave_width.log", cwd=EDA)
    result = read(pending)["corners"]
    if set(result) != set(corners):
        raise ValueError("Width simulation returned the wrong corners")
    widths = {}
    failures = {}
    for tag in corners:
        data = result[tag]
        continuous = data["continuous"]
        point = clock["scenarios"][tag]["point"]
        if (continuous["period_fs"] != 1000 * point["period_ps"] or data["code"] != point["code"]
                or continuous["capture_cycles"] != 2 or data["words"] != 10000
                or continuous["captures"] != 10000 * len(data["receivers"])):
            raise ValueError(f"{tag}: wrong width stream or capture setting")
        if continuous["sample_errors"]:
            failures[tag] = continuous["first_sample_error"]
        trials = data["search"] if explore else data
        width = dict(observed_width_fs=trials["observed_width_fs"], pooled_width_fs=trials["pooled_width_fs"],
                     bound_width_fs=data["bound_width_fs"], exhaustive=trials.get("exhaustive", False))
        if not 0 <= width["observed_width_fs"] <= width["pooled_width_fs"] <= width["bound_width_fs"]:
            raise ValueError(f"{tag}: inconsistent receiver width or SDF bound")
        widths[tag] = dict(width, sample_errors=continuous["sample_errors"])
        print(f"  {row['layout']} {tag.upper()} wave width (ps)  "
              f"worst launch {width['observed_width_fs'] / 1000:.3f}  "
              f"pooled {width['pooled_width_fs'] / 1000:.3f}  "
              f"SDF bound {width['bound_width_fs'] / 1000:.3f}  "
              f"sample errors {continuous['sample_errors']}", flush=True)
    write_witnesses(folder, result)
    pending.replace(path)
    row["width"] = dict(result=str(path.relative_to(out)), settings_sha256=digest(settings),
                        corners=widths, first_errors=failures)
    dump(out / "comparison.json", report)
    return failures


def finalize(out, rows, attempts, options):
    # A standalone macro estimate is only a proposal. The joint tree changes
    # the clock leaves, slew and even which data paths limit the design.
    candidates = [r for r in rows if r["mode"] in ("fixed", "integrated") and r["layout"] != "baseline"]
    selected = best(candidates, options.objective)
    report = dict(top=read(out / "inputs.json")["top"], objective=options.objective,
                  step_ps=options.step_ps, margin_ps=options.margin_ps, attempts=attempts,
                  ocv_ppm=getattr(options, "ocv_ppm", 0), rows=rows, selected=selected, verified=False)
    if (out / "baseline").is_dir():
        legacy = read(out / "baseline/legacy.json")
        report["legacy_periods_ps"] = {
            t: (legacy["scenarios"][t]["point"] or {}).get("period_ps") for t in TAGS}
        report["baseline"] = next(r for r in rows if r["layout"] == "baseline" and r["mode"] == "fixed")
    dump(out / "comparison.json", report)
    if not selected:
        print(f"No all-corner layout passed. See {out / 'comparison.json'}")
        return report
    if getattr(options, "width_corners", None):
        report["width_corners"] = options.width_corners
        report["explore"] = options.explore
    publish_screened(out, report)
    if report.get("width_corners") and report.get("baseline", {}).get("feasible"):
        simulate_width(out, report, report["width_corners"], baseline=True, explore=report["explore"])
    return report


def publish(out, report):
    selected = report["selected"]
    stage = out / selected["layout"]
    mode = selected["mode"]
    settings = settings_path(stage, selected.get("tuning", mode))
    folder = stage / ("joint" if mode == "integrated" else "trial") / "route" / report["top"]
    final = out / "selected"
    final.mkdir()
    (final / "route").symlink_to(folder, target_is_directory=True)
    shutil.copyfile(settings, final / "settings.json")
    plan = stage / "trial" / report["top"] / "plan.json"
    if plan.exists():
        shutil.copyfile(plan, final / "plan.json")
    if mode == "integrated":
        if "interface" not in selected:
            check_interface(stage, read(settings), selected)
            if not selected["feasible"]:
                raise ValueError("Selected layout has no usable interface")
        dump(final / "interface.json", selected["interface"])
        for source in ("wave_clock.sv", "strobe/wave_strobe_control.sv"):
            shutil.copy(ARRAY / "calibration" / source, final)
        with (final / "wave_strobe_presets.sv").open("x") as output:
            run([*PYTHON, ARRAY / "calibration/strobe/export.py", settings, folder / "routed.v"],
                final / "export.log", stdout=output)
    print(f"Selected {stage.name} {mode}, {selected['periods_ps']} ps, "
          f"{selected['area_um2']} µm² in {final}", flush=True)



def retune(out, row, failed):
    """Try one larger timing reserve on each failing corner of a joint layout."""
    if row["mode"] != "integrated" or row.get("tuning") == "retuned":
        return None
    from calibration.programmable import program
    stage = out / row["layout"]
    source = settings_path(stage, row.get("tuning", "integrated"))
    table = read(source)
    for tag in failed:
        scenario = table["scenarios"][tag]
        prior = scenario["point"]
        replacement = max((code["closest"] for code in scenario["codes"]),
                          key=lambda point: (point["margin_fs"], -point["period_ps"]))
        if not replacement["passed"] or replacement["margin_fs"] <= prior["margin_fs"]:
            return None
        scenario["point"] = replacement
        scenario["codes"][replacement["code"]]["point"] = replacement
    if table["sha256"]["sensor.json"] != digest(SENSOR):
        raise ValueError("Sensor changed during timing recovery")
    table = program(table, read(SENSOR))
    if not table["feasible"]:
        return None
    table["replaces_sha256"] = digest(source)
    dump(settings_path(stage, "retuned"), table)
    candidate = record(stage.name, "integrated", read(stage / "physical.json"), table, table["area_delta_um2"])
    candidate.update(routed_sha256=table["sha256"]["routed.v"], tuning="retuned")
    return check_interface(stage, table, candidate)


def mismatch(target, settings):
    if not target.is_file():
        return {}
    result = read(target)
    key = "integrated_sha256" if read(settings).get("integrated") else "settings_sha256"
    if result["passed"] or result["settings"][key] != digest(settings):
        return {}
    return {case.split("_")[0]: check["first_bad_launch"] for case, check in result["cases"].items()
            if not check["passed"] and check.get("first_bad_launch") is not None}


def reject(out, report, bad, source, target, exit_code=None):
    """Archive a failing choice before trying a different corner setting or route."""
    row = report["selected"]
    key = row.get("tuning", row["mode"])
    failed = report.setdefault("rejected", [])
    folder = out / f"rejected_{len(failed) + 1}"
    (out / "selected").rename(folder)
    if target.parent == out / "selected":
        target = folder / target.name
        for field in ("stress", "width"):
            if field in row:
                row[field]["result"] = str((folder / Path(row[field]["result"]).name).relative_to(out))
    failed.append(dict(layout=row["layout"], tuning=key, source=source, mismatch=bad,
                       exit_code=exit_code, result=str(target.relative_to(out))))
    print(f"  Rejecting {row['layout']} {key} after {source} mismatch {bad}", flush=True)
    replacement = retune(out, row, bad)
    if replacement:
        report["rows"].append(replacement)
    rejected = {(r["layout"], r["tuning"]) for r in failed}
    choices = [r for r in report["rows"] if r["layout"] != "baseline"
               and r["mode"] in ("integrated", "fixed")
               and (r["layout"], r.get("tuning", r["mode"])) not in rejected]
    report["selected"] = best(choices, report["objective"])
    dump(out / "comparison.json", report)
    return report["selected"] is not None


def check_stress(out, report):
    row = report["selected"]
    stage = out / row["layout"]
    settings = settings_path(stage, row.get("tuning", row["mode"]))
    table = read(settings)
    for name in ("ocv_ppm", "step_ps", "margin_ps"):
        if table[name] != report[name]:
            raise ValueError(f"Selected settings use a different {name}")
    if not table["feasible"] or not table["sample_at_edge"] or table["skew_ps"] != 20:
        raise ValueError("Expected an edge-sampled variation program with 20 ps skew")
    for tag in TAGS:
        point = table["scenarios"][tag]["point"]
        if (not point or min(point["margins_fs"].values()) != point["margin_fs"]
                or point["margin_fs"] != row["margin_fs"][tag]
                or point["margin_fs"] < 1000 * report["margin_ps"]):
            raise ValueError(f"{tag}: selected settings miss the timing reserve")
    return stage, settings


def simulate_stress(out, report):
    """Reject any observed wrong bit or setup/hold violation on the full stream."""
    row = report["selected"]
    stage, settings = check_stress(out, report)
    path = out / "selected/stress.json"
    status = run([*PYTHON, "-m", "width.stress", (stage / "gate").resolve(), "--settings", settings,
                  "--ppm", report["ocv_ppm"], "--samples", 4, "--output", path],
                 path.with_suffix(".log"), cwd=EDA, allow=(1,))
    data = read(path)
    if (data["settings_sha256"] != digest(settings) or data["ppm"] != report["ocv_ppm"]
            or data["manifest_sha256"] != digest(stage / "gate/manifest.json")
            or data["skew_ps"] != 20 or set(data["corners"]) != set(TAGS)):
        raise ValueError("Stress replay used different settings, corners or preflight")
    required = {"nominal", "slow", "fast", "setup", "hold", "slow_rise", "slow_fall"}
    required.update(f"sample_{i}" for i in range(4))
    if row["mode"] == "integrated":
        required.update(("strobe_setup", "strobe_hold"))
    failures = {}
    captures = 10000 * len(read(stage / "gate/manifest.json")["captures"])
    for tag, corner in data["corners"].items():
        tests = corner["runs"]
        if (corner["words"] != 10000 or corner["code"] != row["codes"][tag]
                or tests["nominal"]["period_ps"] != row["periods_ps"][tag]
                or any(r["captures"] != captures for r in tests.values())
                or not required.issubset(tests)):
            raise ValueError(f"{tag}: incomplete stress replay")
        failed = [k for k, r in tests.items() if r["sample_errors"] or r["aperture_errors"]]
        if failed:
            failures[tag] = failed
    if bool(status) != bool(failures) or data["passed"] == bool(failures):
        raise ValueError("Inconsistent stress replay status")
    row["stress"] = dict(result=str(path.relative_to(out)), sha256=digest(path),
                         settings_sha256=digest(settings), passed=data["passed"])
    dump(out / "comparison.json", report)
    print(f"  Stress replay at ±{data['ppm']/10000:g}% with {len(required)} profiles per corner, "
          f"{'failed' if failures else 'passed'}", flush=True)
    return failures


def publish_screened(out, report):
    while True:
        publish(out, report)
        if report.get("ocv_ppm"):
            bad = simulate_stress(out, report)
            if bad:
                if not reject(out, report, bad, "stress", out / "selected/stress.json"):
                    raise ValueError("No remaining layout after variation stress failures")
                continue
        if not report.get("width_corners"):
            return
        bad = simulate_width(out, report, report["width_corners"], explore=report["explore"])
        if not bad:
            return
        if not reject(out, report, bad, "CPU", out / "selected/wave_width.json"):
            raise ValueError("No remaining layout after local sample failures")


def validate(out, report):
    selected = report["selected"]
    if report["verified"]:
        report["verified"] = False
        dump(out / "comparison.json", report)
    if not selected:
        raise ValueError("No passing settings to verify")
    todo = [selected]
    if report.get("baseline", {}).get("feasible"):
        todo.insert(0, report["baseline"])
    while todo:
        row = todo.pop(0)
        stage, key = out / row["layout"], row.get("tuning", row["mode"])
        settings = settings_path(stage, key)
        if row is report["selected"] and (digest(settings) != digest(out / "selected/settings.json")
                or digest(out / "selected/route/routed.v") != row["routed_sha256"]):
            raise ValueError("Selected timing table changed")
        if row is report["selected"] and report.get("ocv_ppm"):
            check_stress(out, report)
            stress = row["stress"]
            if (not stress["passed"] or stress["settings_sha256"] != digest(settings)
                    or stress["sha256"] != digest(out / "selected/stress.json")):
                raise ValueError("Missing or changed stress replay")
        target = stage / f"{key}_vcs.json"
        try:
            if target.is_file() and read(target)["passed"]:
                row["vcs"] = check_result(out, row, target, settings)
            elif mismatch(target, settings):
                raise subprocess.CalledProcessError(read(target)["exit_code"], ["prior CAE gate check"])
            else:
                row["vcs"] = verify(out, row)
        except subprocess.CalledProcessError as exc:
            bad = mismatch(target, settings)
            if not bad or row is not report["selected"]:
                raise
            if not reject(out, report, bad, "CAE", target, exc.returncode):
                raise
            publish_screened(out, report)
            todo.append(report["selected"])
        dump(out / "comparison.json", report)
    report["verified"] = True
    if report.get("baseline", {}).get("vcs"):
        base = report["baseline"]
        win = report["selected"]
        gains = {t: base["periods_ps"][t] / win["periods_ps"][t] - 1 for t in TAGS}
        area = win["area_um2"] / base["area_um2"] - 1
        report["change"] = dict(throughput_fraction=gains, area_fraction=area)
        print("  Throughput vs fixed TT/FF/SS " + "/".join(f"{g:+.1%}" for g in gains.values())
              + f", cell area {area:+.1%}")
    dump(out / "comparison.json", report)
    print(f"Verified {report['top']} at TT/FF/SS, 10,000 launches each. See {out / 'comparison.json'}",
          flush=True)


def design(out, name, options):
    out.mkdir()
    if options.benchmark is not None:
        block, plan = example(out, name, options.core_um)
    else:
        block = inputs(out, options.rtl, options.manifest, options.vectors, options.top, options.core_um)
        plan = None
    print(f"Checked {block.top}, {block.widths[0]} launch and {block.widths[1]} capture bits", flush=True)
    if options.check_only:
        return True
    route(out, block, "original")
    controls = []
    if plan:
        controls = evaluate(route(out, block, "baseline", plan), options)
    if options.plan:
        rows = evaluate(route(out, block, "round1", options.plan, out / "original"), options)
        attempts = [dict(label="round1", status="replay", plan_sha256=digest(options.plan))]
    elif options.replay:
        # The archived incremental winners each have exactly one physical seed.
        archive = LAB / "reports/waveflow"
        if name == "dot4compact":
            saved = read(archive / "variation/results.json")
            label = "round1"
            proposal = archive / "variation/plan.json"
        else:
            saved = read(archive / "results.json")[name]
            label = saved["selected"]["layout"]
            proposal = archive / "plans" / f"{name}.json"
        if digest(proposal) != saved["plan_sha256"] or label not in ("round1", "auto"):
            raise ValueError("Replay requires the archived first-round or one-pass plan")
        seed = out / "original" if label == "round1" else None
        rows = evaluate(route(out, block, label, proposal, seed), options)
        attempts = [dict(label=label, status="replay")]
    else:
        rows, attempts = search(out, block, options)
    rows = controls + rows
    integrated = {r["layout"] for r in rows if r["mode"] == "integrated"}
    for row in rows.copy():
        if row["mode"] != "programmable" or row["layout"] in integrated:
            continue
        # Global phase can only move endpoints. Still route near misses
        # because the joint clock tree can change a failing aperture.
        if row["layout"] == "baseline" and options.ocv_ppm:
            continue
        if row["layout"] == "original" and not row["feasible"]:
            continue
        rows.append(integrate(out / row["layout"], options))
    report = finalize(out, rows, attempts, options)
    if not report["selected"]:
        return False
    if not options.prepare_only:
        validate(out, report)
    return True


def retime(out, options):
    """Recheck existing clock trees in a new directory without changing any inputs."""
    source = options.retime.resolve(strict=True)
    prior = read(source / "comparison.json")
    out.mkdir()
    for filename in ("inputs.json", "frontend.json"):
        if (source / filename).exists():
            shutil.copyfile(source / filename, out / filename)
    rows = []
    for label in dict.fromkeys(r["layout"] for r in prior["rows"]):
        if not label or Path(label).name != label or label == "..":
            raise ValueError("Invalid layout name")
        stage = out / label
        stage.mkdir()
        for filename in ("gate", "trial", "physical.json", "programmable.json"):
            (stage / filename).symlink_to((source / label / filename).resolve(strict=True))
        rows.extend(evaluate(stage, options))
        joint = source / label / "joint"
        if (joint / "integrated.json").is_file():
            (stage / "joint").mkdir()
            for filename in ("route", "integrated.json"):
                (stage / "joint" / filename).symlink_to((joint / filename).resolve(strict=True))
            rows.append(joint_row(stage, 0, options))
            print(f"  {label} integrated {rows[-1]['periods_ps']} ps", flush=True)
    report = finalize(out, rows, [dict(status="retimed", source=str(source))], options)
    if report["selected"] and not options.prepare_only:
        validate(out, report)
    return bool(report["selected"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--rtl", type=Path, help="SystemVerilog file with one clk and a registered _wave top")
    source.add_argument("--benchmark", choices=(*EXAMPLES, "dot4compact"), nargs="*",
                        help="compare with saved plans (default small_hd, binary_dot and dot4csa)")
    source.add_argument("--width", type=Path, help="simulate wave widths from a prepared design, no CAE")
    source.add_argument("--retime", type=Path, help="apply variation to existing routes in a fresh run")
    source.add_argument("--verify", type=Path, help="run CAE on a prepared design directory")
    parser.add_argument("--replay", action="store_true", help="use archived winning plans with --benchmark")
    parser.add_argument("--plan", type=Path, help="replay a saved plan on the original route with --rtl")
    width = parser.add_mutually_exclusive_group()
    width.add_argument("--corner", action="append", choices=TAGS, help="width simulation corner, repeat for more")
    width.add_argument("--skip-width", action="store_true", help="omit the local SDF width screen")
    parser.add_argument("--explore", type=int, default=4,
                        help="additional 4096-transition search batches per corner, default 4")
    parser.add_argument("--top", help="select one _wave top when several are present")
    parser.add_argument("--manifest", type=Path, help="port manifest for supplied answers")
    parser.add_argument("--vectors", type=Path, help="10,000 custom words with expected outputs")
    parser.add_argument("--iterations", type=int, default=3, help="maximum incremental plans per block")
    parser.add_argument("--time-limit", type=int, default=12, help="seconds per CP-SAT search")
    parser.add_argument("--core-um", type=int, default=130)
    parser.add_argument("--robust", action="store_true", help="optimize for ±5%% variation and 25 ps reserve")
    parser.add_argument("--ocv-ppm", type=int, help="symmetric local variation in ppm, implies --robust")
    parser.add_argument("--step-ps", type=int, help="period step in ps, default 100 or 10 under variation")
    parser.add_argument("--margin-ps", type=int, help="reserve in ps, default 0 or 25 under variation")
    parser.add_argument("--objective", choices=("throughput", "area", "efficiency", "tt"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-only", action="store_true", help="stop after preparing inputs")
    mode.add_argument("--prepare-only", action="store_true", help="stop after routing and checking timing")
    opts = parser.parse_args()
    if opts.ocv_ppm is not None and not 0 < opts.ocv_ppm < 1000000:
        parser.error("--ocv-ppm must be in 1..999999")
    opts.ocv_ppm = opts.ocv_ppm or (50000 if opts.robust or opts.retime else 0)
    if opts.ocv_ppm and (opts.verify or opts.width or opts.check_only):
        parser.error("use --retime to change the variation budget of an existing design")
    if opts.retime and opts.check_only:
        parser.error("--retime needs routed inputs")
    if opts.step_ps is None:
        opts.step_ps = 10 if opts.ocv_ppm else 100
    if opts.margin_ps is None:
        opts.margin_ps = 25 if opts.ocv_ppm else 0
    opts.objective = opts.objective or ("tt" if opts.ocv_ppm else "throughput")
    if bool(opts.manifest) != bool(opts.vectors) or ((opts.top or opts.manifest) and not opts.rtl):
        parser.error("use --manifest and --vectors together with --rtl, and --top only with --rtl")
    if (min(opts.iterations, opts.core_um, opts.time_limit) < 1 or opts.margin_ps < 0 or
            not 2 <= opts.step_ps <= 25600 or opts.step_ps % 2):
        parser.error("use positive search and core settings, nonnegative margin and even 2..25600 ps grid")
    if opts.plan and (not opts.rtl or opts.check_only or not opts.plan.is_file()):
        parser.error("--plan requires an existing file, --rtl and physical routing")
    if opts.plan:
        opts.plan = opts.plan.resolve()
    if opts.replay and opts.benchmark is None:
        parser.error("--replay requires --benchmark")
    if opts.explore < 0:
        parser.error("--explore must be nonnegative")
    if opts.width and (opts.prepare_only or opts.check_only or opts.skip_width):
        parser.error("--width uses an existing prepared design")
    if opts.verify and (opts.corner or opts.skip_width):
        parser.error("use --width to resimulate an existing design")
    opts.width_corners = [] if opts.skip_width else list(dict.fromkeys(opts.corner or TAGS))
    if opts.verify and (opts.prepare_only or opts.check_only):
        parser.error("--verify needs a prepared directory and runs CAE")
    try:
        if opts.width:
            out = opts.width.resolve(strict=True)
            report = read(out / "comparison.json")
            simulate_width(out, report, opts.width_corners, explore=opts.explore)
            if report.get("baseline", {}).get("feasible"):
                simulate_width(out, report, opts.width_corners, baseline=True, explore=opts.explore)
            print(f"Saved {out / 'selected/wave_width.json'}")
            return 0
        if opts.verify:
            out = opts.verify.resolve(strict=True)
            validate(out, read(out / "comparison.json"))
            return 0
        (LAB / "build").mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="waveflow_", dir=LAB / "build"))
        print(f"Run directory {folder}", flush=True)
        if not opts.check_only:
            tools()
            if opts.retime:
                return int(not retime(folder / "design", opts))
            if not (opts.replay or opts.plan):
                run([*PYTHON, "-c", "from ortools.sat.python import cp_model"], folder / "dependencies.log")
        names = (opts.benchmark or EXAMPLES) if opts.benchmark is not None else ["design"]
        passed = [design(folder / name, name, opts) for name in dict.fromkeys(names)]
        return int(not all(passed))
    except subprocess.CalledProcessError as exc:
        print(exc, file=sys.stderr)
        return exc.returncode if exc.returncode > 0 else 128 - exc.returncode
    except (ValueError, OSError, TypeError, KeyError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
