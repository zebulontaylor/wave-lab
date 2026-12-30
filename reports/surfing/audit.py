"""Recompute the tile comparison from saved layouts, pulse traces and stress runs."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
ROOT = LAB.parent
PHYSICAL = ROOT / "wave-physical/surfing"
ARRAY = ROOT / "wave-array/surfing"
CAL = HERE.parent / "calibration"
EDA = ROOT / "wave-eda"
sys.path[:0] = [str(EDA), str(PHYSICAL.parent), str(ARRAY)]
from variation import bounds
import tile_metrics

CUT = "compact_cut15"
DESIGNS = (CUT, "tile_cm3100", "tile_cm2700")
CORNERS = ("tt", "ff", "ss")
CLOCK = dict(jitter_ps=5, drift_ppm=1000, skew_ps=20)
SEED = "0xd1b54a32d192ed03"
VCS = "Y-2026.03_Full64"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def evidence(path, sources, expected=None):
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    name = str(path.relative_to(ROOT))
    require(expected is None or expected == digest, f"{name} differs from the archived run")
    sources[name] = digest
    return raw


def record(path, sources, expected=None):
    return json.loads(evidence(path, sources, expected))


def circuit(path, sources):
    # Top-level deck hashes cover wiring. Included device models can change
    # independently, so also verify the files used by each characterization.
    data = record(PHYSICAL / path, sources)
    for name, digest in data["source_sha256"].items():
        evidence(PHYSICAL / name, sources, digest)
    return data


def rates(period_ps, area_um2):
    """Steady state, one complete matrix product per launch."""
    require(all(isfinite(v) and v > 0 for v in (period_ps, area_um2)), "invalid area or period")
    tiles = 1e6 / period_ps
    return dict(million_tiles_s=round(tiles, 3), million_dots_s=round(4 * tiles, 3),
                billion_tiles_s_mm2=round(1e3 * tiles / area_um2, 3))


def crossover(period_ps, area_um2, control):
    """Equal throughput per area requires equal period × area for a one-word lane."""
    base = control["routed_um2"] * control["corners"]["tt"]["vcs_ps"]
    return dict(equal_density_period_ps=round(base / area_um2, 3),
                equal_density_area_um2=round(base / period_ps, 3),
                relative_density=round(base / (area_um2 * period_ps), 4))


def gate_period(run, corner, layout, data, registered):
    preset = data["calibrated"]["period_ps"]
    case = run["cases"][f"{corner}_{preset}" if registered else corner]
    require(run["compiler"] == VCS and case["top"] == layout["top"] and
            case["passed"] and case["first_bad_launch"] is None and
            case["seed"] == SEED and case["words"] == 10000 and case["expected_latency"] == 2 and
            case["sha256"]["timing.json"] == layout["sha256"]["timing.json"],
            f"{corner} incomplete two-cycle VCS evidence")
    if registered:
        require(preset == layout["periods"][corner]["grid_ps"] and
                case["launch"]["checked"] == 10000, f"{corner} changed fixed launch schedule")
    else:
        require(preset == case["calibration"]["period_ps"] and
                case["sha256"]["table.json"] == layout["table"],
                f"{corner} changed automatic launch schedule")
    # Verify the measured interval independently of the selected clock code.
    pins = case["pins"]
    require(len(pins) == 40 and all(
        pin["captures"] == 10000 and
        pin["last_capture_fs"] - pin["first_capture_fs"] == 9999 * preset * 1000
        for pin in pins.values()), f"{corner} missing or misaligned receiver samples")
    return preset


def control(name, layout, sources):
    registered = name == CUT
    stages = 1 if registered else 2
    kind = "fixed" if registered else "measured"
    run = record(CAL / name / f"{kind}.json", sources, layout[kind])
    stress = record(EDA / f"variation/results/{name}_bounds.json", sources)
    require(stress["clock"] == CLOCK and stress["uncertainty_ps"] == 20 and
            stress["cycles"] == stages and stress["top"] == layout["top"] and
            layout["bits"] == [64, 40, 60 if registered else 0],
            f"{name} changed tile or clock assumptions")
    area = layout["routed_area_um2"]
    require(area == layout["area_um2"], f"{name} changed area")
    route = layout["sha256"]
    require(all(stress["sha256"][k] == route[k] for k in
                ("timing.json", "routed.v", "routed.spef", "sky130_fd_sc_hd__tt_025C_1v80.lib")),
            f"{name} variation and timing use different routes")
    cases = {}
    for tag in CORNERS:
        data = stress["corners"][tag]
        period = gate_period(run, tag, layout, data, registered)
        if not registered:
            require(stress["sha256"][tag + ".sdf"] == run["cases"][tag]["annotation"]["sdf_sha256"],
                    f"{name} {tag} changed SDF")
        computed = bounds.sweep(data["rows"], stages, period, CLOCK)
        require(all(data[k] == v for k, v in computed.items()), f"{name} {tag} changed OCV sweep")
        cap = computed["calibrated"]["symmetric"]
        cases[tag] = dict(vcs_ps=period, capture_ps=period * 2,
                          guarded_ppm=cap and cap["ppm"],
                          fastest_ps_by_ppm=computed["fastest_ps_by_ppm"],
                          **rates(period, area))
    tt = stress["corners"]["tt"]["rows"]
    equal_clock = bounds.tolerance(tt, bounds.available(3200, stages, **CLOCK))
    return dict(routed_um2=area, tt_3200ps_ppm=equal_clock and equal_clock["ppm"], corners=cases)


def controls(sources):
    archive = record(CAL / "results.json", sources)
    return {name: control(name, archive[CUT] if name == CUT else archive["layouts"][name], sources)
            for name in DESIGNS}


def pipeline_controls(sources, *, floor=False):
    """Check both the common 100 ps grid and the tighter TT schedules against CAE runs."""
    folder = PHYSICAL.parent / "pareto"
    cases = {}
    schedules = (("pipe2d", 2385), ("pipe6", 1379)) if floor else (("pipe2d", 2400), ("pipe6", 1400))
    suffix = "floor" if floor else "tt"
    for name, period in schedules:
        route = record(folder / f"route/{name}.json", sources)
        run = record(folder / f"gate/results/pareto_{name}_{suffix}.json", sources)
        case = run["cases"][f"tt_{period}"]
        stages = route["cycles"]
        area = route["area_um2"]
        require(run["trial"] == route["trial"] == name and run["trial_sha256"] == route["sha256"]["trial.json"]
                and all(run["route_sha256"][k] == route["sha256"][k] for k in ("routed.v", "routed.spef"))
                and run["area_um2"] == area and run["compiler"] == VCS and run["phase_ps"] == 0 and
                case["passed"] and case["expected_latency"] == stages and case["seed"] == SEED and
                case["matched_words"] == case["words"] == 10000 and len(case["pins"]) == 40 and all(
                    p["captures"] == 10000 and p["last_capture_fs"]-p["first_capture_fs"] == 9999*period*1000
                    for p in case["pins"].values()), f"changed pipeline control {name}")
        cases[name] = dict(period_ps=period, capture_ps=stages*period, prefill_um2=area,
                           **rates(period, area))
        if floor:
            mid = case["midpoints"]
            require(len(mid) == stages - 1 and all(
                p["stage"] == i and p["captures"] == p["flops"]*10000 and
                min(p["setup"]["slack_fs"], p["hold"]["slack_fs"]) >= 0
                for i, p in enumerate(mid, 1)), f"incomplete register checks for {name}")
            cases[name]["midpoint_samples"] = sum(p["captures"] for p in mid)
            cases[name]["midpoint_setup_ps"] = min(p["setup"]["slack_fs"] for p in mid)/1000
    return cases


def verify_replay(layouts, sources):
    """Match the stress engine's baseline runs to the archived 40-pin CAE logs."""
    checks = record(EDA / "surfing/variation/verify.json", sources)
    for name, tags in ((CUT, CORNERS), ("tile_cm2700", ("tt",)), ("tile_cm3100", ("ss",))):
        for tag in tags:
            period = layouts[name]["corners"][tag]["vcs_ps"]
            trial = f"{tag}_{period}"
            run = checks[name][tag]
            if name == "tile_cm3100":
                # This cross-check used the opposing ±5% split-die experiment.
                case = record(EDA / "replay/results/split_cm3100_ss12400.json", sources)["cases"][trial]
                hashes = [case["stimulus_sha256"], *(case["trace_sha256"][p] for p in case["receivers"])]
            else:
                evidence = record(CAL / name / "fixed.json", sources)["evidence"]
                logs = ["stimulus", *(f"bit{i}_events" for i in range(40))]
                hashes = [evidence[f"{trial}_{f}.log"] for f in logs]
            digest = sha256(b"".join(map(bytes.fromhex, hashes))).hexdigest()
            cae = run["cae"]
            require(run["period_ps"] == period and run["passed"] and run["launches"] == 10000 and
                    cae["captures"] == 400000 and cae["trace_errors"] == cae["sample_errors"] == 0 and
                    digest == cae["sha256"], f"{name} {tag} stress replay differs from CAE")


def settled(sources):
    """Match the transistor graph to the settled equations used in VCS."""
    import graph

    proof = record(ARRAY / "results.json", sources)
    run = proof["vcs"]
    require(run["top"] == "surfing_tb" and run["compiler"] == VCS and run["launches"] == 10000,
            "unexpected CAE functional run")
    tile = proof["graphs"]["tile"]
    net = graph.build("tile")
    raw = json.dumps(net, separators=(",", ":")) + "\n"
    sv = graph.verilog(net)
    require(sha256(raw.encode()).hexdigest() == tile["graph_sha256"] == proof["checks"]["build/surfing/tile.json"] and
            sha256(sv.encode()).hexdigest() == tile["sv_sha256"] == run["inputs"]["build/surfing/tile.sv"] and
            tile["cells"] == len(net["nodes"]) == sum(tile["levels"]) and
            tile["ops"] == Counter(n["op"] for n in net["nodes"]) and
            tile["depth"] == net["depth"] and tile["terms"] == 256 and
            tile["inputs"] == 64 and tile["outputs"] == 40,
            "settled equations or tile graph changed")
    for path in ("rtl/dot4.sv", "rtl/dot4_tile.sv", "surfing/surfing_tb.sv", "surfing/graph.py"):
        expected = proof["checks"] if path == "surfing/graph.py" else run["inputs"]
        require(sha256((ARRAY.parent / path).read_bytes()).hexdigest() == expected[path],
                f"CAE sources differ at {path}")
    return dict(graph_sha256=tile["graph_sha256"], cells=tile["cells"], ops=tile["ops"],
                depth=tile["depth"], functional_launches=run["launches"])


def spreads(run):
    """The two crossings are one source period apart, plus any residual phase error."""
    early, late = run["pair_rise_ps"]
    residual = [round(abs(b - a - run["period_ps"]), 4) for a, b in zip(early, late, strict=True)]
    require(len(residual) == 3 and residual == run["spread_ps"] and run["output_words"] == [4] * 4,
            "phase experiment must give 3 + 1 = 4 on all four launches")
    return residual


def restoration(sources):
    from surfing.arithmetic import add2

    data = circuit("arithmetic/results.json", sources)
    rows = data["runs"]
    runs = {row["name"]: row for row in rows}
    trials = {t["name"]: t for t in add2.trials()}
    require(runs.keys() == trials.keys() and len(runs) == len(rows), "incomplete adder sweep")
    for name, args in trials.items():
        deck, _ = add2.deck(**args)
        require(runs[name]["deck_sha256"] == sha256(deck.encode()).hexdigest() and
                runs[name]["period_ps"] == args["period"], f"{name} adder circuit changed")
    results = {}
    for tag in CORNERS:
        ports = runs[f"{tag}_ports"]
        source = record(PHYSICAL / f"arithmetic/traces/{tag}_ports.json",
                        sources, ports["trace_sha256"])["source"]
        words = source["words"]
        require(sorted(words) == list(range(16)) and ports["passed"] and
                ports["output_words"] == [(w & 3) + (w >> 2) for w in words] and
                ports["q_sample_ps"] == 2 * source["period_ps"] and ports["q_guard_ps"] == 20 and
                ports["q_min_swing_v"] >= .9 * data["corners"][tag]["vdd_v"],
                f"{tag} stored sums or voltage margins changed")
        for suffix in ("add2", "links"):
            name = f"{tag}_{suffix}"
            on, off = name + "_on", name + "_off"
            a, b = trials[on], trials[off]
            require(dict(a, name=off, assisted=False) == b and a["assisted"] and a["words"] == [7] * 4,
                    f"{name} unmatched phase control")
            delta = a["shifts"][2] - a["shifts"][1]
            require(delta > 0 and runs[name]["passed"] and runs[name]["launches"] == 16 and
                    runs[on]["passed"] and runs[off]["reason"] == "no common result window",
                    f"{name} missing adder stream or phase offset")
            results[name] = dict(input_ps=delta, on_ps=spreads(runs[on]), off_ps=spreads(runs[off]))
    return results


def threshold_margin(trials, mode, opposing=False):
    """Keep each circuit's nominal half-supply sample fixed across both stress signs."""
    nominal = trials[f"tt_{mode}_all_0_0"]["root"]
    t = nominal["sample_ps"]
    require(abs(t - sum(nominal["window_ps"]) / 2) < .001, "sample is not the nominal midpoint")
    windows = [nominal["window_ps"]]
    for data in (-25, 25):
        run = trials[f"tt_{mode}_all_{data}_{-data if opposing else 0}"]
        require(not run["failures"] and run["root"]["sample_ps"] == t and
                run["root"]["missed_bits"] == 0, "changed threshold run or receiver offset")
        windows.append(run["root"]["window_ps"])
    lo = max(w[0] for w in windows)
    hi = min(w[1] for w in windows)
    require(lo < t < hi, "perturbed crossing reached the sample point")
    return dict(sample_ps=t, window_ps=[lo, hi], margin_ps=round(min(t - lo, hi - t), 3))


def thresholds(sources):
    data = circuit("stress/results.json", sources)
    require(data["links"] == 7 and data["words"] == [0, 15, 1, 5, 3] and
            data["settings"]["tt"]["period"] == 550, "wrong adder threshold exposure")
    rows = data["trials"]
    on, off = (rows[f"tt_{mode}_split_100_0"] for mode in ("on", "off"))
    require("s1 has 0 events" in off["failures"] and not on["failures"] and not on["root"]["missed_bits"],
            "carry-path counterexample changed")
    return dict(off=threshold_margin(rows, "off"), on=threshold_margin(rows, "on"),
                opposing=threshold_margin(rows, "on", True),
                split_100mv_overlap_ps={k: row["prop_cin_overlap_ps"] for k, row in (("on", on), ("off", off))})


