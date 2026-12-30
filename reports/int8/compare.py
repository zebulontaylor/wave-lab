"""Recompute the routed INT8 comparison from saved timing, activity and gate logs."""
import argparse
import json
from math import isclose
from pathlib import Path
import re
import sys
import tarfile
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
PHYSICAL = LAB.parent / "wave-physical"
ARRAY = LAB.parent / "wave-array"
sys.path[:0] = [str(PHYSICAL), str(LAB / "scripts")]

import vcs
from int8 import overlap, pair, power, pulses, timing, transient
from int8.build import LIB, digest, generic_exhaustive, region


def read(path):
    return json.loads(path.read_text())


def require(condition, label):
    if not condition:
        raise ValueError(f"inconsistent INT8 evidence: {label}")


def log_ok(folder, marker):
    text = (folder / "summary.log").read_text()
    require(f"VCS {vcs.BASELINE} " in text and marker in text.splitlines()
            and "Regression exit code 0" in text
            and text.splitlines()[-1] == "Log transfer exit code 0, validation exit code 0", folder)


def gate(folder, route, plan, period, words):
    info = read(folder / "manifest.json")
    latency, acc_bits = power.route_shape(route)
    require(info.get("latency", 5) == latency and info.get("acc_bits", 32) == acc_bits, "gate interface")
    log_ok(folder, f"PASS power_tb period_ps={period} checked={power.MATRICES}")
    require(info["period_ps"] == period and info["variant"] == route.name, folder)
    for name, expected in info["sha256"].items():
        require(expected == digest(folder / name), name)
    for name in ("routed.v", "routed.spef", "timing.json"):
        require(info["source_sha256"][name] == digest(route / name), name)
    if plan:
        require(info["source_sha256"]["pulses.json"] == digest(folder / "pulses.json"), folder)
    trial, = re.findall(r"build/gate/([\w.-]+)/power.sdf", (folder / "inputs.sha256").read_text())
    vcs.check_annotation((folder / "compile.log").read_text(), {f"../gate/{trial}/power.sdf": "power_tb.dut"})
    require(digest(folder / "routed.v") == digest(route / "routed.v"), "routed netlist")
    require((folder / "vectors.hex").read_text().splitlines() == words, "stimuli")
    results = power.expected_results(words, latency)
    require((folder / "results.log").read_text().lower().splitlines() == results, "gate results")
    cells = power.inventory(folder / "routed.v")
    roots = power.pulse_roots(plan) if plan else {}
    return power.read_activity(folder, cells, roots, period, latency)


def clock(folder):
    route = read(folder / "timing.json")
    power.check_annotation(folder / "annotation.rpt")
    for name in ("limits.rpt", "min_period.rpt", "drc.rpt", "antenna.rpt"):
        require(not (folder / name).read_text().strip(), name)
    for name, expected in route["sha256"].items():
        if name != LIB:
            path = folder.parent / "rtl" / name if name.endswith(".sv") else folder / name
            require(digest(path) == expected, name)
    area, cells = timing.area(folder)
    require(area == route["area"], "cell inventory")
    flops = {name for name, kind in cells.items() if kind.startswith("dfxtp_")}
    captures = set((folder / "pulse_receivers.txt").read_text().split())
    static = timing.limits(folder, flops, captures)
    saved = route["static"]
    require(saved["min_period_ps"] == static["min_period_ps"]
            and saved["pulse_width"] == static["pulse_width"]
            and saved["clock_load_ff"] == static["clock_load_ff"], "clock limits")
    for key, path in static["paths"].items():
        require(path.items() <= saved["paths"][key].items(), key)
    return route


def pulse_plan(folder, route, period):
    plan = read(folder / "pulses.json")
    require(plan["passed"] and plan["period_ps"] == period, "pulse period")
    for filename in (LIB, "routed.v", "routed.spef"):
        require(plan["sha256"][filename] == route["sha256"][filename], filename)
    require(plan["sha256"]["probe.json"] == digest(pulses.PROBE), "relay probe")
    stages = plan["stages"]
    require([len(b["relays"]) for b in stages] == [92, 64], "relay counts")
    require(pulses.check(plan) == {r["name"]: r["slack_ps"] for b in stages for r in b["relays"]},
            "pulse margins")
    fit = pulses.choose(stages, plan["launches"], plan["clock_width"], period)
    for field in ("min_period_ps", "phases_ps", "widths_ps", "eval_ps", "eval_width_ps", "scalar_read_ps",
                  "q_hold_min_period_ps", "require_q_hold", "extra_guard_ps"):
        require(fit[field] == plan[field], field)
    return plan


def check_transient(root, folder, plan):
    probe = read(folder / "transient/results.json")
    require(probe["passed"] and probe["fixed_read"] and probe["read_ps"] == plan["scalar_read_ps"]
            and probe["period_ps"] == plan["period_ps"] and probe["pe"] == 3
            and probe["pairs"] == [list(pair) for pair in transient.PAIRS]
            and probe["observed_words"] == [(a*b) & 65535 for a, b in transient.PAIRS], "PE transient")
    require(probe["meta_sha256"] == digest(folder / "transient/meta.json")
            and probe["sha256"]["run.sp"] == digest(folder / "transient/run.sp"), "SPICE deck")
    sources = {name: root / "surf" / name for name in ("routed.v", "routed.spef", "cells.tsv", "mapped.json")}
    sources["design.json"] = root / "kernel/design.json"
    sources["pulses.json"] = folder / "pulses.json"
    for name, path in sources.items():
        require(probe["route_sha256"][name] == digest(path), name)