def area(sources, layouts, graph):
    """Recount the simulated cells and the separate boundary register estimate."""
    from surfing.area import estimate

    report = record(PHYSICAL / "area/results.json", sources)
    refs = estimate.references()
    tile = report["designs"]["tile"]
    require(report["references"] == refs and
            tile == estimate.estimate("tile", refs, report["dual_rail_footprints"]),
            "area estimates differ from the connected circuit")
    evidence(PHYSICAL / "layout/cells.lef", sources, report["sha256"]["surfing/layout/cells.lef"])
    for name, layout in layouts.items():
        require(report["references"][name]["routed_area_um2"] == layout["routed_um2"],
                f"{name} different reference area")
    groups = tile["by_group"]
    require(all(groups[op]["instances"] == n for op, n in graph["ops"].items()) and
            tile["boundary_flops"]["counts"] == {"dfxtp_1": 104} and
            tile["q_load_ff"] == 40 * 6, "tile, boundary or output load mismatch")
    return dict(deck_um2=tile["deck_um2"], prefill_um2=tile["prefill_um2"],
                data_um2=round(sum(groups[k]["area_um2"] for k in graph["ops"]), 4),
                relays_um2=groups["sbuf"]["area_um2"],
                support_um2=sum(report["optional_control_um2"].values()),
                sensitivity_um2=tile["all_folded_um2"], transistor_count=tile["transistor_count"])


def density_limits(sources, footprint, cut):
    """A relay driven on every launch must recover before the next one."""
    import graph

    cells = record(PHYSICAL / "cells/tt.json", sources)
    nodes = graph.build("tile")["nodes"]
    loads = Counter(pin for node in nodes for pin in node["args"])
    require(all(node["op"] == "sbuf" and loads[node["id"]] == 2 for node in nodes if node["level"] == 1),
            "first stage must use two-load pulse relays")
    recovery = {row["pattern"]: row["recovery_ps"] for row in cells["cells"]
                if row["op"] == "sbuf" and row["fanout"] == 2}
    require(recovery.keys() == {"0", "1"} and cells["supply_v"] == 1.8 and cells["temperature_c"] == 25,
            "TT relay data or conditions changed")
    low = footprint["sensitivity_um2"]["low"]
    repeat = min(recovery.values())
    return dict(relay_recovery_ps=repeat, optimistic_area_um2=low,
                **crossover(repeat, low, cut))


def stress_counts(row, period, count=10000):
    """Count each field once. A single timing or arithmetic failure rejects it."""
    labels = [f"{mode}{sign}5" for mode in ("common", "differential", "x", "y", "split")
              for sign in ("-", "+")]
    long = row["long"]
    independent = row["short"]["independent"]
    require(set(long) == {"nominal", *labels} and len(independent) == 32, "incomplete stress runs")
    receiver = []
    for item in long.values():
        if "good" in item:
            ok = item["good"] == count and not item["errors"] and item["first_error"] is None
            if ok:
                margins = item["margins_ps"]
                require(min(margins.values()) >= 0, "passing pulse run with negative margin")
                receiver.extend([margins["setup"], margins["hold"]])
        else:
            require(item["period_ps"] == period and item["launches"] == count,
                    "inconsistent gate replay")
            ok = item["first_bad_launch"] is None and not item["aperture_errors"] and not item["sample_errors"]
            if ok:
                margin = min(item["setup_min_fs"], item["hold_min_fs"])
                require(margin >= 0, "passing gate run with negative margin")
                receiver.append(margin / 1000)
        require(ok == item["passed"], "inconsistent stress verdict")
    failures = {}
    for key in labels:
        item = long[key]
        if not item["passed"]:
            failures[key] = (item["first_error"]["launch"] if "first_error" in item
                             else item["first_bad_launch"])
    return dict(period_ps=period, nominal=long["nominal"]["passed"], first_bad_5pct=failures,
                independent_passes=independent.count(None),
                min_passing_rx_ps=round(min(receiver), 3) if receiver else None)


def variation(sources, layouts):
    from surfing.variation.fields import stimulus
    from surfing.native import digest
    import graph

    folder = EDA / "surfing/variation"
    controls = record(folder / "controls.json", sources)
    study = record(folder / "results.json", sources)
    fit = json.loads((folder / "fitted.json").read_bytes())
    require(controls["long"] == study["long"] == stimulus(10000) and
            controls["short"] == study["short"] == fit["short"] == stimulus(512) and
            controls["seed"] == study["seed"] == fit["seed"] and
            controls["sigma_pct"] == study["sigma_pct"] == fit["sigma_pct"] == 5,
            "stress workloads differ")
    archive = record(CAL / "results.json", sources)
    chain = record(PHYSICAL / "pulses/results.json", sources)["short"]
    tapered = record(PHYSICAL / "pulses/sizing.json", sources)["tapered"]
    io = record(PHYSICAL / "io/results.json", sources)["envelope"]
    net = graph.build("tile")
    results = {}
    for tag in CORNERS:
        matched = {}
        for name, layout in layouts.items():
            if name == "tile_cm2700" and tag != "tt":
                continue  # A routed-field replay exists only at TT for the shorter wave.
            row = controls["layouts"][name][tag]
            nominal = layout["corners"][tag]
            route = archive[CUT] if name == CUT else archive["layouts"][name]
            require(row["preset_ps"] == nominal["vcs_ps"] and
                    all(row["sha256"][k] == route["sha256"][k] for k in ("routed.v", "timing.json")),
                    "stress preset or layout changed")
            matched[name] = stress_counts(row, row["preset_ps"])
            if name != "tile_cm2700":
                guard = nominal["fastest_ps_by_ppm"]["50000"]
                require(row["guarded_ps"] == guard and row["guarded"].keys() == row["long"].keys()
                        and all(r["passed"] and r["launches"] == 10000 and r["period_ps"] == guard
                                for r in row["guarded"].values()), "guarded stress results changed")
        case = study["corners"][tag]
        cells = record(PHYSICAL / f"cells/{tag}.json", sources)
        inputs = dict(graph=net, cells=cells, io=io[tag], short=chain[tag], faster=tapered[tag])
        require(case["sha256"] == {k: digest(v) for k, v in inputs.items()},
                "different pulse chain, cell, I/O or graph in stress experiment")
        require(case["variants"].keys() == {"short", "grouped", "faster", "grouped_faster"},
                "missing pulse assignment or timing size")
        for name, row in case["variants"].items():
            require(row["chain"] == ("faster" if name.endswith("faster") else "short") and
                    row["period_ps"] == inputs[row["chain"]]["period_ps"] and
                    row["by_output"] == name.startswith("grouped"), "changed timing source")
            matched[name] = stress_counts(row, row["period_ps"])
        require(case["same_rate"]["period_ps"] == controls["layouts"][CUT][tag]["guarded_ps"],
                "different guarded periods in matched-rate test")
        results[tag] = dict(fields=matched, correction=correction(case))
        trial = fit["corners"][tag]
        inputs["cells"] = record(PHYSICAL / f"fitted/{tag}.json", sources)
        require(trial["sha256"] == {k: digest(v) for k, v in inputs.items()},
                "unmatched connected-cell stress")
        row = trial["variants"]["grouped_faster"]
        runs = {k: v for k, v in row["runs"].items() if k == "nominal" or k.endswith("5")}
        fitted = stress_counts(dict(long=runs, short=row), row["period_ps"], 512)
        fitted.update(case_sha256=digest(trial), launches=512)
        results[tag]["fitted_grouped_taper"] = fitted
    return results


def correction(case):
    std = case["correction_standard"]
    active, frozen = (std[k]["at_5pct"] for k in ("active", "frozen"))
    require(active["nominal"]["margins_ps"] == frozen["nominal"]["margins_ps"] and
            len(std["frozen"]["short"]["independent"]) == 32, "unmatched frozen-delay control")
    same = case["same_rate"]
    require(same["1"].keys() == same["2"].keys() == active.keys() and
            all(row["passed"] and row["good"] == 512 for row in same["1"].values()) and
            all(not row["passed"] and row["first_error"]["kind"] == "mixed"
                for row in same["2"].values()), "same-rate capture result changed")
    return dict(frozen_independent=std["frozen"]["short"]["independent"].count(None),
                frozen_differential=frozen["differential-5"]["passed"],
                active_differential=active["differential-5"]["passed"],
                same_rate_ps=same["period_ps"], same_rate_capture_cycles=1)


def xor_overlap(witness, cells):
    """Recompute the first failing XOR intersection from the two active pins."""
    pulses = witness["input_pulses"]
    pattern = "".join(str(p["bit"]) for p in pulses)
    require(len(pulses) == 2 and witness["op"] == "sxor" and witness["level"] == 16 and
            witness["pattern"] == pattern, "expected two inputs on a final-level XOR")
    cell, = (c for c in cells["cells"] if c["op"] == "sxor" and c["pattern"] == pattern
             and c["fanout"] == 1)
    overlap = min(p["rise_ps"] + p["width_ps"] for p in pulses) - max(p["rise_ps"] for p in pulses)
    margin = overlap - cell["min_overlap_ps"]
    require(margin < 0 and abs(margin - witness["margin_ps"]) < 1e-6, "incorrect XOR deficit")
    return dict(overlap_ps=round(overlap, 3), required_ps=cell["min_overlap_ps"])


def loading(sources, isolated, words):
    from surfing.native import digest

    tag = isolated["corner"]
    cells = circuit(f"fitted/{tag}.json", sources)
    same = ("period_ps", "assist", "depth", "frozen", "launches", "words_sha256", "expected_sha256",
            "graph_sha256", "io_file_sha256", "capture_cycles", "capture_shift_ps", "receiver")
    rows = {}
    for name in ("fitted", "tapered"):
        path = EDA / f"surfing/native/results/{name}.json"
        row, = (c for c in json.loads(path.read_bytes())["cases"]
                if c["name"] == "tile" and c["corner"] == tag)
        require(all(row[k] == isolated[k] for k in same) and row["cells_sha256"] == digest(cells),
                f"{tag} {name} unmatched tile or stimulus")
        if name == "fitted":
            require(row["timing_sha256"] == isolated["timing_sha256"], "timing changed with load")
        else:
            require(row["profile"] == "tapered", "expected a tapered timing chain")
            evidence(PHYSICAL / "pulses/sizing.json", sources, row["timing_file_sha256"])
        error = row["first_error"]
        complete = row["good"] == len(words) and row["observed_sha256"] == row["expected_sha256"]
        require((error is None) == row["passed"] == complete,
                f"{tag} {name} incomplete result")
        summary = dict(case_sha256=digest(row), outside_table=row["outside_table"],
                       overlap_margin_ps=round(row["margins_ps"]["overlap"], 3), first=None)
        if error:
            first = row["witnesses"][0]
            require(first["which"] == "first" and words[error["launch"]] == error["word"] and
                    all(error[k] == first[k] for k in ("launch", "node", "margin_ps", "check")),
                    "different first failure")
            detail = {k: first[k] for k in ("launch", "node", "check")}
            if error["check"] == "overlap":
                detail.update(xor_overlap(first, cells))
            summary["first"] = detail
        rows[name] = summary
    return rows


def burst(sources):
    """Check both ends of the pulse model against the routed testbench's arithmetic."""
    from replay import cases

    archive = record(EDA / "surfing/native/results/bursts.json", sources)
    batches = record(EDA / "surfing/gpu/results.json", sources)["batches"]
    require(len(batches) == 13 and all(batch["cpu_sha256"] == batch["gpu_sha256"]
                                       for batch in batches.values()),
            "mismatched CPU and CUDA waveforms or checks")

    def digest(values):
        return sha256(b"".join(v.to_bytes(8, "little") for v in values)).hexdigest()

    n = 10240
    words = cases._words("tiledcompact_wave", 64, n, int(SEED, 16))
    stimulus = digest(words)
    expected = digest(cases._result("tiledcompact_wave", 32, word) for word in words)
    rows = [r for r in archive["cases"] + archive["early_captures"] if r["name"] == "tile"]
    summary = {}
    for tag in CORNERS:
        on, = (r for r in rows if r["corner"] == tag and r["assist"] and r["capture_cycles"] == 2)
        early, = (r for r in rows if r["corner"] == tag and r["capture_cycles"] == 1)
        off, = (r for r in rows if r["corner"] == tag and not r["assist"])
        require(all(r["words_sha256"] == stimulus and r["expected_sha256"] == expected and
                    r["launches"] == n and r["bit_checks"] == n*40 and r["period_ps"] == on["period_ps"]
                    and r["capture_shift_ps"] == 0 and not r["frozen"] for r in (on, off, early)),
                f"{tag} replay differs from the gate workload")
        require(on["passed"] and on["good"] == n and on["observed_sha256"] == expected and
                on["outside_table"] == 0 and not off["passed"] and early["good"] == 0 and
                early["errors"]["mixed"] == n*40, f"{tag} changed pulse replay or negative control")
        summary[tag] = dict(period_ps=on["period_ps"], launches=n, bit_checks=n*40,
                            overlap_ps=round(on["margins_ps"]["overlap"], 3),
                            off_failure=off["first_error"]["kind"], off_launch=off["first_error"]["launch"])
        summary[tag].update(loading(sources, on, words))
        gpu = batches[f"tile_{tag}"]
        require(gpu["good"] == n and gpu["input_sha256"] == {
            k: on[k + "_sha256"] for k in ("graph", "cells", "timing", "words", "expected")},
            f"{tag} CUDA and CPU use different nominal tile cases")
    return summary


def failed_dot(run):
    """Read the failed FF word at 2T directly from cleared latch transitions."""
    from check.decode import result
    from surfing.tile.run import variant

    model = variant("dot4", "v1", corner="ff")
    require(run["source"] == model["source"] and run["pins"] == model["pins"] and
            run["deck_sha256"] == sha256(model["deck"].encode()).hexdigest() and
            run["failure"]["kind"] == "rail" and run["failure"]["nodes"] == run["pins"]["outputs"][8],
            "different FF dot product or failed bit")
    period = run["source"]["period_ps"]
    edges = run["edges"]
    expected = [result("dot4", word) for word in run["source"]["words"]]
    actual = []
    for root in edges["clk"]["rise_ps"]:
        t = root + 2 * period
        value = 0
        for bit, q in enumerate(run["pins"]["q"]):
            count = sum(x < t for x in edges[q]["rise_ps"]) - sum(x < t for x in edges[q]["fall_ps"])
            require(count in (0, 1), "invalid FF latch state")
            value |= count << bit
        actual.append(value)
    fault = run["failure"]
    require(fault["stored_words"] == actual and fault["expected_words"] == expected and
            [a ^ b for a, b in zip(actual, expected, strict=True)] == [0, 256, 0, 256] and
            max(fault["peak_v"]["t474"][1], fault["peak_v"]["n474"][3]) < run["supply_v"]/2 and
            all(len(edges[node]["rise_ps"]) == 1 for node in run["failure"]["nodes"]),
            "FF dot product lost different pulses")
    return dict(period_ps=period, expected=expected, actual=actual, failed_bit=8)