def energy_per_launch(root, folder, route, plan, period, words, energy):
    measured, rises = gate(folder, route, plan, period, words)
    model = power.recount.power_summary(folder, measured, power.CYCLES, period, power.VDD)
    pj = model["pj_per_result"]
    if plan:
        check_transient(root, folder, plan)
        terms = power.relay_energy(folder, plan, measured, rises)
        pj += terms["relay_bias_pj"] + terms["relay_intrinsic_pj"]
        for key, value in terms.items():
            require(isclose(value, energy[key]), key)
    require(isclose(pj, energy["pj_per_outer_product"]), "power")
    for key, sha in energy["sha256"].items():
        require(sha == digest(folder / key), key)
    return pj


def pair_result(root, label, area, pj):
    single = root / label
    folder = root / "pair" / label
    info = read(folder / "manifest.json")
    period = info["period_ps"]
    log_ok(folder, f"PASS power_tb period_ps={period} checked={2 * power.MATRICES}")
    trial, = re.findall(r"build/gate/([\w.-]+)/power.sdf", (folder / "inputs.sha256").read_text())
    scopes = [(f"../gate/{trial}/power.sdf", f"power_tb.dut.lane{i}") for i in range(2)]
    vcs.check_annotation((folder / "compile.log").read_text(), scopes)
    # Recreate both copies from the exact checked single-lane SDF and netlist.
    with TemporaryDirectory() as tmp:
        generated = pair.prepare(single, trial, Path(tmp))
        expected = read(generated / "manifest.json")
        expected["source_trial"] = info["source_trial"]
        require(info == expected, "pair inputs")
        for name in power.FILES:
            (folder / name).write_bytes((generated / name).read_bytes())
    pair.check_results(folder)
    return dict(lane_ps=period, interval_ps=period / 2, gmac_s=8000/period,
                matrices_million_s=2e6/(period*power.LENGTH), cell_um2=2*area,
                total_mw=2000*pj/period, pj_mac=pj/4)