def ff_projection(sources):
    """Compare both missing analog pulses with the same gate in each model."""
    from surfing.native import digest

    run = record(PHYSICAL / "tile/dot4_ff.json", sources)
    result = failed_dot(run)
    rows = json.loads((EDA / "surfing/results/comparison.json").read_bytes())
    row, = (item for item in rows if item["file"] == "tile/dot4_ff.json")
    projection = row["models"]["fitted"]["projected"]
    output, = projection["affected_outputs"]
    require(row["trace_sha256"] == sources["wave-physical/surfing/tile/dot4_ff.json"] and
            row["models"]["cells"]["projected"]["passed"] and not projection["passed"] and
            projection["limiting"]["rx_width"] == dict(node=474, launch=1) and
            projection["limiting"]["overlap"] == dict(node=474, launch=3) and
            output["node"] == 474, "different FF rejection or projected output")
    measured = run["failure"]["input_overlap_ps"]
    fitted = output["launches"]
    result.update(case_sha256=digest(row),
                  measured_overlap_ps=[measured[i] for i in (1, 3)],
                  fitted_overlap_ps=[fitted[i]["overlap_ps"] for i in (1, 3)],
                  fitted_width_ps=fitted[1]["width_ps"])
    return result


def connected(sources, folder):
    run = record(PHYSICAL / f"{folder}/dot4.json", sources)
    period = run["source"]["period_ps"]
    samples = run["q"]
    require(run["supply_v"] == 1.8 and run["temperature_c"] == 25 and run["assist"] and
            len(samples) == len(run["source"]["words"]) >= 3, "wrong TT dot product experiment")
    # Exclude the final artificial stop when measuring the following change.
    before = min(q["time_ps"] - q["stable_ps"][0] for q in samples)
    after = min(q["stable_ps"][1] - q["time_ps"] for q in samples[:-1])
    lead = min(wave["before_first_old_output_ps"] for wave in run["overlap"])
    return dict(period_ps=period, sample_ps=2*period, launches=len(samples), min_lead_ps=lead,
                stable_before_ps=round(before, 3), stable_after_ps=round(after, 3))


def gated_source(sources):
    """The source width probe uses a clock tree and registers without arithmetic."""
    from clocking.screen import candidates, leaf_margins

    gate = record(HERE / "clocking/gate.json", sources)
    loaded = record(HERE / "clocking/flops.json", sources)["ss_trim"]
    limits = record(PHYSICAL / "sync/limits.json", sources)
    period, high = candidates(gate, limits, loaded)[3]
    return dict(period_ps=period, high_ps=high, samples=loaded["spice"]["checked_q_samples"],
                half_duty_cap_margin_ps=leaf_margins(gate["ss"], limits["ss_tree"])[0],
                trimmed_flop_margin_ps=leaf_margins(loaded, limits["ss_tree"])[0])


def phase_control(sources):
    """Separate correction through the arithmetic from later relay stages."""
    from surfing.review import phase

    study = record(PHYSICAL / "review/phase_dot4_v1.json", sources)
    phase.check(study)
    require(study["source"] == record(PHYSICAL / "tile/dot4.json", sources)["source"] and
            study["extra_ff"] == 20, "unmatched load or stream in phase experiment")
    summary = {}
    for mode, result in study["summary"].items():
        path, = result["paths"]
        fits = [not study["cases"][name]["failure"] for name in (mode, mode + "_loaded")]
        require(fits == [mode == "on"] * 2, "changed dot-product control outcome")
        summary[mode] = dict(input_fs=path["stages_fs"][0][0], xor_fs=path["xor_fs"],
                             output_fs=path["result_fs"], stored_fs=path["stored_fs"]["rise"])
    return summary


def directed_dot(sources):
    from check.verify import verify_witness

    path = "tile/witness/dot4_tt.json"
    summary = verify_witness(record(PHYSICAL / path, sources))
    rows = json.loads((EDA / "surfing/results/comparison.json").read_bytes())
    row, = (r for r in rows if r["file"] == path)
    projection = row["models"]["fitted"]["projected"]
    output, = projection["affected_outputs"]
    require(row["trace_sha256"] == sources["wave-physical/surfing/" + path] and
            row["models"]["cells"]["projected"]["passed"] and not projection["passed"] and
            output["node"] == 474 and [i for i, p in enumerate(output["launches"])
                                       if p["overlap_ps"] < p["required_ps"]] == [2, 6],
            "different projected TT failures")
    summary["fitted_overlap_ps"] = [output["launches"][i]["overlap_ps"] for i in (2, 6)]
    return summary


def fanout_screen(sources, cut):
    """Hold the TX4 circuit fixed, then vary the sample phase and read guard."""
    from surfing.area import fanout
    from surfing.variation import accelerated, cadence, fields, windows

    area = record(PHYSICAL / "area/fanout.json", sources)["fanout"]["tile"]
    require(area == fanout.report()["fanout"]["tile"], "inconsistent shared-transmitter area")
    results = {}
    flight = record(EDA / "surfing/native/results/flight.json", sources)["cases"]
    for stem in ("accelerated", "ss2450"):
        folder = EDA / "surfing"
        runs = record(folder / f"native/results/{stem}.json", sources)
        study = record(folder / f"variation/{stem}.json", sources)
        gpu = record(folder / f"gpu/{stem}.json", sources)["batches"]
        require(study["long"] == fields.stimulus(10000) and study["short"] == fields.stimulus(512) and
                all(b["cpu_sha256"] == b["gpu_sha256"] for b in gpu.values()),
                f"{stem} different traffic or CUDA mismatch")
        for tag in (("ss",) if stem == "ss2450" else CORNERS):
            case, = (r for r in runs["cases"] if r["name"] == "tile" and r["corner"] == tag)
            batch, = (r for key, r in gpu.items() if key.endswith("tile_" + tag))
            row = study["corners"][tag]
            if stem == "ss2450":
                row = row["original"]
            period = case["period_ps"]
            model, _ = accelerated.network(tag, ss2450=stem == "ss2450")
            require(fanout.graph_hash(model.graph) == area["graph_sha256"] and
                    model.period == period == row["period_ps"] == case["tx_period_ps"] and
                    case["tx_pairs"] == 4 and case["profile"] == "fanout/1.15" and
                    cadence.hashes(model) == row["sha256"] and case["capture_cycles"] == 2 and
                    batch["input_sha256"] == {k: case[k + "_sha256"] for k in
                                               ("words", "expected", "timing", "cells", "graph")} and
                    case["launches"] == 10240 and case["passed"] == ("assisted" in batch["passed"]),
                    f"{tag} {period} unmatched TX4 experiment")
            tests = row["long"]
            guard = windows.scan(tests, period)
            require(tests["nominal"]["passed"] == case["passed"] and
                    len(row["independent"]) == len(row["holdout"]["independent"]) == 32,
                    "different nominal guard verdict or incomplete independent draws")
            summary = dict(passed=case["passed"], period_ps=period,
                           first_bad=case["first_error"] and case["first_error"]["launch"],
                           setup_ps=round(case["margins_ps"]["setup"], 3),
                           signed_at_2t={g: v["phase_ps"]["0"]["signed_passes"] for g, v in guard.items()},
                           signed_at_2t_plus_100ps_guard40=guard["40"]["phase_ps"]["100"]["signed_passes"],
                           independent=sum(x["first"] is None for x in row["independent"]),
                           holdout=sum(x["first"] is None for x in row["holdout"]["independent"]))
            if case["passed"]:
                check, = (c for c in flight if c["configuration"] == stem and
                          c["corner"] == tag and c["name"] == "tile")
                waves = check["overlap"]
                require(all(case[k] == v for k, v in check.items() if k not in ("overlap", "configuration"))
                        and waves["all_rises_pending"] == waves["boundaries"] == case["launches"] - 1,
                        "different launch stream or incomplete overlap")
                summary.update(**rates(period, area["prefill_um2"]),
                               min_lead_ps=round(waves["first_rise"]["min_ps"], 3))
            results[f"{tag}_{period}"] = summary
    return dict(prefill_um2=area["prefill_um2"], runs=results,
                vs_cut=crossover(results["tt_800"]["period_ps"], area["prefill_um2"], cut))


def burst_supply(energy_pj, stop_ps, words):
    """Include the full transient from time zero through the last drain sample."""
    require(all(isfinite(v) and v > 0 for v in (energy_pj, stop_ps, words)), "invalid supply interval")
    return dict(supply_energy_pj=energy_pj, stop_ps=stop_ps, pj_per_launch=round(energy_pj/words, 4),
                average_mw=round(1000*energy_pj/stop_ps, 4))


def registered_controls(sources, layouts):
    """Compare each transistor sample with the routed trial's arithmetic and clock."""
    from check.decode import result
    from surfing.tile.run import analog

    archive = record(CAL / "results.json", sources)
    words = analog("tile")
    words = [*words, words[-1]]
    expected = [result("tile", w) for w in words]
    results = {}
    for name, tags in ((CUT, (*CORNERS, "tt_split")), ("tile_cm3100", (*CORNERS, "tt_split", "tt_cellrc"))):
        route = archive[name] if name == CUT else archive["layouts"][name]
        for label in tags:
            case = f"{name}_{label}"
            tag = label.split("_")[0]
            run = record(PHYSICAL / f"reference/results/{case}.json", sources)
            t = layouts[name]["corners"][tag]["vcs_ps"]
            rows = run["results"]
            checks = dict(launch=384, result=240)
            if name == CUT:
                checks["midpoint"] = 360
            stress = [dict(delta_mv=mv, cells=476, nfets=1916) for mv in (25, -25)]
            require(run.get("row_stress", []) == (stress if label == "tt_split" else []),
                    f"{case} wrong threshold shifts")
            require(bool(run.get("cellrc_sha256")) == (label == "tt_cellrc"), f"{case} wrong cell view")
            require(run["trial"] == name and run["corner"] == tag and run["period_ps"] == t and
                    run["route_sha256"] == {k: route["sha256"][k] for k in ("routed.v", "routed.spef")}
                    and run["words"] == words and run["checks"] == checks and
                    run["rises_ps"] == [200 + j*t for j in range(8)], f"unmatched reference {case}")
            bad = []
            for i, (row, value) in enumerate(zip(rows, expected, strict=True)):
                bad.append((value ^ row["actual"]).bit_count())
                require(row["launch"] == i and row["expected"] == value and row["q_bad_bits"] == bad[-1]
                        and not row["q_unknown_mask"] and row["q_read_ps"] == 200 + (i+2)*t + .9*t,
                        f"{case} incorrect launch, arithmetic or observation")
            ok = not (any(bad) or run["errors"] or run["q_event_errors"])
            require(ok == (name == CUT or label == "tt_cellrc"), f"{case} changed transistor verdict")
            energy = run["supply_energy_pj"]
            require(run["stop_ps"] == 200 + 8*t and len(run["root_intervals_pj"]) == 8 and
                    abs(energy - run["supply_charge_pc"] * run["supply_v"]) < 1e-5 and
                    abs(energy - sum(run["root_intervals_pj"]) - run["before_first_edge_pj"]) < 1e-5,
                    f"{case} incomplete supply integral")
            settle = max(r["q_settled_after_root_ps"] for r in rows) if ok else None
            results[case] = dict(period_ps=t, passed=ok, bad_bits=bad, checks=sum(checks.values()),
                                 max_q_after_capture_ps=settle,
                                 eight_periods_pj=round(sum(run["root_intervals_pj"]), 6),
                                 **burst_supply(energy, run["stop_ps"], len(words)))
    return results


def routed_failure(run, route, words):
    """Recheck the stored bits on the complete fixed-spine route, including the zero word."""
    from check.decode import result

    wires = run["annotation"]
    source = run["source"]
    require(wires["route"] == "spines" and wires["spef_sha256"] == route["sha256"]["routed.spef"]
            and wires["graph_sha256"] == route["sha256"]["graph.json"] and wires["resistors"] > 0
            and run["corner"] == "tt" and source["words"] == words[:3], "different routed trial")
    bad = []
    for i, (w, row) in enumerate(zip(source["words"], run["reads"], strict=True)):
        expected = result("tile", w)
        actual = int(row["high"], 16)
        bad.append((expected ^ actual).bit_count())
        require(row["time_ps"] == source["rise_ps"] + (i+2)*source["period_ps"] and
                int(row["expected"], 16) == expected and not int(row["unknown"], 16) and
                row["bad_bits"] == bad[-1], "inconsistent routed read")
    errors = run["errors"]
    require(run["verdict"] == "fail" and any(bad) and sum(level["fast_pins"] for level in run["levels"]) == 2000
            and set(errors) == {"data_runt", "data_missing", "sink_runt", "sink_missing",
                                "receiver_runt", "receiver_missing", "q"}, "changed routed failure")
    return dict(period_ps=source["period_ps"], bad_bits=bad,
                bad_drivers=errors["data_runt"] + errors["data_missing"],
                bad_receivers=errors["receiver_missing"] + errors["receiver_runt"])


def route_areas(sources, footprint):
    from surfing.area import routes

    report = record(PHYSICAL / "area/routes.json", sources)
    require(routes.area(report.pop("records")) == report, "different routed cell counts")
    drawn = report["designs"]["full_raised"]
    require(round(drawn["held_um2"] - footprint["deck_um2"], 4) == drawn["delta_from_estimate_um2"]
            == round(drawn["registered_budget_um2"] - footprint["prefill_um2"], 4),
            "different boundary allowance on raised-pin route")
    return dict(references=report["references"], full_raised=drawn)