def compare(root):
    kernel = root / "kernel"
    proof = read(kernel / "proof.json")
    for name in ("ref.blif", "mapped.blif", "cec.log"):
        require(proof["sha256"][name] == digest(kernel / name), name)
    exhaustive = generic_exhaustive.prove(kernel, "ref.blif", "mapped.blif")
    require(exhaustive["assignments"] == 65536, "multiplier inputs")
    energy = read(root / "energy.json")
    period = energy["period_ps"]
    latency = energy["latency"]
    acc_bits = energy.get("acc_bits", 32)
    markers = {(5, 32): "PASS int8_tb cycles=272166 matrices=1186",
               (12, 32): "PASS int8_tb cycles=272180 matrices=1186",
               (17, 24): "PASS int8_fast_tb cycles=12619 matrices=1190"}
    marker = markers[latency, acc_bits]
    require((energy["cycles"], energy["macs_per_cycle"], energy["length"], energy["voltage"]) ==
            (power.CYCLES, 4, power.LENGTH, power.VDD), "traffic")
    words = power.vectors(acc_bits)
    for mode in ("rtl", "mapped"):
        log_ok(root / mode, marker)
        for line in (root / mode / "inputs.sha256").read_text().splitlines():
            sha, path = line.split()
            src = root / ("mapped" if path == "build/int8/region.sv" else "rtl") / Path(path).name
            require(sha == digest(src), path)
            if acc_bits == 24 and src.parent.name == "rtl":
                require(sha == digest(ARRAY / path), path)
    results = {}
    interleaved = {}
    for name in ("pipe", "surf"):
        folder = root / name
        circuit, _ = region(kernel, name == "surf")
        require(circuit == (folder / "region.v").read_text(), "multiplier netlist")
        route = clock(folder)
        require(power.route_shape(folder) == (latency, acc_bits), "timing interface")
        limits = route["static"]
        area = route["area"]
        plan = pulse_plan(folder, route, period) if name == "surf" else None
        pj = energy_per_launch(root, folder, folder, plan, period, words, energy[name])
        peak_pj = pj
        minimum = max(limits["min_period_ps"], plan["min_period_ps"] if plan else 0)
        selected = 100 * ((minimum + 99) // 100)
        require(selected <= period, "STA period")
        if selected < period:
            require(name == "surf", "baseline grid point")
            fast = root / "fast"
            fast_plan = pulse_plan(fast, route, selected)
            peak_pj = energy_per_launch(root, fast, folder, fast_plan, selected, words, read(fast / "energy.json"))
        if acc_bits == 24:
            interleaved[name] = pair_result(root, name, area["cell_um2"], pj)
            if name == "surf":
                target = root / "target"
                target_plan = pulse_plan(target, route, 3200)
                require(minimum <= 3200, "target period")
                target_pj = energy_per_launch(root, target, folder, target_plan, 3200,
                                              words, read(target / "energy.json"))
                interleaved["target"] = pair_result(root, "target", area["cell_um2"], target_pj)
                interleaved["fast"] = pair_result(root, "fast", area["cell_um2"], peak_pj)
                bounds = overlap.analyze(target_plan)
                require(bounds["fixed"]["2"]["min_period_ps"] == target_plan["min_period_ps"],
                        "overlap period")
        results[name] = dict(cell_um2=area["cell_um2"], clock_load_ff=limits["clock_load_ff"],
                             min_ps=minimum, tested_ps=selected, gmac_s=4000/selected,
                             matrices_million_s=1e6/(selected*power.LENGTH),
                             last_to_output_ns=latency*selected/1000,
                             peak_mw=1000*peak_pj/selected, peak_pj_mac=peak_pj/4,
                             matched_mw=1000*pj/period, matched_pj_mac=pj/4)
    require(read(root / "pipe/timing.json")["area"]["core_um2"] == area["core_um2"], "floorplan")
    delta = {key: 100*(results["surf"][key]/value-1) for key, value in results["pipe"].items()}
    report = dict(matched_ps=period, latency_cycles=latency, **results, change_pct=delta)
    if acc_bits == 24:
        report.update(acc_bits=acc_bits, two_lanes=interleaved, single_lane_bounds=bounds)
    return report


def record(args, dest, pairs):
    build, rtl, mapped, pipe, surf, fast = args
    measured = build / "power" / f"{pipe.name}_{surf.name}"
    with tarfile.open(dest, "x:xz", preset=3) as archive:
        def add(source, target, files):
            for file in files.split():
                archive.add((source / file).resolve(), arcname=str(Path(target) / file))
        add(measured, ".", "energy.json")
        add(measured / "fast", "fast", "energy.json power.rpt instances.rpt caps.tsv")
        add(build / "mul/physical/attempt_0", "kernel", "design.json proof.json mapped.v interface.json "
            "mapped.blif ref.blif cec.log exhaustive.log")
        add(build / "route/surf", "surf", "mapped.json")
        for label, run in (("rtl", rtl), ("mapped", mapped)):
            add(run, label, "summary.log inputs.sha256")
        for line in (rtl / "inputs.sha256").read_text().splitlines():
            sha, path = line.split()
            source = next(p for p in (rtl / Path(path).name, build / "inputs" / path, ARRAY / path)
                          if p.is_file() and digest(p) == sha)
            add(source.parent, "rtl", source.name)
        add(mapped, "mapped", "region.sv")
        runs = {"pipe": pipe, "surf": surf, "fast": fast}
        if pairs:
            runs["target"] = pairs[0]
            add(measured / "target", "target", "energy.json power.rpt instances.rpt caps.tsv")
            add(pair.WRAPPER.parent, "rtl", pair.WRAPPER.name)
            for label, run in zip(runs, pairs[1:], strict=True):
                add(run, "pair/" + label, "manifest.json compile.log inputs.sha256 power.log summary.log results.log")
        for label, run in runs.items():
            add(run, label, " ".join(power.FILES) + " manifest.json compile.log inputs.sha256 "
                "power.log summary.log results.log")
            if label != "pipe":
                base = build / {"fast": "fast", "target": "paired"}.get(label, ".")
                add(base / "route/surf", label, "pulses.json")
                add(base / "transient", label + "/transient", "results.json meta.json run.sp run.log")
            if label in ("pipe", "surf"):
                add(build / "route" / label, label,
                    "timing.json mapped.v cells.tsv region.v relay.lib paths.tsv clock_width.rpt "
                    "clock_caps.tsv pulse_receivers.txt critical.rpt openroad.log routed.spef routed.def "
                    "annotation.rpt limits.rpt min_period.rpt drc.rpt antenna.rpt")
                add(measured / label, label, "power.rpt instances.rpt caps.tsv")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", nargs=6, type=Path, metavar=("BUILD", "RTL", "MAPPED", "PIPE", "SURF", "FAST"))
    parser.add_argument("--pairs", nargs=5, type=Path, metavar=("SINGLE3200", "PIPE", "SURF", "FAST", "TARGET"))
    parser.add_argument("--dir", type=Path, default=HERE)
    args = parser.parse_args()
    archive = args.dir / "evidence.tar.xz"
    output = args.dir / "comparison.json"
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        if args.record:
            args.dir.mkdir(parents=True, exist_ok=True)
            archive = root / "evidence.tar.xz"
            record(args.record, archive, args.pairs)
        with tarfile.open(archive) as tar:
            for item in tar:
                path = root / item.name
                require(item.isfile() and path.resolve().is_relative_to(root) and not path.exists(), item.name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(tar.extractfile(item).read())
        report = dict(compare(root), evidence_sha256=digest(archive))
        if args.record:
            (args.dir / archive.name).write_bytes(archive.read_bytes())
            output.write_text(json.dumps(report, indent=2) + "\n")
        else:
            require(report == read(output), "comparison changed")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