def matched_variation(sources, routes, fanout):
    """Compare fixed two-period reads, adding the same 20 ps receiver allowance to TX4."""
    from replay import skew
    from surfing.variation import comparison as study

    report = record(EDA / "surfing/variation/comparison.json", sources)
    require(report == study.report(report["corners"]) and report["uncertainty_ps"] == 20
            and report["sigma_pct"] == 5, "changed stress fields or sampling guard")
    records = skew.records("tile_r3")
    references = record(records["replay"], sources)["cases"]
    evidence(records["launch"], sources)
    cut = record(EDA / "surfing/variation/controls.json", sources)["layouts"][CUT]
    results = {}
    for tag in CORNERS:
        rows = report["corners"][tag]
        ref, wave = references[tag], rows["tile_r3"]
        baseline = wave["long"]["nominal"]
        require(ref["checked_vcs"] and ref["passed"] and ref["captures"] == 400000 and
                ref["period_ps"] == wave["period_ps"] and ref["sdf_sha256"] == wave["sha256"][tag+".sdf"]
                and ref["first_source_fs"] == wave["first_source_fs"] and
                wave["reference_sha256"] == {k: skew.digest(records[k]) for k in ("launch", "replay")}
                and all(baseline["cae"][k] == ref[k] for k in ("changes", "captures", "trace_errors"))
                and all(baseline[k] == ref[k] for k in ("hold_min_fs", "setup_min_fs"))
                and rows[CUT]["long"] == cut[tag]["guarded"], f"{tag} changed routed references")
        group = results[tag] = {}
        for name in (CUT, "tile_r3"):
            area, row = routes["references"][name], rows[name]
            period = area["guarded_ps"][tag]
            require(period == row["period_ps"], f"{tag} inconsistent guarded clock")
            for key in ("independent", "confirmation"):
                require(len(row[key]) == 32 and all(x["launches"] == 512 and x["period_ps"] == period
                        for x in row[key]), f"{tag} incomplete {name} mismatch draws")
            for run in (*row["long"].values(), *row["independent"], *row["confirmation"]):
                ok = not (run["aperture_errors"] or run["sample_errors"] or run["first_bad_launch"] is not None)
                if name == "tile_r3":
                    ok &= min(run["input_hold_fs"], run["input_setup_fs"]) > 0
                require(ok == run["passed"], f"{tag} inconsistent {name} aperture verdict")
            metric = stress_counts(dict(long=row["long"], short=dict(
                independent=[r["first_bad_launch"] for r in row["independent"]])), period)
            group[name] = dict(period_ps=period, **rates(period, area["prefill_um2"]),
                               signed=10-len(metric["first_bad_5pct"]),
                               independent=sum(v["passed"] for v in row["independent"]),
                               confirmation=sum(v["passed"] for v in row["confirmation"]))
        group["tile_r3"]["min_input_hold_ps"] = min(x["input_hold_fs"] for x in wave["long"].values())/1000
        for name, row in rows["tx4"].items():
            screen = report["tx4_sampling"][tag][name]["20"]
            period = row["period_ps"]
            shared = fanout["runs"][f"{tag}_{period}"]
            signed = screen["phase_ps"]["0"]["signed_passes"]
            require(all(x["outside_table"] == 0 for x in row["long"].values()) and
                    (name != "original" or signed == shared["signed_at_2t"]["20"]) and
                    len(row["independent"]) == len(row["confirmation"]) == 32 and
                    all((x["first"] is None) == (x["good"] == 512) for x in
                        (*row["independent"], *row["confirmation"])), "unmatched TX4 screen")
            group[f"tx4_{name}"] = dict(period_ps=period, signed=signed, **screen["zero_phase_passes"])
    return results


def lean_rejections(sources, designs):
    """Retain pulse and sampling failures alongside successful retimed reads."""
    from check.verify import inset_controls, lean_controls

    controls, inset = lean_controls(), inset_controls()
    for row in controls + inset:
        evidence(ROOT / row["trace_path"], sources, row["trace_sha256"])
    nominal = next(r for r in inset if r["period_ps"] == 480 and r["shift_ps"] == 0)
    cost = tile_metrics.dense_area(record(ROOT / nominal["trace_path"], sources), "inset_gds", designs)
    return dict(controls=controls, inset=inset, inset_prefill_um2=cost["prefill_um2"])


def compact_wires(sources):
    """Track whole-tile timing failures even when an offset read returns every bit."""
    folder = PHYSICAL / "compact_wire/evidence"
    route = record(PHYSICAL / "compact_route/cut2_short.json", sources)
    cost = record(PHYSICAL / "area/dense.json", sources)["designs"]["cut2_strong"]
    require(route["routed"] and not route["router_violations"] and
            route["cell_area_um2"] == cost["deck_um2"], "changed compact route")
    summary = {}
    common = record(folder / "common700.json", sources)
    trimmed = record(folder / "common_trim700.json", sources)
    for name in ("nominal", "short_rc", "repair", "assisted", "heavy", "split690", "split710",
                 "split700", "carry700", "trim700", "trimcarry700"):
        pair = trimmed if name.startswith("trim") else common
        run = record(folder / f"{name}.json", sources, pair["hashes"].get(name))
        layout = run["annotation"]
        if name == "nominal":
            reference = run
        else:
            require(layout["spef_sha256"] == route["sha256"]["routed.spef"] and
                    layout["graph_sha256"] == route["sha256"]["graph.json"] and
                    not layout["coupled"], "different compact wire network")
        if name == "short_rc":
            require(reference["source"] == run["source"] and reference["includes_sha256"] ==
                    run["includes_sha256"], "wire test changed traffic or transistors")
        require(layout["nets"] == 2946 and run["supply_v"] == 1.8 and
                run["data_offset_ps"] == (100 if name == "assisted" or "split" in layout else 70),
                "changed compact route or input timing")
        row = summary[name] = tile_metrics.wire_reads(run)
        if name == "heavy":
            require(row["verdict"] == "pass" and 2130 in row["guarded_read_ps"] and
                    layout["cell_area_um2"] == cost["deck_um2"] and not layout.get("extra_area_um2")
                    and layout["tx"] == "tx1200_420" and run["source"]["words"] == assisted_words
                    and round(run["energy_pj"]/row["launches"], 6) == run["energy_per_launch_pj"],
                    "different routed tile or operating point")
            row.update(read_ps=2130, stored_bits=row["launches"]*40, deck_um2=cost["deck_um2"],
                       prefill_um2=cost["prefill_um2"], core_um2=route["placed_core_area_um2"],
                       energy_per_launch_pj=run["energy_per_launch_pj"], **tile_metrics.routed_handoff(run),
                       **rates(row["period_ps"], cost["prefill_um2"]))
        elif name == "assisted":
            assisted_words = run["source"]["words"]
        elif "split" in layout:
            split = layout["split"]
            require(split["threshold_ff"] == 22 and split["extra_fingers"] ==
                    sum(mask.bit_count() for mask in split["masks"].values()) and
                    ("carry" in name or run["source"]["words"] == assisted_words),
                    "different split transmitter test")
            row.update(extra_fingers=split["extra_fingers"],
                       timing_floor_v=run["quality"]["timing"]["min_peak"]["volts"])
            if name in ("split700", "trim700"):
                baseline = run
                row.update(**tile_metrics.routed_handoff(run))
            if "carry" in name:
                from surfing.compact_wire.run import carry_words
                require(run["source"]["words"] == carry_words() and
                        run["includes_sha256"] == baseline["includes_sha256"] and
                        layout["ladder"] == baseline["annotation"]["ladder"] and
                        split == baseline["annotation"]["split"], "carry trial changed circuit")
            if name in pair["hashes"]:
                require(2000 in row["guarded_read_ps"] and 2000 in pair["common_guarded_read_ps"],
                        "different carry read")
                row.update(read_ps=2000, stored_bits=240, deck_um2=cost["deck_um2"],
                           prefill_um2=cost["prefill_um2"], core_um2=route["placed_core_area_um2"],
                           energy_per_launch_pj=run["energy_per_launch_pj"],
                           max_reset=run["quality"]["gates"]["max_reset"], stress_passed=pair is trimmed)
                if pair is trimmed:
                    handoff = record(folder / f"{name}_handoff.json", sources)
                    require(row["verdict"] == "pass" and handoff["summary_sha256"] == pair["hashes"][name]
                            and len(handoff["adjacent"]) == row["launches"]-1, "trimmed buffer evidence")
                    leads = tile_metrics.span(x["tx_before_first_rx_ps"] for x in handoff["adjacent"])
                    require(leads[0] > 0, "expected complete overlap at physical receiver")
                    row.update(rx_lead_ps=leads, **rates(row["period_ps"], cost["prefill_um2"]))
                    if "carry" in name:
                        row.update(**tile_metrics.routed_handoff(run))
    require(summary["split700"]["verdict"] == "pass" and summary["carry700"]["errors"] ==
            {"data_overlap":1, "sink_overlap":2}, "changed carry-stress verdict")
    summary.update(generated_tiles(sources, cost, assisted_words))
    return summary


# A fixed read and an explicit input suite travel with each route. Unlisted
# trials stay outside the comparison until their hardware and verdict match.
TX2_INPUTS = {
    "tile640": (1920, ()),
    "tile650": (1950, ()),
    "tile680": (1950, ("heldout", "complement", "directed")),
    "guide640": (1920, ("heldout", "complement", "directed")),
    "guide660": (1940, ("extended",)),
}


def routed_vectors(run, origin, mode, delay, suite, graph):
    """Check a second burst against the same hardware and the original fixed phase."""
    from surfing.compact_rc.holdout import patterns_at_gates

    words = suite[mode]
    fixed = run["fixed_capture"]
    baseline = origin["source"]
    period = baseline["period_ps"]
    annotation = run["annotation"]
    require(run["source"] == dict(baseline, words=words,
                stop_ps=baseline["stop_ps"] + period*(len(words)-len(baseline["words"])))
            and annotation["vectors"] == mode
            and annotation["base_ideal_deck_sha256"] == origin["annotation"]["ideal_deck_sha256"]
            and all(origin[k] == run[k] for k in ("includes_sha256","data_offset_ps","ramp_ps",
                                                  "supply_v","temperature_c","corner","step_ps"))
            and fixed["center_ps"] == delay and fixed["inside"] and fixed["bits_per_trial"] == 40*len(words)
            and fixed["trials"] == [dict(delay_ps=t, bad_bits=0) for t in (delay-20,delay,delay+20)]
            and run["verdict"] == "pass", "different TX2 fixture or failed fixed read")
    counts = patterns_at_gates(graph, words)
    require(counts == run["vector_patterns"], "incorrect gate input coverage")
    return counts


def guide_stress(sources, run, delay):
    """The 660 ps retest uses the same operands as the 640 ps failure."""
    folder = EDA / "surfing/transfer/routed"
    plan = record(folder / "guide640_extremes_plan.json", sources)
    probe = record(folder / "guide660_extremes_observed.json", sources)
    fixed = probe["capture"]
    require(probe["source"]["words"] == [int(x,16) for x in plan["words_hex"]]
            and probe["source"]["period_ps"] == run["source"]["period_ps"]
            and probe["spef_sha256"] == run["annotation"]["spef_sha256"]
            and probe["verdict"] == "pass" and not probe["errors"] and fixed["inside"]
            and fixed["reference"] == "guide640_extremes" and fixed["center_ps"] == delay
            and fixed["bits_per_trial"] == 40 * plan["launches"] == 360
            and fixed["trials"] == [dict(delay_ps=t,bad_bits=0) for t in (delay-20,delay,delay+20)]
            and all(group["observed_rises"] == group["expected_rises"] and
                    group["max_reset"]["volts"] < .18 and group["min_peak"]["volts"] >= 1.62
                    for group in probe["quality"].values()), "wrong guided stress input, read or reset")
    return dict(probe_bits=fixed["bits_per_trial"], probe_max_reset=probe["worst_reset"],
                probe_source=str((folder / "guide660_extremes_observed.json").relative_to(ROOT)),
                stress_passed=True)


def generated_tiles(sources, reference, words):
    """Price the full TX2 route with the same comparison allowance as TX4."""
    layout = record(PHYSICAL / "compact_route/cut2_tx2.json", sources)
    guided = record(PHYSICAL / "compact_repairs/cut2_guide.json", sources)
    require(all(layout["sha256"][k] == guided["sha256"][k] for k in ("placed.def", "graph.json")),
            "guide experiment changed placement or devices")
    held = layout["cell_area_um2"]
    prefill = round(held + reference["prefill_um2"] - reference["deck_um2"], 4)
    areas = record(PHYSICAL / "area/powered.json", sources)["designs"]
    require(areas["held"]["occupied_um2"] == held and areas["common"]["occupied_um2"] == prefill,
            "routed area does not match boundary allowance")
    output = {}
    model_words = set()
    from surfing.compact_rc.deck import circuit
    from surfing.compact_rc.holdout import COMPLEMENT, ZERO_PRODUCTS, directed, patterns_at_gates
    from surfing.compact_rc.tile import assemble

    graph = assemble(circuit("cut2", 480, name="dot4"), 480)["graph"]
    patterns = directed("tile")
    suite = dict(directed=patterns, heldout=patterns[5:11], complement=COMPLEMENT,
                 extended=COMPLEMENT + ZERO_PRODUCTS)
    require(patterns[:5] == words[:5] and not set(COMPLEMENT) & set(patterns), "unmatched routed inputs")
    origins = {}
    cases = [(base, mode, delay) for base,(delay,trials) in TX2_INPUTS.items()
             for mode in ("coupled", *trials)]
    for base, mode, delay in cases:
        name = f"{base}_{mode}"
        route = guided if base.startswith("guide") else layout
        run = record(PHYSICAL / f"compact_rc/evidence/{name}.json", sources)
        net = run["annotation"]
        if mode == "coupled":
            origins[base] = run
            require(run["source"]["words"] == words, "different nominal sequence")
        else:
            original = base + "_coupled"
            require(run["fixed_capture"]["reference"] == original, "different TX2 reference")
            counts = routed_vectors(run, origins[base], mode, delay, suite, graph)
        require(net["coupled"] and route["routed"] and not route["router_violations"] and
                net["graph_sha256"] == route["sha256"]["graph.json"] and
                net["spef_sha256"] == route["sha256"]["routed.spef"] and
                net["generated_masters"] == 1548 and net["cell_area_um2"] == held,
                "wrong generated TX2 tile")
        row = output[name] = tile_metrics.wire_reads(run)
        row.update(deck_um2=held, prefill_um2=prefill, core_um2=layout["placed_core_area_um2"],
                   stored_bits=40*row["launches"], energy_per_launch_pj=run["energy_per_launch_pj"],
                   max_reset=run["quality"]["gates"]["max_reset"])
        if mode != "coupled":
            row["vector_patterns"] = counts
            if mode == "directed" and base + "_complement" in output:
                coverage = patterns_at_gates(graph, patterns + COMPLEMENT)
                require(coverage["distinct"] == coverage["possible"], "missing local gate inputs")
                row["combined_patterns"] = coverage
            require(output[original]["period_ps"] == row["period_ps"] and
                    any(lo <= delay-20 <= delay+20 <= hi for lo,hi in row["common_q_bands_ps"]),
                    "TX2 capture moved on unseen inputs")
            row["stress_passed"] = output[original]["stress_passed"]
            if not row["stress_passed"]:
                row["counterexample"] = output[original]["counterexample"]
            row["guarded_read_ps"] = sorted(set(row["guarded_read_ps"]) | {delay})
        require(delay in row["guarded_read_ps"] and len(run["handoffs"]) == row["launches"]-1,
                "missing TX2 handoff or sample")
        for gate, h in zip(run["half_supply"]["tx"], run["handoffs"], strict=True):
            tx = h["tx"]
            require(tx["pairs"] == 256 and tx["rise_ps"] == gate["input_span_ps"] and
                    tx["lead_gate_ps"] == gate["before_first_old_output_ps"] and
                    tx["lead_rx_ps"] == round(h["old_rx_ps"][0] - tx["rise_ps"][1], 3),
                    "inconsistent TX2 arrival")
        row.update(read_ps=delay, rx_lead_ps=tile_metrics.span(h["tx"]["lead_rx_ps"] for h in run["handoffs"]))
        row["products_rx_lead_ps"] = tile_metrics.span(h["products"]["lead_rx_ps"] for h in run["handoffs"])
        if name == "guide660_coupled":
            row.update(guide_stress(sources, run, delay))
        if name in ("tile650_coupled", "tile680_coupled", "guide640_coupled"):
            fit = record(EDA / "surfing/transfer/routed" / (name.replace("_coupled", "_stream.json")), sources)
            require(fit["reference_sha256"] == run["samples_sha256"] and fit["launches"] == 10240
                    and fit["read_ps"] == delay and fit["same_rounded_fs"],
                    "wrong calibration or schedule for the routed model")
            model_words.add(fit["word_sha256"])
            row.update(model_warnings=fit["warnings"], model_launches=fit["launches"],
                       model_q_ps=fit["q_ps"])
            folder = EDA / "surfing/transfer/routed"
            stem = name.replace("_coupled", "_extremes") if name != "tile650_coupled" else "tile650_neighbor"
            plan = record(folder / f"{stem}_plan.json", sources)
            probe = record(folder / f"{stem}_observed.json", sources)
            check = probe["capture"]
            require(plan["reference_sha256"] == run["samples_sha256"] and
                    probe["deck_sha256"] == plan["deck_sha256"] and check["reference"] == name and
                    check["center_ps"] == delay and check["bits_per_trial"] == 40*plan["launches"] and
                    [r["delay_ps"] for r in check["trials"]] == [delay-20, delay, delay+20],
                    "changed reset and read stress trial")
            bad = [r["bad_bits"] for r in check["trials"]]
            require(bad == ([1,0,0] if name == "guide640_coupled" else [0,0,0]) and
                    check["inside"] == (not any(bad)), "unexpected fixed read")
            row.update(probe_bits=check["bits_per_trial"], probe_max_reset=probe["worst_reset"],
                       stress_passed=probe["verdict"] == "pass")
            if name == "tile680_coupled":
                require(row["stress_passed"] and not probe["errors"], "TX2 stress failure")
            else:
                failed_pin = "n331" if name == "guide640_coupled" else "n574"
                reset_errors = {"data_overlap":1, "sink_overlap":2}
                require(probe["verdict"] == "fail" and
                        probe["worst_reset"]["pin"] == failed_pin and probe["worst_reset"]["volts"] > .18,
                        "lost TX2 reset counterexample")
                reason = dict(case=stem, read_ps=delay, errors=probe["errors"],
                              matching_bits=check["bits_per_trial"]-bad[1], bad_guard_bits=bad,
                              max_reset=probe["worst_reset"])
                if name == "guide640_coupled":
                    alt = probe["alternate"]
                    require(alt["verdict"] == "fail" and alt["errors"] == reset_errors and
                            alt["capture"]["inside"] and alt["capture"]["center_ps"] == 1940 and
                            alt["capture"]["trials"] == [dict(delay_ps=t,bad_bits=0) for t in (1920,1940,1960)],
                            "missing later-read reset failure")
                    reason.update(alternate_read_ps=1940, alternate_errors=alt["errors"])
                    reset_errors["fixed_read"] = 1
                require(probe["errors"] == reset_errors, "wrong TX2 failure mechanism")
                row["counterexample"] = reason
        if row["verdict"] == "pass":
            tx = run["launch"]
            require(tx["transmitters"] == 128 and tx["changes"] == 2 * run["shared_inputs"]["d_changes"]
                    and run["shared_inputs"]["clock_sinks"] == 8 and run["ramp_ps"] == 30
                    and run["data_offset_ps"] == 70 and min(tx["min_setup_ps"], tx["min_hold_ps"]) > 0
                    and round(run["energy_pj"]/row["launches"], 6) == row["energy_per_launch_pj"],
                    "inconsistent TX2 input timing or power")
            row.update(tx_setup_ps=tx["min_setup_ps"], tx_hold_ps=tx["min_hold_ps"],
                       **tile_metrics.routed_handoff(run, timing_pins=1096), **rates(row["period_ps"], prefill))
    require(len(model_words) == 1, "routed model comparisons must share inputs")
    return output


def compact_dots(sources):
    """Keep the standalone dot product separate from the four-output tile comparison."""
    dots = {}
    for name in ("dot720_coupled", "dot640_coupled", "dot630_coupled", "dot630_step2", "dot620_coupled",
                 "dot460_ff", "dot2160_ss", "auto720_coupled", "auto640_coupled",
                 "tight720_coupled", "tight640_coupled", "tight600_coupled",
                 "tight460_ff", "tight2160_ss"):
        run = record(PHYSICAL / f"compact_rc/evidence/{name}.json", sources)
        net = run["annotation"]
        route = record(PHYSICAL / "compact_route" / (net["route"] + ".json"), sources)
        require(net["coupled"] and not route["router_violations"] and
                net["spef_sha256"] == route["sha256"]["routed.spef"] and
                net["graph_sha256"] == route["sha256"]["graph.json"] and
                net["cell_area_um2"] == route["cell_area_um2"], "wrong dot-product layout")
        row = dots[name] = tile_metrics.wire_reads(run, "dot4")
        if row["verdict"] == "pass":
            require(len(run["handoffs"]) == row["launches"]-1 == 5 and
                    all(h["tx"]["lead_rx_ps"] == round(h["old_rx_ps"][0]-h["tx"]["rise_ps"][1], 3)
                        for h in run["handoffs"]), "inconsistent receiver arrival")
            for group in run["quality"].values():
                require(group["observed_rises"] == group["expected_rises"] and
                        group["incomplete_groups"] == 0, "incomplete dot pulse train")
            row.update(lead_ps=tile_metrics.span(h["tx"]["lead_rx_ps"] for h in run["handoffs"]))
        row.update(corner=run["corner"], cell_area_um2=net["cell_area_um2"],
                   energy_per_launch_pj=run["energy_per_launch_pj"])
    folded = record(PHYSICAL / "folded_rc/evidence/routed_tt640.json", sources)
    route = record(PHYSICAL / "compact_route/folded/dot4_folded.json", sources)
    net = folded["annotation"]
    center = folded["fixed_read_ps"]
    require(not net["preview"] and net["coupled"] and not route["router_violations"] and
            net["spef_sha256"] == route["sha256"]["routed.spef"] and
            net["graph_sha256"] == route["sha256"]["graph.json"] and
            net["cell_area_um2"] == route["cell_area_um2"] and net["instances"] == 387 and
            folded["verdict"] == "pass" and not folded["errors"] and center in folded["guarded_read_ps"],
            "wrong folded dot product or rejected read")
    expected = [tile_metrics.result("dot4", word) for word in folded["source"]["words"]]
    for trial, delay in zip(folded["fixed_trials"], (center-20, center, center+20), strict=True):
        require(trial["delay_ps"] == delay and [int(x["high"],16) for x in trial["reads"]] == expected
                and not any(int(x["unknown"],16) for x in trial["reads"]), "bad folded dot word")
    dots["folded_tt640"] = dict(period_ps=folded["source"]["period_ps"], read_ps=center,
        corner=folded["corner"], launches=len(expected), verdict=folded["verdict"],
        cell_area_um2=net["cell_area_um2"], energy_per_launch_pj=folded["energy_per_launch_pj"],
        lead_ps=tile_metrics.span(h["tx_lead_ps"] for h in folded["handoffs"]),
        common_q_bands_ps=folded["common_q_bands_ps"], guarded_read_ps=folded["guarded_read_ps"])
    flat = record(PHYSICAL / "rc_crosscheck/tt640/folded_flat.json", sources)
    require(flat["annotation"]["reference_deck_sha256"] == folded["deck_sha256"] and
            flat["source"] == folded["source"] and flat["verdict"] == "fail" and
            flat["errors"]["data_overlap"] and flat["errors"]["fast_runt"],
            "missing folded dot extraction sensitivity")
    dots["folded_tt640"].update(flat_verdict=flat["verdict"], flat_errors=flat["errors"])
    challenge = {}
    for view in ("distributed", "flat"):
        test = record(PHYSICAL / f"rc_crosscheck/tt680/challenge_{view}.json", sources)
        peak = test["data_extrema"]["lowest_peak"]
        require(test["view"] == view and test["source"]["period_ps"] == 680 and
                test["verdict"] == "fail" and test["errors"] == {"data_runt":1, "sink_runt":2}
                and peak["pin"] == "n216" and peak["v"] < 1.62 and 2000 in test["guarded_read_ps"],
                "lost folded challenge failure")
        if challenge:
            require(operands == test["source"]["words"], "mismatched folded sequence")
        operands = test["source"]["words"]
        challenge[view] = peak["v"]
    dots["folded_tt680"] = dict(launches=len(operands), period_ps=680, verdict="fail",
                                read_ps=2000, peak_n216_v=challenge)
    return dots


def captured_dot(sources, stem):
    """Check powered word boundaries on the explicitly coupled dot product."""
    from surfing.readout import routed

    folder = PHYSICAL / "readout"
    run = record(folder / (stem + ".json"), sources)
    bank = routed.verify(run, evidence(folder / (stem + "-pins.json"), sources))
    captures = [r for r in bank["capture"] if r["launch"] is not None]
    require(run["passed"] and len(captures) == 6 and run["annotation"]["coupled"],
            "incomplete coupled dot-product burst")
    return dict(period_ps=run["source"]["period_ps"], read_ps=bank["read_ps"],
                common_ps=bank["common_ps"], stored_bits=60, margin_ps=bank["margin_ps"],
                lead_ps=tile_metrics.span(x["tx"]["lead_rx_ps"] for x in run["handoffs"][:5]),
                launch_slack_ps=run["launch"]["slack_ps"], supply_energy_pj=run["energy_pj"],
                core_cells_um2=run["boundary"]["base_um2"], cell_area_um2=run["boundary"]["total_um2"])


def registered_stress(sources, nominal):
    """Keep a correct registered read separate from the internal recovery verdict."""
    from surfing.readout import registered, stress

    folder = PHYSICAL / "readout"
    path = folder / "registered-tile-stress.json"
    run = record(path, sources)
    registered.validate(run, evidence(folder / "registered-tile-stress-pins.json", sources))
    probes = record(folder / "registered-tile-stress-guards.json", sources)
    checked = stress.verify(run, probes)
    plan = record(EDA / "surfing/transfer/routed/registered624_stress_plan.json", sources)
    require(run["deck_sha256"] == plan["deck_sha256"] and run["annotation"] == nominal["annotation"]
            and run["source"]["period_ps"] == nominal["source"]["period_ps"]
            and run["output"]["read_ps"] == nominal["output"]["read_ps"]
            and run["output"]["passed"] and not run["passed"]
            and run["errors"] == {"data_overlap": 4, "sink_overlap": 8}
            and checked["failed_gaps"] == {"data_overlap": 18, "sink_overlap": 36},
            "changed registered stress conditions or reset verdict")
    pins = ("n379", "pin_xg409_cf", "pin_xg410_cf")
    levels = {pin: round(max(probes["recovery"][pin]["gaps"][6]["volts"]), 6) for pin in pins}
    require(min(levels.values()) > .18, "missing registered pulse failure")
    return dict(stress_passed=False, counterexample=dict(
        pin="n379", volts=levels["n379"], before=6, after=7, levels_v=levels,
        matching_bits=40*len(probes["port_samples"][1]), failed_gaps=checked["failed_gaps"],
        source=str(path.relative_to(ROOT))))


def registered_route(sources, stem):
    """Check routed clock, latch and capture signals, including a failing input phase."""
    from surfing.readout import registered

    folder = PHYSICAL / "readout"
    run = record(folder / (stem + ".json"), sources)
    registered.validate(run, evidence(folder / (stem + "-pins.json"), sources))
    net = run["annotation"]
    route = record(PHYSICAL / "registered_route" / (net["route"] + ".json"), sources)["route"]
    bank = run["output"]
    launches = len(run["source"]["words"])
    samples = [r for r in bank["capture"] if r["launch"] is not None]
    period = run["source"]["period_ps"]
    root = run["source"]["rise_ps"]
    operation = "tile" if len(bank["bits"]) == 40 else "dot4"
    require(route["routed"] and not route["router_violations"] and net["coupled"] and
            route["sha256"]["routed.spef"] == net["spef_sha256"] and
            route["sha256"]["graph.json"] == net["graph_sha256"] and
            route["cell_area_um2"] == net["cell_area_um2"] and
            len(samples) == 6 and launches == 9 and
            all(r["launch"] == i and r["root_ps"] == root+(i+3)*period and
                r["read_ps"] == root+i*period+bank["read_ps"] for i,r in enumerate(samples)),
            "registered signal routes or capture count changed")
    reset = max((g["max_reset"] for g in run["quality"].values()), key=lambda v: v["volts"])
    checked = len(samples) * len(bank["bits"])
    mismatches = sum((s["word"] ^ tile_metrics.result(operation, w)).bit_count()
                     for s, w in zip(samples, run["source"]["words"][:len(samples)], strict=True))
    require(not mismatches, "wrong registered arithmetic despite capture replay")
    performance = registered_stress(sources, run) if stem == "registered-tile" else {}
    return dict(passed=run["passed"], period_ps=period, coupled=net["coupled"],
                trace_path=f"wave-physical/surfing/readout/{stem}.json",
                launches=len(samples), clock_periods=launches,
                capture_cycles=3, capture_ps=3*period, leaf_delay_ps=run["interface"]["capture"]["delay_ps"],
                data_offset_ps=run["data_offset_ps"], read_ps=bank["read_ps"],
                common_ps=bank["common_ps"], stored_bits=checked, matching_bits=checked-mismatches,
                output_passed=bank["passed"], half_supply_margin_ps=bank["half_supply_margin_ps"],
                hold_bit=min(bank["bits"], key=lambda b: b["hold_ps"])["bit"],
                driver_pulses=run["half_supply"]["ordered_driver_pulses"],
                burst_ps=run["source"]["stop_ps"], clock_load_ff=net["clock"]["total_with_pins_ff"],
                margin_ps=bank["margin_ps"], launch_slack_ps=run["launch"]["slack_ps"],
                max_reset=reset, energy_per_launch_pj=round(run["energy_pj"]/len(samples), 6),
                lead_ps=tile_metrics.span(x["tx"]["lead_rx_ps"] for x in run["handoffs"][:5]),
                product_lead_ps=tile_metrics.span(x["products"]["lead_rx_ps"] for x in run["handoffs"][:5]),
                supply_energy_pj=run["energy_pj"], cell_area_um2=net["cell_area_um2"],
                core_um2=route["placed_core_area_um2"], **performance)


def powered_driver(sources):
    """Replay the same registered route with two upstream clock cells."""
    from surfing.root_drive import verify

    folder = PHYSICAL / "root_drive"
    trials = {}
    for name in ("tile", "carry"):
        row = record(folder / f"{name}.json", sources)
        verify.integrated(row, evidence(folder / f"{name}-pins.json", sources),
                          full_tile=True, carry=name == "carry")
        require(row["passed"] == (name == "tile") and row["output"]["passed"]
                and row["errors"] == ({"data_overlap":1, "sink_overlap":2} if name == "carry" else {}),
                "changed upstream drive verdict")
        trials[name] = dict(passed=row["passed"], margin_ps=row["output"]["margin_ps"],
                             read_ps=row["output"]["read_ps"], common_ps=row["output"]["common_ps"],
                             max_reset=row["quality"]["gates"]["max_reset"], energy_pj=row["energy_pj"])
    return trials


def matched_energy(sources):
    """Reintegrate both measured supply currents using the same operand stream."""
    from surfing.matched_power import energy

    folder = PHYSICAL / "matched_power"
    for filename in ("results.json", "pipe2d.iv.gz", "tile624.iv.gz"):
        evidence(folder / filename, sources)
    return energy.check(folder)


def stream_comparison(sources):
    """Price the placed design without assigning a period to it."""
    from importlib.util import module_from_spec, spec_from_file_location
    from surfing.matched_power import deep_verify

    folder = PHYSICAL.parent / "pareto/stream"
    # The chart builder has already imported a different package called pareto.
    spec = spec_from_file_location("stream_baselines", folder / "compare.py")
    compare = module_from_spec(spec)
    spec.loader.exec_module(compare)
    data = record(folder / "results.json", sources)
    placed = record(folder / "placed.json", sources)
    for path, digest in data["source_sha256"].items():
        evidence(ROOT / path, sources, digest)
    target = data["targets"]["placed_tile"]
    sta = data["tile_sta"]["tt/0"]
    sizes = [x["results"] for x in target["bursts"]]
    expected = compare.target(sta["points"], placed["cell_area_um2"], 3, sizes)
    require(target == dict(expected, status="placement_only") and
            sta["density"] == compare.leaders(sta["points"])["density"] and
            sta["density"]["name"] == "pipe2d" and
            abs(sum(placed["occupied_um2"].values()) - target["area_um2"]) < 1e-6,
            "unmatched placement or registered baseline")
    samples = data["electrical"]["samples"]
    pipe6, = (r for r in samples if r["name"] == "pipe6" and r["period_ps"] == 1379 and not r["stress"])
    for suffix in ("json", "iv.gz"):
        evidence(deep_verify.HERE / ("pipe6_1379." + suffix), sources)
    deep = deep_verify.verify(deep_verify.HERE, "pipe6_1379")
    require(not deep["passed"] and pipe6["qualification"] == "rejected"
            and not pipe6["credited_results"] and pipe6["sample_pj_per_result"] is None
            and pipe6["negative_slack_ps"] == deep["negative_slack_ps"]
            and pipe6["q_misses"] == len(deep["output"]["unsettled_q"]) == 3,
            "missing transistor rejection at the pipe6 static floor")
    return dict(placement=target, tt_density=sta["density"], pipe6=pipe6)


def dot8_gate(sources):
    """Check paired processor commands separately from the four-dot tile."""
    from surfing.burst_energy import connected

    folder = PHYSICAL / "burst_energy/cpu_trim"
    evidence(folder / "comparison.json", sources)
    for case in ("original", "gated"):
        for suffix in ("iv.gz", "clocks.json.gz"):
            evidence(folder / f"{case}.{suffix}", sources)
    result = connected.verify(folder)
    require(result["passed"] and not result["guard_below_step"] and all(
        trial["select_ff"] == 9.41 and [r["observed"] for r in trial["reads"]] == [[186,130],[900,900]]
        for trial in result["cases"].values()), "wrong DOT8 trim or returned sums")
    return dict(select_ff=9.41, commands=2, saved_percent=result["saved_percent"],
                min_guard_ps=result["min_guard_ps"], power=result["power"],
                driver_pulses={name: case["arithmetic"]["ordered_driver_pulses"]
                               for name, case in result["cases"].items()})


def weak_power(sources):
    """Only credit a replacement on the inherited wires after all paired checks."""
    from surfing.power_tile import verify

    folder = PHYSICAL / "power_tile/evidence"
    report = verify.check(folder)
    evidence(folder / "comparison.json", sources)
    for case, row in report["cases"].items():
        for name, digest in row["sha256"].items():
            evidence(folder / case / name, sources, digest)
    primary = report["cases"]["matched"]
    stress = report["cases"]["stress"]
    require(primary["passed"] and primary["inputs"] == 6 and stress["inputs"] == 9
            and all(primary[k] == stress[k] for k in ("period_ps","cycles","read_ps","area_projection_um2"))
            and report["both_bursts_passed"] == stress["passed"],
            "weak-cell period, capture or load changed")
    runs = {}
    for name, row in (("matched", primary), ("stress", stress)):
        runs[name] = {key: value for key, value in row.items() if key != "sha256"}
    nominal = record(folder / "matched/results.json", sources)
    runs["matched"].update(phase_ps=nominal["data_offset_ps"],
                           leaf_delay_ps=tile_metrics.span(t for b in nominal["output"]["bits"] for t in b["delay_ps"]),
                           lead_ps=tile_metrics.span(h["tx"]["lead_rx_ps"] for h in nominal["handoffs"][:5]))
    return dict(cases=runs, power=report["matched_supply"]["weak"], ratios=report["weak_over"],
                rate=report["rate"], passed=report["both_bursts_passed"])


def loaded_corners(sources):
    """Decode the registered ports with the slew and voltage limits for each corner."""
    from surfing.readout import registered
    from surfing.registered_pvt import bench, limits, run, tile

    folder = PHYSICAL / "registered_pvt"
    layout = record(PHYSICAL / "registered_route/tile_reg.json", sources)["route"]
    for name in ("models.json", "tables.json"):
        evidence(folder / name, sources)
    cases = {}
    for tag, stem in (("tt","tt624"), ("ff","ff595"), ("ss","ss3290")):
        path = folder / (stem + ".json")
        row = record(path, sources)
        period, cycles = row["period_ps"], row["cycles"]
        vdd, temp, _, step = bench.CORNERS[tag]
        area = row["footprint"]
        words = registered.operands("tile")
        require((row["corner"], row["supply_v"], row["temperature_c"], row["step_ps"])
                == (tag, vdd, temp, step) and row["includes_sha256"] == run.MODEL_HASHES[tag]
                and row["liberty_sha256"] == limits.SOURCES[tag]["sha256"]
                and row["spef_sha256"] == layout["sha256"]["routed.spef"]
                and row["hardware"] == cases.get("tt", {}).get("hardware", row["hardware"])
                and area["spare_bits"] == [6,9,16,19,26,29,36,39] and area["spare_area_um2"] == 40.0384
                and row["source"]["words"] == words + [words[-1]]*3 and row["source"]["period_ps"] == period
                and not row.get("stress") and not row["errors"] and row["passed"]
                and not tile.pulse_errors(row, vdd) and row["complete_overlap"] == tile.complete_overlap(row)
                and row["screen"]["passed"] and row["launch"] == limits.launch(tag,row["observed"],period)
                and row["launch"]["passed"], "unmatched registered corner or rejected pulses")
        payload = evidence(folder / (stem + "-pins.json"), sources, row["events_sha256"])
        receiver = tile.receiver(dict(source=row["source"], high_ps=row["high_ps"], corner=tag,
                                      cycles=cycles, pins={}, name="tile",
                                      capture_q=[f"out{i}" for i in range(40)],
                                      capture_clocks=[f"pin_xout{i}_clk" for i in range(40)]))
        bank = tile.capture(receiver, json.loads(payload))
        require(row["output"] == bank and registered.capture_failure(bank) is None
                and row["port_reads"]["delay_ps"] == bank["read_ps"]
                and not row["port_reads"]["bad_bits"], "different registered output window")
        for i, (word, sample, capture) in enumerate(zip(words, row["port_reads"]["samples"],
                                                       bank["capture"][cycles:cycles+len(words)], strict=True)):
            require(capture["launch"] == i and sample["time_ps"] == capture["read_ps"]
                    and not int(sample["unknown"],16) and not sample["bad_bits"]
                    and int(sample["high"],16) == capture["word"] == tile_metrics.result("tile",word),
                    "wrong registered corner sample")
        cases[tag] = dict(source=str(path.relative_to(ROOT)), hardware=row["hardware"],
                          area_um2=round(layout["cell_area_um2"] + area["spare_area_um2"],4),
                          period_ps=period, high_ps=row["high_ps"], phase_ps=row["phase_ps"],
                          launches=len(words), bits=len(words)*40, cycles=cycles,
                          read_ps=bank["read_ps"], common_ps=bank["common_ps"],
                          margin_ps=bank["margin_ps"], launch_slack_ps=row["launch"]["slack_ps"],
                          lead_ps=tile_metrics.span(h["tx"]["lead_rx_ps"] for h in row["handoffs"][:5]),
                          leaf_delay_ps=tile_metrics.span(t for b in bank["bits"] for t in b["delay_ps"]),
                          complete_overlap=row["complete_overlap"], energy_pj=row["energy_pj"])
    return cases


def compact_thresholds(sources):
    """Require the same six words and nominal samples as the accepted and rejected read tests."""
    from check.decode import result
    from check.guards import read_guards

    cases = {}
    for name, source in (("strong_gds", "lean/traces/cut2_strong_gds_tt_480_d70_s20"),
                         ("inset_gds", "lean/traces/cut2_inset_gds_tt_480_d70_s40"),
                         ("tt_w095", "lean_pvt/traces/tt_w095"),
                         ("tt480_tail3_w095", "lean/traces/tail3_w095_inset_gds_tt_480_d70_s100"),
                         ("tt440_tail3_w095", "lean/traces/tail3_w095_inset_gds_tt_440_d70_s180"),
                         ("tt460_tail3_w095", "lean/traces/tail3_w095_inset_gds_tt_460_d70_s120")):
        control = record(PHYSICAL / (source + ".json"), sources)
        trial = record(PHYSICAL / f"lean_ocv/{name}.json", sources)
        nominal, split = trial["nominal"], trial["split"]
        require(trial["verified_devices_by_mv"] == {"25":3032, "-25":3032} and
                control["source"] == trial["source"] and split["launch_guard_passed"] and
                all(nominal[k] == control[k] for k in ("deck_sha256", "samples_sha256", "graph_sha256"))
                and nominal["graph_sha256"] == split["graph_sha256"], "different compact OCV stimulus")
        pulses = {k:len(v) for k,v in split["pulses"].items()}
        if split["accepted"]:
            expected_times = [trial["source"]["rise_ps"] + i * trial["source"]["period_ps"] +
                              trial["read_ps"] for i in range(len(trial["source"]["words"]))]
            require(not any(pulses.values()) and list(read_guards(split).values()) == split["guard_ps"]
                    and [q["time_ps"] for q in split["q"]] == expected_times
                    and [q["time_ps"] for q in nominal["q"]] == expected_times
                    and [q["stable_ps"] for q in nominal["q"]] == [q["stable_ps"] for q in control["q"]]
                    and min(split["guard_ps"]) >= 20 and [q["word"] for q in split["q"]] ==
                    [result("tile", word) for word in trial["source"]["words"]], "wrong stressed read")
        else:
            require(any(pulses.values()), "missing pulse failure")
        cases[name] = dict(period_ps=trial["source"]["period_ps"], read_ps=trial["read_ps"],
                           nominal_guard_ps=nominal["guard_ps"], split_guard_ps=split.get("guard_ps"),
                           split_accepted=split["accepted"], **pulses)
    return cases


def cut2_window(sources):
    """Compare the same TT520 phase at 25 and 100 °C and on two independent controls."""
    from surfing.lean_pvt.intersection import collect

    path = PHYSICAL / "lean_pvt"
    report = record(path / "intersection.json", sources)
    evidence(path / "traces/tt100.json", sources)
    evidence(EDA / "surfing/inset/trim520_witness.json", sources)
    require(collect() == report, "changed TT520 observation window")
    return {k:v for k,v in report.items() if k != "cases"}


def compact_counterexample(sources):
    """Bind the missing receiver write to the TT440 circuit and a separate burst."""
    from check.decode import result

    original = record(PHYSICAL / "lean/traces/tail3_w095_inset_gds_tt_440_d70_s180.json", sources)
    folder = EDA / "surfing/inset"
    plan = record(folder / "tail440_witness_plan.json", sources)
    test = record(folder / "tail440_witness.json", sources)
    words = [int(w, 16) for w in plan["words_hex"]]
    require(len(words) == 8 and test["source"]["words"] == words and not test["accepted"] and
            plan["deck_sha256"] == test["deck_sha256"] and test["source"]["period_ps"] == 440 and
            all(test[k] == original[k] for k in ("graph_sha256", "includes_sha256")),
            "different compact counterexample circuit")
    expected = result("tile", words[2])
    root = test["root_ps"][2]
    failed = []
    for trial in test["reads"]:
        delay = trial["cycles"] * 440 + trial["shift_ps"]
        if 1480 <= delay <= 1540:
            sample = trial["samples"][2]
            require(not trial["passed"] and sample["time_ps"] == root+delay and
                    sample["expected"] == expected and sample["unsettled_mask"] == 0 and
                    expected ^ sample["high_mask"] == sample["wrong_mask"] == 1 << 18,
                    "wrong Q18 counterexample")
            failed.append(delay)
    q, rail = test["q_thresholds"]["q18"]["10"], test["outputs"]["t1231"]
    # The last falling crossing precedes the runt. Q never reaches 10% again.
    rise = rail["rise_ps"][-1]
    require(expected >> 18 & 1 and 1500 in failed and tile_metrics.span(failed) == [1480, 1540] and
            max(q["rise_ps"]) < max(q["fall_ps"]) < rise < root+1480 and
            root < rise and .9 < rail["peak_v"][-1] < 1.62, "unconfirmed missing write")
    return dict(period_ps=440, launches=len(words), failed_bit=18, launch=2, failed_reads_ps=failed,
                pulse_peak_v=rail["peak_v"][-1], pulse_width_ps=round(rail["fall_ps"][-1]-rise, 3),
                missed_reset=test["data_gaps"]["missed_reset"])


def compact_reset(sources):
    """A different observation phase can repair a read, but cannot reset a dynamic gate."""
    from check.decode import result

    folder = EDA / "surfing/inset"
    plan = record(folder / "tail460_witness_plan.json", sources)
    test = record(folder / "tail460_witness.json", sources)
    nominal = record(PHYSICAL / "lean/traces/tail3_w095_inset_gds_tt_460_d70_s120.json", sources)
    words = [int(w, 16) for w in plan["words_hex"]]
    require(len(words) == 8 and words == test["source"]["words"] and test["source"]["period_ps"] == 460
            and test["deck_sha256"] == plan["deck_sha256"] and all(test[k] == nominal[k]
            for k in ("graph_sha256", "includes_sha256")), "changed TT460 circuit")
    trials = {460*r["cycles"]+r["shift_ps"]:r for r in test["reads"]}
    worst = test["data_gaps"]["worst_by_cell"]["sbuf"]
    require(not test["accepted"] and test["failure"]["kind"] == "reset" and worst["residual_v"] > .18 and
            trials[1500]["samples"][2]["unsettled_mask"] == 1 << 18 and trials[1540]["passed"] and
            [q["word"] for q in trials[1540]["q"]] == [result("tile", w) for w in words],
            "missing TT460 reset counterexample")
    return dict(period_ps=460, launches=len(words), missed_reset=test["data_gaps"]["missed_reset"],
                gate=worst["gate"], residual_v=worst["residual_v"], guard_at_1540_ps=trials[1540]["guard_ps"])


def directed_tx4(sources):
    """Test two input transitions selected by the recovery screen."""
    from check.verify import physical_case

    check = physical_case("optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70_stress.json")
    report = record(ROOT / check["trace_path"], sources, check["trace_sha256"])
    pair = tile_metrics.overlap(report, check["launches"])["two_back_lead_ps"]
    require(check["peak_inflight"] == 3 and pair[0] > 0, "missing three-wave overlap")
    return dict(period_ps=400, read_ps=400 * check["capture_cycles"], two_back_lead_ps=pair,
                guards=check["guards"], directed_indices=check["directed_indices"])


def compact_witness(sources):
    """Check two preselected offsets on a different eight-launch TT480 stream."""
    from check.decode import result

    stem = "surfing/inset/tail480_witness"
    plan = record(EDA / (stem + "_plan.json"), sources)
    test = record(EDA / (stem + ".json"), sources)
    original = record(PHYSICAL / "lean/traces/tail3_w095_inset_gds_tt_480_d70_s100.json", sources)
    words = [int(w, 16) for w in plan["words_hex"]]
    require(len(words) == 8 and words == test["source"]["words"] and test["source"]["period_ps"] == 480
            and plan["deck_sha256"] == test["deck_sha256"] and all(original[k] == test[k] for k in
            ("graph_sha256", "includes_sha256")), "unmatched eight-word circuit")
    expected = [result("tile", w) for w in words]
    roots = test["root_ps"]
    require(roots == [test["source"]["rise_ps"] + 480*i for i in range(8)], "changed witness clocks")
    output = {}
    for delay in [1500] + [p["read_ps"] for p in plan["alternate_reads"]]:
        row, = (r for r in test["reads"] if r["cycles"]*480 + r["shift_ps"] == delay)
        q = row["q"]
        guard = [min(r["time_ps"]-r["stable_ps"][0] for r in q),
                 min(r["stable_ps"][1]-r["time_ps"] for r in q)]
        require(row["passed"] and [r["word"] for r in q] == expected and guard == row["guard_ps"]
                and [r["time_ps"] for r in q] == [t+delay for t in roots], "unmatched witness read")
        output[str(delay)] = dict(guard_ps=guard, guarded=min(guard) >= 20)
    require(not output["1500"]["guarded"] and output["1540"]["guarded"] and
            original["read_cycles"] * 480 + original["read_shift_ps"] == 1540,
            "TT480 read must accommodate both bursts")
    primary = 1540
    split = record(PHYSICAL / "lean_ocv/tt480_tail3_w095.json", sources)
    require(split["read_ps"] == primary and split["nominal"]["samples_sha256"] == original["samples_sha256"]
            and split["split"]["accepted"], "missing TT480 split comparison")
    margins = [split[k]["guard_ps"] for k in ("nominal", "split")] + [output[str(primary)]["guard_ps"]]
    before, after = map(min, zip(*margins))
    require(min(before, after) >= 20, "TT480 read failed across streams or threshold split")
    return dict(launches=len(words), bits=40*len(words), reads=output, read_ps=primary,
                joint_stable_ps=[primary-before, primary+after],
                joint_guarded_ps=[primary-before+20, primary+after-20])


def loaded_capture(sources):
    """Separate the six captured inputs from the three repeated drain launches."""
    from check.decode import result
    from surfing.readout.verify import verify_connected

    folder = PHYSICAL / "readout"
    run = record(folder / "tail3.json", sources)
    bank = verify_connected(run, evidence(folder / "tail3-pins.json", sources))
    source, area = run["source"], run["area"]
    reference = record(PHYSICAL / "lean/traces/tail3_w095_inset_gds_tt_480_d70_s100.json", sources)
    words = reference["source"]["words"]
    period = source["period_ps"]
    captures = [r for r in bank["capture"] if r["launch"] is not None]
    require(run["passed"] and period == reference["source"]["period_ps"] and
            source["words"] == words + [words[-1]]*3 and len(captures) == len(words),
            "different capture circuit or traffic")
    for i, row in enumerate(captures):
        launch = source["rise_ps"] + i * period
        require(row["launch"] == i and row["word"] == result("tile", words[i]) and
                row["root_ps"] == launch + 3*period and row["read_ps"] == launch + bank["read_ps"],
                "wrong loaded tile capture")
    overlap = run["overlap"][:len(words)-1]
    require(all(0 < r["before_first_old_output_ps"] < period for r in overlap),
            "expected two complete words")
    return dict(period_ps=period, read_ps=bank["read_ps"], capture_cycles=3, launches=len(words),
                stored_bits=40*len(words), peak_inflight=2, common_ps=bank["common_ps"],
                lead_ps=tile_metrics.span(x["before_first_old_output_ps"] for x in overlap),
                old_arithmetic_high=tile_metrics.span(x["old_arithmetic_high"] for x in overlap),
                margin_ps=bank["margin_ps"], launch_slack_ps=run["launch"]["slack_ps"],
                deck_um2=area["modeled_um2"], prefill_um2=area["total_um2"],
                **rates(period, area["total_um2"]),
                **burst_supply(run["supply_energy_pj"], source["stop_ps"], len(words)))


def transistor_tiles(sources, traces, footprint, cut):
    """Match transistor bursts to the registered traffic and to the area of each circuit."""
    from surfing.area import compact, dense
    from surfing.compact.verify import verify as verify_compact

    area = record(PHYSICAL / "area/results.json", sources)
    designs = record(PHYSICAL / "area/fanout.json", sources)
    counts = record(PHYSICAL / "area/compact.json", sources)
    require(compact.report() == counts, "changed compact deck area")
    counts = counts["designs"]
    dense_counts = record(PHYSICAL / "area/dense.json", sources)
    require(dense.report() == dense_counts, "changed dense layouts or cell counts")
    margins = record(PHYSICAL / "optimized/rates/input_margins.json", sources)
    fanout_guards = {(r["corner"], r["period_ps"]):r for r in margins}
    require(len(fanout_guards) == len(margins), "duplicate TX4 margin record")
    references = {tag: record(PHYSICAL / f"reference/results/{CUT}_{tag}.json", sources) for tag in CORNERS}
    cm = {key: record(PHYSICAL / f"reference/results/{key}.json", sources)
          for key in ("tile_cm3100_tt", "tile_cm3100_tt_cellrc")}
    rc = tile_metrics.cellrc(record(PHYSICAL / "reference/timing.json", sources), cm)
    trials, grouped = {}, {}
    for row in traces:
        if row["operation"] != "tile" or row["kind"] == "native":
            continue
        run = record(ROOT / row["trace_path"], sources, row["trace_sha256"])
        tag, period = row["corner"], row["period_ps"]
        rev = row.get("revision", row["kind"])
        ref = references[tag]
        case = tile_metrics.reads(run, row, ref)
        case.update(**burst_supply(run["supply_energy_pj"], run["source"]["stop_ps"], row["launches"]))
        if rev == "fanout":
            guard = fanout_guards.pop((tag, period))
            require(guard["samples_sha256"] == run["samples_sha256"], "different TX4 burst")
            case.update(tile_metrics.launch_clearance(run, guard))
        if "guards" in row:
            case.update(tile_metrics.launch_clearance(run, run["input_margins"]))
            require(row["guards"] == dict(tx_10pct_ps=case["tx_10pct_ps"], tx_50pct_ps=case["tx_50pct_ps"],
                    q_before_ps=case["min_before_ps"], q_after_ps=case["min_after_ps"]),
                    "different launch or Q margins")
            if "accepted" in row:
                require(row["accepted"] == row["launch_guard_passed"] == case["launch_guard_passed"],
                        "inconsistent launch guard verdict")
                case["accepted"] = row["accepted"]
        if "/compact/traces/" in row["trace_path"]:
            metric = verify_compact(Path(row["trace_path"]).stem)
            require(metric["passed"] and metric["trace_sha256"] == row["trace_sha256"] and
                    metric["read_ps"] == case["read_ps"] and metric["q_bits"] == case["stored_bits"],
                    "wrong compact trace or capture")
            case["min_product_lead_ps"] = metric["min_product_lead_ps"]
        if rev == "gasp":
            phase = record(PHYSICAL / "gasp/tile_phase.json", sources)
            require(phase["samples_sha256"] == run["samples_sha256"] and
                    all(test["events"] == 240 for test in phase["phase"]), "changed GasP phase measurement")
            case["phase"] = phase["phase"]
        else:
            if rev in ("sync", "v1b"):
                cost = area["registered_tile" if rev == "sync" else "grouped_tile"]
                require(case["period_ps"] > 0 and run["spine_wn_um"] == cost["spine_wn_um"]
                        and not run["tapered"] and list(map(len, run["pins"]["spines"])) == [17]*4
                        and (tag != "tt" or row.get("split")
                             or cost["source_sha256"]["run.sp"] == run["deck_sha256"]),
                        f"different {rev} area or chain")
                if row.get("split"):
                    original = record(PHYSICAL / "sync/tile_tt.json", sources)
                    def clock_cells(d):
                        return Counter(line.split()[-1] for line in d["clock"]["cells_and_wires"]
                                       if line.startswith("X"))
                    require(clock_cells(original) == clock_cells(run) and
                            original["includes_sha256"] == run["includes_sha256"],
                            "split clock area changed")
                    case["min_capture_skew_ps"] = row["min_capture_skew_ps"]
                if rev == "v1b":
                    require(all(cost[k] == footprint[k] for k in ("prefill_um2", "deck_um2", "transistor_count")),
                            "grouped tile footprint mismatch")
            elif rev in ("primary", "strong", "strong_gds", "inset_gds", "cut2_psbuf"):
                cost = tile_metrics.dense_area(run, rev, dense_counts["designs"])
                case["extracted_arithmetic"] = rev.endswith("_gds")
                case["area_key"] = cost["topology"] + ("_" + cost["profile"] if cost["profile"] else "")
                case["spine_wn_um"] = run["spine_wn_um"]
            else:
                require(run["tapered"] and run["by_output"] and run["spine_wn_um"] == 1.15,
                        f"wrong spine on {rev}")
                key = f"{tag}_{period}ps"
                if rev in ("grouped", "grouped_split"):
                    cost = designs["grouped_tile"]
                    if tag == "tt":
                        grouped[rev] = run
                else:
                    cost = counts["fanout" if rev.startswith("fanout") else rev]
                    if rev.startswith("fanout") and key not in cost["connected_decks_sha256"]:
                        cost = designs["fanout"]["tile"]
                    require(run["graph_sha256"] == cost["graph_sha256"], "changed optimized graph")
                # Faster read experiments change timing and observation clauses in
                # the deck. The verifier regenerates their decks from this graph.
                if rev != "grouped_split" and (key in cost["connected_decks_sha256"] or "read_trials" not in row):
                    require(cost["connected_decks_sha256"][key] == run["deck_sha256"],
                            "circuit differs from counted deck")
            case.update(**{k:cost[k] for k in ("deck_um2", "prefill_um2", "transistor_count")},
                        **rates(period, cost["prefill_um2"]))
        name = tile_metrics.trial_name(row)
        require(name not in trials, "duplicate tile trial")
        trials[name] = case
    require(not fanout_guards, "TX4 launch guards lack matching traces")
    trials["grouped_split_tt_900"]["row_shift_ps"] = tile_metrics.split_rises(
        grouped["grouped"], grouped["grouped_split"])
    load = tile_metrics.load_shift(record(PHYSICAL / "review/phase_tile_grouped.json", sources),
                                   record(PHYSICAL / "review/tile_samples.json", sources))
    failed = record(PHYSICAL / "extracted/evidence/spines_sized_tt.json", sources)
    route = record(PHYSICAL / "wires/spines.json", sources)
    base = trials["v1b_tt_1000"]
    connected = dict(**base, energy_vs_cut=round(base["supply_energy_pj"]/references["tt"]["supply_energy_pj"], 4),
                     vs_cut=crossover(base["period_ps"], base["prefill_um2"], cut),
                     fixed_spine_rc=routed_failure(failed, route, references["tt"]["words"]))
    return dict(connected_tile=connected, transistor_tiles=trials, tile_load=load, cellrc_crossings_ps=rc,
                lean_rejections=lean_rejections(sources, dense_counts["designs"]))


def fast_replays(sources):
    """Check longer streams without treating the fitted gate model as a transient."""
    folder = PHYSICAL / "optimized/rates"
    windows = record(folder / "launch_window.json", sources)
    clearance = {item["period_ps"]: item["slew_start_clearance_ps"] for item in windows}
    results = {}
    for tag, periods in (("tt", (520, 480, 460, 450)), ("ff", (330,)), ("ss", (1600,))):
        stem = "ss2450" if tag == "ss" else "accelerated"
        baseline = record(EDA / f"surfing/native/results/{stem}.json", sources)
        ref, = (r for r in baseline["cases"] if r["name"] == "tile" and r["corner"] == tag)
        for period in periods:
            path = folder / f"{tag}{period}"
            report = record(path / "replay.json", sources)
            case = report["random_and_directed"]
            adjacent = report["adjacent_pairs"]
            evidence(path / "timing.json", sources, case["timing_file_sha256"])
            evidence(path / "tx4.json", sources, case["tx_file_sha256"])
            require(all(case[k] == ref[k] for k in ("words_sha256", "expected_sha256", "graph_sha256",
                    "cells_sha256", "io_file_sha256")) and case["profile"] == "fanout/1.15" and
                    case["period_ps"] == case["tx_period_ps"] == period and case["capture_cycles"] == 3
                    and case["corner"] == tag, f"{path.name} model or traffic changed")
            require(report["coverage"] == dict(launches=324, cells=1524, incomplete_cells=0,
                                                covered=27888, total=27888), "incomplete transition coverage")
            for trial, n in ((case, 10240), (adjacent, 324)):
                passed = trial["good"] == n and not any(trial["errors"].values())
                require(trial["launches"] == n and trial["bit_checks"] == 40*n and
                        trial["outside_table"] == 0 and trial["passed"] == passed and
                        (not passed or (trial["expected_sha256"] == trial["observed_sha256"] and
                         min(trial["margins_ps"].values()) >= 0)), "inconsistent fast replay")
            entry = dict(period_ps=period, read_ps=period*3 + case["capture_shift_ps"], passed=case["passed"],
                         adjacent_passed=adjacent["passed"], recovery_flags=case["errors"]["recovery"],
                         margins_ps={k:round(case["margins_ps"][k], 3)
                                     for k in ("overlap", "recovery", "setup", "hold")})
            if tag == "tt":
                entry["tx_bank_clearance_ps"] = clearance[period]
            if not case["passed"]:
                entry["first_error"] = {k:case["first_error"][k] for k in ("launch", "node", "kind")}
            results[path.name] = entry
    # This profile uses all six measured waves and repeats the last leaf schedule.
    old = record(folder / "tt460/replay.json", sources)
    for period, offset in ((460, 41), (400, 70)):
        path = folder / f"tt{period}_d{offset}"
        report = record(path / "replay.json", sources)
        trace = record(PHYSICAL / f"optimized/traces/fanout_tt_tile_taper_wn1.15_{period}ps_d{offset}.json", sources)
        evidence(path / "leaves.json", sources, report["leaves_sha256"])
        require(all(report[k] == trace[k] for k in ("samples_sha256", "graph_sha256"))
                and report["cells_sha256"] == old["random_and_directed"]["cells_sha256"],
                "unmatched centered-input model")
        for key, n in (("random_and_directed", 10240), ("adjacent_pairs", 324)):
            row = report[key]
            require(row["launches"] == n and row["receiver"]["capture_ps"] == trace["q"][0]["time_ps"]
                    and row["words_sha256"] == old[key]["words_sha256"] and not row["outside_table"]
                    and row["observed_sha256"] == old[key]["expected_sha256"],
                    "changed measured-leaf replay")
            if period == 460:
                require(row["good"] == n and row["passed"] and row["lead_2"]["positive"] == n-2
                        and row["lead_2"]["minimum_ps"] > 0 and min(row["margins_ps"].values()) > 0,
                        "failed three-word overlap")
            else:
                require(not row["passed"] and row["errors"]["recovery"] > 0 and
                        row["first_error"]["kind"] == "recovery" and row["margins_ps"]["recovery"] < 0,
                        "missing recovery failure")
        row = report["random_and_directed"]
        entry = dict(margins_ps=row["margins_ps"])
        if row["passed"]:
            entry["lead_2"] = row["lead_2"]
        else:
            entry.update(recovery_flags=row["errors"]["recovery"], first_error=row["first_error"])
        results[path.name] = entry
    return results


def receiver_screen(sources, area):
    """Change receiver limits alone on each matched spine and input sequence."""
    from surfing.variation import fixed, cadence, fields, windows

    study = record(EDA / "surfing/variation/fixed.json", sources)
    require(study["long"] == fields.stimulus(10000) and study["short"] == fields.stimulus(512)
            and study["holdout"]["first_draw"] == 64, "changed receiver stress traffic")
    results = {}
    for tag in CORNERS:
        cases = study["corners"][tag]
        period = cases["original"]["period_ps"]
        results[tag] = dict(period_ps=period, **rates(period, area))
        for name in ("original", "sense2"):
            data = cases[name]
            network, tx = fixed.network(tag, revised=name == "sense2")
            require(data["sha256"] == cadence.hashes(network) and tx == data["tx_sha256"] and
                    period == network.period == data["period_ps"], "unmatched receiver or clock")
            signed = data["long"]
            counts = stress_counts(dict(long=signed, short=dict(
                independent=[v["first"] for v in data["independent"]])), period)
            more = data["holdout"]["independent"]
            require(len(more) == 32 and counts["nominal"] and
                    all(e["outside_table"] == 0 for e in signed.values()),
                    "incomplete receiver study or extrapolated response")
            guarded = windows.scan(signed, period)["20"]["phase_ps"]["0"]
            results[tag][name] = dict(confirmation_passes=sum(v["first"] is None for v in more),
                                      guard20_passes=guarded["signed_passes"], **counts)
    return results


def macro_controls(sources):
    """Reconstruct the arrival spread even when an intermediate pulse is too weak."""
    from surfing.macro import run

    report = record(PHYSICAL / "macro/resolution.json", sources)
    evidence(PHYSICAL / "macro/eight.json", sources, report["reference_sha256"])
    rows = {row["name"]: row for row in report["runs"]}
    for mode in ("on", "off"):
        for step in (2, 6):
            traces = []
            for label, shift in (("early", -50), ("late", 50)):
                base = f"eight_{mode}_{label}"
                name = base + ("_2ps" if step == 2 else "")
                row = rows[name]
                trace = record(PHYSICAL / f"macro/traces/{name}.json", sources, row["trace_sha256"])
                require(row["electrical_sha256"] == rows[base]["electrical_sha256"] and
                        row["deck_sha256"] == trace["deck_sha256"] and
                        trace["deck_args"]["step"] == row["step_ps"] == step and
                        trace["source"]["words"] == [7]*4 and trace["source"]["period_ps"] == 915 and
                        trace["controls"] == dict(assisted=mode == "on", shift_mv=shift) and
                        row["output_words"] == [4]*4 and row["metal_passed"] == (mode == "on"),
                        f"unmatched eight-stage control {name}")
                if mode == "off":
                    require([r["launch"] for r in row["weak"]] == list(range(4)) and
                            all(r["rail"] == "r4_2t" and r["peak_v"] < 1.62 for r in row["weak"]),
                            "different weak relay in unassisted control")
                traces.append(trace)
            pair = report["pairs"][f"{mode}_{step}ps"]
            require(pair["stage_spread_ps"] == run.contrast(*traces) and
                    pair["stage_relative_spread_ps"] == run.contrast(*traces, relative=True),
                    "different pulse spread on extracted arithmetic")
    return report["pairs"]


def extracted_adders(sources):
    from check.verify import verify_controls

    result = {}
    for label, stem in (("five", "results"), ("eight", "eight")):
        report = json.loads((PHYSICAL / f"macro/{stem}.json").read_bytes())
        macro = report["geometry"]
        result[label] = {k: macro[k] for k in ("drawing_sha256", "footprint_um2", "cell_area_um2",
                                               "routed_nets", "resistors", "capacitors", "signal_probes")}
        require(round(macro["width_um"] * macro["height_um"], 4) == macro["footprint_um2"],
                "extracted adder area mismatch")
        if label == "five":
            result[label]["relative_spread_ps"] = verify_controls(report)
            result[label]["spread_ps"] = report["stage_spread_ps"]
        else:
            result[label]["paired_controls"] = macro_controls(sources)
    return result


def comparison():
    from check.verify import verify

    sources = {}
    layouts = controls(sources)
    verify_replay(layouts, sources)
    graph = settled(sources)
    footprint = area(sources, layouts, graph)
    replay = burst(sources)
    traces = [{k: round(v, 4) if isinstance(v, float) else v for k, v in row.items()}
              for row in verify()]
    shared = fanout_screen(sources, layouts[CUT])
    routes = route_areas(sources, footprint)
    t, a = replay["tt"]["period_ps"], footprint["prefill_um2"]
    replay["tt"].update(**rates(t, a), vs_cut=crossover(t, a, layouts[CUT]))
    return dict(controls=layouts, graph=graph, phase=restoration(sources), tt_thresholds=thresholds(sources),
                pipeline_controls=pipeline_controls(sources),
                pipeline_floor=pipeline_controls(sources, floor=True),
                compact_wires=compact_wires(sources),
                loaded_capture=loaded_capture(sources),
                compact_thresholds=compact_thresholds(sources),
                compact_witness=compact_witness(sources),
                compact_counterexample=compact_counterexample(sources),
                compact_reset=compact_reset(sources),
                compact_dots=compact_dots(sources),
                captured_dot=captured_dot(sources, "routed"),
                captured_dot_tight=captured_dot(sources, "tight"),
                registered_dot=registered_route(sources, "registered-dot"),
                registered_dot_early=registered_route(sources, "registered-dot-early"),
                registered_tile_640=registered_route(sources, "registered-tile-640"),
                registered_tile=registered_route(sources, "registered-tile"),
                powered_driver=powered_driver(sources),
                matched_energy=matched_energy(sources),
                stream_comparison=stream_comparison(sources),
                weak_power=weak_power(sources),
                dot8_gate=dot8_gate(sources),
                loaded_corners=loaded_corners(sources),
                directed_tx4=directed_tx4(sources),
                cut2_window=cut2_window(sources),
                tt_dot4=connected(sources, "tile"), tt_gasp=connected(sources, "gasp"),
                tt_dot4_control=phase_control(sources), fanout=shared,
                receiver_screen=receiver_screen(sources, shared["prefill_um2"]),
                registered_controls=registered_controls(sources, layouts),
                **transistor_tiles(sources, traces, footprint, layouts[CUT]),
                fast_replays=fast_replays(sources),
                route_areas=routes,
                matched_variation=matched_variation(sources, routes, shared),
                extracted_adder=extracted_adders(sources), tt_dot4_failure=directed_dot(sources),
                ff_dot4_failure=ff_projection(sources),
                replay=replay, ss_gate_probe=gated_source(sources),
                variation=variation(sources, layouts),
                area=footprint, tt_relay_limit=density_limits(sources, footprint, layouts[CUT]),
                pulse_traces=traces, sha256=sources)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print a fresh comparison to stdout")
    args = parser.parse_args()
    report = comparison()
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
        return
    saved = json.loads((HERE / "comparison.json").read_bytes())
    require(saved == report, "saved comparison changed, inspect audit.py --json")
    capture, wired = report["loaded_capture"], report["compact_wires"]["heavy"]
    powered = report["registered_tile"]
    print(f"TT registered TX2, six useful launches at {powered['period_ps']} ps,"
          f" {powered['matching_bits']} matching bits, {powered['capture_ps']} ps capture root,"
          f" {powered['read_ps']} ps output read, hold margin {powered['margin_ps']['hold']:.3f} ps.")
    if not powered["stress_passed"]:
        reset = powered["counterexample"]
        print(f"TT registered TX2 rejected under stress. {reset['pin']} reached {reset['volts']:.5f} V on reset.")
    ratios = report["matched_energy"]["tile624_over_pipe2d"]
    print(f"TT624 / pipe2d VDD energy ratios {ratios['burst_pj_per_tile']:.2f}× for the burst,"
          f" {ratios['occupied_pj_per_cycle']:.2f}× for three occupied cycles.")
    for name in ("guide640_coupled", "tile650_coupled", "guide660_coupled", "tile680_coupled"):
        local = report["compact_wires"][name]
        if not local["stress_passed"]:
            reset = local["counterexample"]["max_reset"]
            print(f"TT TX2 {local['period_ps']} ps rejected. {reset['pin']} reset to"
                  f" {reset['volts']:.5f} V despite correct center reads.")
            continue
        print(f"TT TX2 six-word burst, coupled wires, {local['period_ps']} ps period,"
              f" {local['read_ps']} ps latch read, TX lead {local['rx_lead_ps'][0]:.2f} ps,"
              f" highest reset voltage {local['max_reset']['volts']:.5f} V.")
    print(f"TT tail3 captured {capture['stored_bits']} bits with 40 flops at {capture['period_ps']} ps,"
          f" Q read {capture['read_ps']} ps. Routed cut2 passed at {wired['period_ps']} ps"
          f" with a {wired['read_ps']} ps latch read and partial overlap.")
    failed = report["compact_counterexample"]
    print(f"TT tail3 at {failed['period_ps']} ps failed Q{failed['failed_bit']}"
          f" on launch {failed['launch']} of the eight-word test.")
    reset = report["compact_reset"]
    print(f"TT tail3 at {reset['period_ps']} ps had {reset['missed_reset']['sbuf']} incomplete relay"
          f" resets despite correct 1540 ps reads on the eight-word test.")
    for tag in CORNERS:
        trials = [v for k,v in report["transistor_tiles"].items() if k.startswith("fanout_")
                  and k.endswith(f"_{tag}_{v['period_ps']}")]
        fastest = min(trials, key=lambda v: v["period_ps"])
        guarded = min(v["period_ps"] for v in trials if v["launch_guard_passed"])
        print(f"{tag.upper()} TX4 output match, {fastest['period_ps']} ps launch interval,"
              f" {fastest['read_ps']} ps latch read, {fastest['million_tiles_s']:.2f} million tiles/s,"
              f" peak {fastest['peak_inflight']} complete words in flight."
              f" Input clearance at 10% was {fastest['tx_10pct_ps']:+.2f} ps."
              f" Shortest interval clearing 10% was {guarded} ps.")
    tile = report["connected_tile"]
    lo, hi = tile["lead_ps"]
    print(f"TT tile v1b in ngspice, {tile['stored_bits']} stored bits at {tile['period_ps']} ps spacing."
          f" New word led the first old result by {lo:.2f}–{hi:.2f} ps.")
    print(f"Six launches used {tile['supply_energy_pj']:.2f} pJ over {tile['stop_ps']/1000:g} ns."
          f" Separate fixed-spine RC test at {tile['fixed_spine_rc']['period_ps']} ps had"
          f" {tile['fixed_spine_rc']['bad_bits']} wrong bits by word.")
    eight, = (r for r in report["pulse_traces"] if r["kind"] == "extracted" and
              r["links"] == 5 and r["corner"] == "tt")
    print(f"Extracted TT adder, {eight['launches']} sums at {eight['period_ps']} ps,"
          f" peak {eight['peak_inflight']} words in flight, minimum lead {eight['min_lead_ps']:.2f} ps.")
    for name, row in report["controls"].items():
        tt = row["corners"]["tt"]
        print(f"{name:15s} {row['routed_um2']:6g} µm²  TT {tt['vcs_ps']} ps  "
              f"{tt['million_tiles_s']:.3f} million tiles/s in VCS")
    pair = report["phase"]["tt_links"]
    print(f"Verified {len(report['pulse_traces'])} decoded pulse traces. TT adder input spread"
          f" {pair['input_ps']} ps, residual {max(pair['on_ps']):.2f} ps assisted"
          f" / {max(pair['off_ps']):.2f} ps disabled.")
    negative = report["ff_dot4_failure"]
    print(f"FF dot product in ngspice at {negative['period_ps']} ps returned"
          f" {negative['actual']}, expected {negative['expected']}.")
    revised, = (r for r in report["pulse_traces"] if "repair" in r)
    print(f"Resizing the timing chain restored {revised['repair']['q_words']},"
          f" peak {revised['peak_inflight']} word in flight.")
    print("The original TT dot product lost bit 8 twice. The revised chain passed all eight words.")
    tt = report["replay"]["tt"]
    print(f"TT tile model at {tt['period_ps']} ps, {report['area']['prefill_um2']:.0f} µm² estimated."
          f" Fitted gates fail overlap at launch {tt['fitted']['first']['launch']}."
          f" Tapered margin {tt['tapered']['overlap_margin_ps']:+.2f} ps.")
    study = report["variation"]["tt"]
    print("TT routed gates and isolated-cell pulse model, 10,000 launches per pattern")
    for name, row in study["fields"].items():
        print(f"{name:15s} TT ±5% patterns {10-len(row['first_bad_5pct'])}/10,"
              f" independent {row['independent_passes']}/32")
    fit = study["fitted_grouped_taper"]
    print(f"TT grouped taper with fitted loads, 512 launches per pattern."
          f" ±5% patterns {10-len(fit['first_bad_5pct'])}/10, independent {fit['independent_passes']}/32")
    best = report["fanout"]["runs"]["tt_800"]
    print("Shared-transmitter model at 800 ps with ±20 ps read guard,"
          f" {best['signed_at_2t']['20']}/10 patterns pass.")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, TypeError, ValueError) as exc:
        sys.exit(str(exc))
