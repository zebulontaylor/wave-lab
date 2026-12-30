#!/usr/bin/env python3
"""Replay the same-kernel Pareto comparison from the three sibling checkouts."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from math import ceil, isclose
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import quote

from frontier import CORNERS, GRIDS, GUARDS, MODES, frontier, require, scenarios

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
WORK = LAB.parent
PHYSICAL, EDA = WORK / "wave-physical", WORK / "wave-eda"
sys.path[:0] = [str(LAB), str(EDA), str(PHYSICAL)]
CAL = HERE.parent / "calibration"
SAVED = HERE / "results.json"
SURFING = HERE.parent / "surfing/comparison.json"
DOT = PHYSICAL / "surfing/compile_dot/fast/comparison.json"
ROUTED_DOT = DOT.with_name("routed.json")
SINGLE_RAIL = PHYSICAL / "surfing/single_rail/evidence/results.json"
OPTIMIZED_DOTS = SINGLE_RAIL.with_name("optimized.json")
REJECTED_DOTS = SINGLE_RAIL.with_name("rejected.json")
NEAR_NS = SINGLE_RAIL.parent / "near_ns"
LEAN_TILE = SINGLE_RAIL.with_name("tile.json")
SPLIT_TILE = SINGLE_RAIL.with_name("tile_split.json")
SPLIT_TILE_1550 = SINGLE_RAIL.with_name("tile_split_1550.json")
SHARED_TILES = {LEAN_TILE: "p15_tile", SPLIT_TILE: "p24_tile", SPLIT_TILE_1550: "p24_tile_1550"}
FOLDED_DOT = PHYSICAL / "surfing/compile_tx2/evidence/routed/test.json"


def relative(path):
    return str(path.relative_to(WORK))


class Sources:
    """Keep the results reproducible without local route, CAE or ngspice directories."""

    def __init__(self):
        self.hashes = {}

    def track(self, path):
        raw = path.read_bytes()
        self.hashes[relative(path)] = sha256(raw).hexdigest()
        return raw

    def read(self, path):
        return json.loads(self.track(path))


def paths(sources, layouts):
    records = {}
    for name, layout in layouts.items():
        file = PHYSICAL / "pareto/route" / (name + ".json")
        if not file.is_file():
            continue
        data = sources.read(file)
        require(data["trial"] == name and data["bits"][:2] == [64, 40]
                and data["sha256"]["routed.v"] == layout["netlist_sha256"]
                and abs(data["area_um2"] - layout["area_um2"]) <= .5
                and data["clock_sinks"] == sum(data["bits"]) == sum(data["stage_widths"])
                and len(data["stage_widths"]) == layout["register_depth"] + 1,
                f"{name}: different routed tile")
        corners = {}
        for tag, c in data["corners"].items():
            require(c["ideal_floor_ps"] == max(c["max_same_pin_aperture_ps"] + 40, c["pulse_floor_ps"]),
                    f"{name}: changed aperture bound")
            for role, sign in (("setup", 1), ("hold", -1)):
                path = c[role]
                bound = (path["clock_to_q_ps"] + path["logic_ps"] + path["wire_ps"] +
                         path["launch_minus_capture_ps"] - path["crpr_ps"] + sign*path[role+"_ps"])
                require(abs(bound - path["bound_ps"]) < .05, f"{name}: inconsistent {role} path")
            corners[tag[:2]] = c
        require(set(corners) == set(CORNERS), f"{name}: missing path breakdown")
        records[name] = dict(corners=corners, source=relative(file), registers=data["clock_sinks"],
                             trial_sha256=data["sha256"]["trial.json"], widths=data["stage_widths"],
                             delay_area=data["delay_area_um2"], clock_buffers=data["clock_buffers"])
    return records


def read_controls(sources):
    from reports.surfing.tile_metrics import dense_area
    from reports.surfing.check.decode import result
    folder = PHYSICAL/"surfing"
    designs = sources.read(folder/"area/dense.json")["designs"]
    for shift, failure, limits in ((0, "storage", None), (20, "storage", None), (40, "guard", [12.5, 12.5])):
        suffix = f"_s{shift}" if shift else ""
        run = sources.read(folder/f"lean/traces/cut2_inset_gds_tt_480_d70{suffix}.json")
        dense_area(run, "inset_gds", designs)
        require(run["accepted"] is False and run["failure"]["kind"] == failure
                and run.get("guard_ps") == limits and (run["read_cycles"], run["read_shift_ps"]) == (3, shift)
                and (limits or run["failure"]["nodes"] == ["q8"]), "changed inset read control")
    repair = sources.read(folder/"compact_wire/evidence/repair.json")
    matched, = [row for row in repair["read_trials"] if row["delay_ps"] == 2100]
    require(repair["verdict"] == "fail" and repair["source"]["period_ps"] == 920 and
            repair["errors"]["data_runt"] == 1 and len(matched["reads"]) == 4 and
            repair["quality"]["transmitters"]["min_peak"]["pin"] == "t249" and
            not any(r["bad_bits"] for r in matched["reads"]) and
            len(repair["source"]["words"]) == 4, "different routed short-cell control")
    held = sources.read(EDA/"surfing/inset/tail480_witness.json")
    for shift, margins in [(60, [5, 87.5]), (100, [45, 47.5])]:
        read, = (r for r in held["reads"] if (r["cycles"], r["shift_ps"]) == (3, shift))
        require(read["passed"] and read["guard_ps"] == margins and len(read["q"]) == 8
                and [r["word"] for r in read["q"]] == [result("tile", word) for word in held["source"]["words"]],
                "different extended 480 ps witness")


def row_splits(sources):
    """These offsets affect selected evaluation transistors, not a global delay factor."""
    folder = PHYSICAL/"surfing/lean_ocv"
    trials = []
    for path in sorted(folder.glob("*.json")):
        if path.stem == "screen":
            continue
        case = sources.read(path)
        rows = case["verified_devices_by_mv"]
        split = case["split"]
        require(rows["25"] == rows["-25"] > 0 and case["corner"] == "tt"
                and len(case["source"]["words"]) == 6, "wrong row split")
        if split["accepted"]:
            require(split["launch_guard_passed"] and min(split["guard_ps"]) >= 20
                    and len(split["q"]) == 6 and not split["pulses"]["runts"]
                    and not split["pulses"]["wrong_sequences"], "invalid split pass")
        trials.append(dict(source=relative(path), name=case["design"], profile=case["profile"],
                           drive=case["spine_wn_um"], period=case["source"]["period_ps"],
                           read=case["read_ps"], passed=split["accepted"],
                           margin=split.get("guard_ps"), reason=split.get("failure", {}).get("kind")))
    return trials


def connected_tiles(sources, report):
    """Separate the routed held-output circuit from the circuit with loaded clocks."""
    from reports.surfing.audit import compact_wires, loaded_capture, registered_route

    captured = loaded_capture(sources.hashes)
    trials = compact_wires(sources.hashes)
    wires = trials["heavy"]
    require(captured == report["loaded_capture"] and trials == report["compact_wires"],
            "refresh the extracted-wire and loaded-capture comparisons")
    require(wires["verdict"] == "pass" and min(captured["margin_ps"].values()) > 0
            and min(captured["launch_slack_ps"].values()) > 0, "unqualified connected circuit")
    out = {}
    for name, row, file, bounds, kind, group in (
            ("loaded_tt_480", captured, "readout/tail3.json", captured["common_ps"],
             "SPICE · clocked I/O", "loaded"),
            ("wire_tt_960", wires, "compact_wire/evidence/heavy.json", wires["common_q_bands_ps"][0],
             "SPICE · routed RC", "cut2_strong")):
        read = row["read_ps"]
        require(bounds[0]+20 <= read <= bounds[1]-20 and row["stored_bits"] == 40*row["launches"],
                "invalid common sample or stored width")
        out[name] = dict(period=row["period_ps"], area=row["prefill_um2"], latency=read,
                         launches=row["launches"], source="wave-physical/surfing/"+file, group=group,
                         kind=kind, accepted=True, clear=True, corner="tt", peak=row["peak_inflight"],
                         before=round(read-bounds[0], 3), after=round(bounds[1]-read, 3))
    out["loaded_tt_480"].update(pj=captured["pj_per_launch"], slack=captured["margin_ps"],
                                launch=min(captured["launch_slack_ps"].values()))
    out["wire_tt_960"].update(pj=wires["energy_per_launch_pj"], routed=True, core=wires["core_um2"])
    for name, row in report.items():
        if name == "registered_tile" or name.startswith("registered_tile_"):
            circuit = registered_route(sources.hashes, name.replace("_", "-"))
            require(circuit == row, "refresh the clocked TX2 comparison")
            out[name] = clocked_tile(sources, circuit)
    return out, trials


def stream_evidence(sources, report, demo):
    """Present electrical controls and the unmeasured placement on separate terms."""
    from reports.surfing.audit import dot8_gate, loaded_corners, stream_comparison, weak_power

    rows = {}
    for check in (stream_comparison, dot8_gate, loaded_corners, weak_power):
        name = check.__name__
        rows[name] = check(sources.hashes)
        require(rows[name] == report[name], f"refresh the {name} comparison")
    for tag, row in rows["loaded_corners"].items():
        # FF and SS have separate clock schedules. The loaded TT repeat has
        # no independent clearance for the known 624 ps reset failure.
        period = row["period_ps"]
        passed = tag != "tt"
        point = dict(period=period, area=row["area_um2"], latency=row["read_ps"],
                     corner=tag, group="loaded_pvt", source=row["source"],
                     kind="SPICE · 8 extra clock loads", drive=row["phase_ps"],
                     launches=row["launches"], capture=row["cycles"]*period,
                     leaf_delay=row["leaf_delay_ps"], slack=row["margin_ps"],
                     launch=min(row["launch_slack_ps"].values()), peak=2 if row["complete_overlap"] else 1,
                     pj=round(row["energy_pj"]/row["launches"],6), accepted=passed, clear=True)
        if not passed:
            point.update(rejected="624 ps reset challenge unresolved with added clock loads", short_pass=True)
        demo["loaded_pvt_"+tag] = point
    trial = rows["weak_power"]
    primary = trial["cases"]["matched"]
    folder = PHYSICAL/"surfing/power_tile/evidence"
    point = dict(period=primary["period_ps"], area=primary["area_projection_um2"],
                 latency=primary["read_ps"], corner="tt", group="weak_rc",
                 source=relative(folder/"matched/results.json"),
                 challenge=relative(folder/"stress/results.json"),
                 kind="SPICE · inherited wires", drive=primary["phase_ps"],
                 launches=primary["inputs"], capture=primary["cycles"]*primary["period_ps"],
                 leaf_delay=primary["leaf_delay_ps"], slack=primary["capture_margin_ps"],
                 launch=min(primary["launch_margin_ps"].values()), peak=2 if max(primary["lead_ps"])>0 else 1,
                 pj=trial["power"]["burst_pj_per_tile"], accepted=trial["passed"], clear=True)
    if not trial["passed"]:
        point.update(rejected="nine-word electrical failure", short_pass=True)
    demo["weak_rc_tt"] = point
    return rows


def clocked_tile(sources, circuit):
    """Use the port read time for latency and retain the separate capture edge."""
    from reports.surfing.check.decode import result as arithmetic

    path = circuit["trace_path"]
    run = sources.read(WORK/path)
    net = run["annotation"]
    n = circuit["launches"]
    require(net["route"] == "tile_reg" and run["corner"] == "tt" and net["coupled"]
            and circuit["stored_bits"] == 40*n and len(run["output"]["bits"]) == 40,
            "expected a full 2×2 registered TX2 tile")
    bank = run["output"]
    samples = [r for r in bank["capture"] if r["launch"] is not None]
    matches = sum(40-(r["word"] ^ arithmetic("tile", run["source"]["words"][r["launch"]])).bit_count()
                  for r in samples)
    worst = min(bank["bits"], key=lambda b: b["hold_ps"])
    budget = bank["budget_ps"]["hold"]
    require(matches == circuit["matching_bits"] and
            abs(worst["hold_ps"]-budget-circuit["margin_ps"]["hold"]) < .001,
            "changed port read or capture budget")
    lead = circuit["lead_ps"]
    handoffs = run["handoffs"][:n-1]
    peak = 1+max(sum(r["old_rx_ps"][0] > h["tx"]["rise_ps"][1] for r in handoffs[:i+1])
                 for i,h in enumerate(handoffs))
    accepted = circuit["passed"] and circuit.get("stress_passed", True)
    if accepted:
        require(circuit["output_passed"] and matches == 40*n and min(circuit["margin_ps"].values()) >= 0 and
                min(circuit["launch_slack_ps"].values()) >= 0 and not run["errors"],
                "unqualified registered circuit")
    result = dict(period=circuit["period_ps"], latency=circuit["read_ps"], capture=circuit["capture_ps"],
                  leaf_delay=circuit["leaf_delay_ps"], corner="tt", group="tile_reg", source=path,
                  layout=relative(PHYSICAL/"surfing/registered_route/tile_reg.json"),
                  kind="SPICE · clocked RC", drive=circuit["data_offset_ps"],
                  launches=n, slots=circuit["clock_periods"], area=circuit["cell_area_um2"],
                  core=circuit["core_um2"], slack=circuit["margin_ps"],
                  launch=min(circuit["launch_slack_ps"].values()), pj=circuit["energy_per_launch_pj"],
                  lead=lead, peak=peak, accepted=accepted, clear=accepted,
                  matching=matches, hold_bit=worst["bit"], hold=worst["hold_ps"], budget=budget)
    if circuit.get("stress_passed") is False:
        witness = circuit["counterexample"]
        sources.read(WORK / witness["source"])
        result.update(witness=witness["source"],
                      rejected=f"{witness['matching_bits']} matching stress bits, "
                               f"{witness['pin']} reset {witness['volts']:.5f} V exceeds 0.18 V")
    elif not accepted:
        margins = list(circuit["margin_ps"].items()) + list(circuit["launch_slack_ps"].items())
        misses = [f"{name} {v:g} ps" for name, v in margins if v < 0]
        result["rejected"] = ", ".join(misses or run["errors"])
    return result


def layout_file(name):
    folder = "compact_repairs" if name == "cut2_guide" else "compact_route"
    return PHYSICAL / "surfing" / folder / (name+".json")


DIRECTED = {
    "tile680_coupled": ("complement", "extremes"),
    "tile650_coupled": ("extremes", "neighbor"),
    "guide640_coupled": ("complement", "extremes"),
}


def directed_probe(sources, key, kind, run, read):
    """Match a targeted transistor run to the forecast's pulse trace and read phase."""
    folder = EDA / "surfing/transfer/routed"
    stem = key.removesuffix("_coupled") + "_" + kind
    path = folder / (stem + "_observed.json")
    trial = sources.read(path)
    plan = sources.read(folder / (stem + "_plan.json"))
    cap = trial["capture"]
    matches = (trial["case"] == stem if kind == "complement" else
               plan["deck_sha256"] == trial["deck_sha256"])
    reset = trial["worst_reset"]
    counterexample = stem in ("tile650_neighbor", "guide640_extremes")
    if stem == "guide640_extremes":
        alt = trial["alternate"]
        require(trial["verdict"] == "fail" and trial["errors"] == dict(data_overlap=1, sink_overlap=2, fixed_read=1)
                and reset["pin"] == "n331" and reset["volts"] > .18 and not cap["inside"]
                and [t["bad_bits"] for t in cap["trials"]] == [1,0,0] and "q18" in cap["trials"][0]["failure"]
                and alt["verdict"] == "fail" and alt["capture"]["center_ps"] == 1940
                and alt["capture"]["inside"] and alt["errors"] == dict(data_overlap=1, sink_overlap=2),
                "changed guided stress result")
    elif counterexample:
        require(trial["verdict"] == "fail" and trial["errors"] == {"data_overlap":1, "sink_overlap":2}
                and reset["pin"] == "n574" and reset["volts"] > .18,
                "different reset failure")
    else:
        require(trial["verdict"] == "pass" and not trial["errors"], "directed test failed")
    require(matches and plan["reference_sha256"] == run["samples_sha256"]
            and cap["reference"] == key and cap["center_ps"] == read == plan["read_ps"]
            and cap["bits_per_trial"] == 40*plan["launches"]
            and [t["delay_ps"] for t in cap["trials"]] == [read-20, read, read+20]
            and (stem == "guide640_extremes" or cap["inside"] and not any(t["bad_bits"] for t in cap["trials"])),
            f"{stem}: directed input test changed")
    return dict(source=relative(path), launches=plan["launches"], reset=reset, passed=not counterexample)


def routed_corners(sources, demo, routing):
    """Join the same routed tile across PVT. Row offsets are controls, not new speeds."""
    from reports.surfing.check.decode import result as arithmetic
    from surfing.routed_pvt.run import complete_overlap
    folder = PHYSICAL / "surfing/routed_pvt"
    perturbations = {
        "split": ("split", [25, -25]), "guide_split": ("split", [25, -25]),
        "guide_reverse": ("reverse", [-25, 25]), "guide_fast_clock": ("differential", [25, 25]),
    }
    for name in (*perturbations, "ss", "guide_ss", "ff_auto", "ff", "guide_ff"):
        path = folder / (name+".json")
        data = sources.read(path)
        base = "guide640_coupled" if name.startswith("guide_") else "tile680_coupled"
        ref = sources.read(WORK/demo[base]["source"])
        tag, net = data["corner"], data["annotation"]
        period, words = data["source"]["period_ps"], data["source"]["words"]
        split, shifts = perturbations.get(name, (None, [0, 0]))
        spine = {"nmos": -25, "pmos": 25} if split == "differential" else None
        tag_expected = "tt" if split else "ff" if "ff" in name else "ss"
        require(tag == tag_expected and data["data_offset_ps"] == ref["data_offset_ps"] and
                words == ref["source"]["words"] and len(words) == 6 and complete_overlap(data)
                and all(net[k] == ref["annotation"][k] for k in ("coupled", "graph_sha256", "spef_sha256"))
                and not data["launch"]["failures"] and data["verified_offsets"] == (6288 if spine else 6064 if split else 0)
                and data["row_shift_mv"] == shifts and data.get("spine_shift_mv") == spine,
                f"{name}: changed process or stimulus")
        errors = {"ss": {"fixed_read": 1}, "ff_auto": {"solver_warning": 1}}.get(name, {})
        require(data["errors"] == errors and (data["verdict"] == "pass") == (not errors),
                f"{name}: changed read or transient")
        supply, quality = data["supply_v"], data["quality"]
        if tag == "ff" and name != "ff_auto":
            start = data["startup"]
            require(start["quiet_start_ps"] == 1500 and start["quiet_max_v"] < .1*supply
                    and start["clear_min_v"] > .9*supply and not start["messages"]
                    and start["clear_10_ps"] < start["first_receiver_50_ps"],
                    "startup reset or solver warning")
        require(all(not q["incomplete_groups"] and q["observed_rises"] == q["expected_rises"]
                    and q["min_peak"]["volts"] >= .9*supply and q["max_reset"]["volts"] < .1*supply
                    for q in quality.values()), f"{name}: failed pulse")
        chosen = data["centered_read_ps"] if name == "ss" else data["fixed_read_ps"]
        reads = {r["delay_ps"]:r["reads"] for r in data["read_trials"]}
        for offset in (chosen-20, chosen, chosen+20):
            require(len(reads[offset]) == len(words) and all(
                not w["bad_bits"] and int(w["high"],16) == arithmetic("tile", x)
                for w,x in zip(reads[offset], words)), f"{name}: wrong read")
        lo,hi = next((a,b) for a,b in data["common_q_bands_ps"] if a+20 <= chosen <= b-20)
        control = dict(source=relative(path), read=chosen, period=period,
                       before=round(chosen-lo,3), after=round(hi-chosen,3))
        if split:
            require(period == demo[base]["period"] and chosen == demo[base]["latency"],
                    "different period or phase on split")
            demo[base][split] = control
            continue
        link = routing[base]
        key = "pvt_"+name
        leads = [r["tx"]["lead_rx_ps"] for r in data["handoffs"]]
        routing[key] = dict(**control, route=net["route"], layout=link["layout"], corner=tag,
                            nets=link["nets"], resistors=link["resistors"], caps=link["caps"],
                            taps=link["taps"], timing=link["timing"], input=data["data_offset_ps"],
                            peak=quality["timing"]["min_peak"]["volts"], reset=quality["gates"]["max_reset"],
                            bits=40*len(words), lead=[min(leads),max(leads)], limit=supply*.1,
                            passed=name!="ff_auto", errors=errors, original=data["fixed_read_ps"])
        if name != "ff_auto":
            require(data["pass_after_centering"], "uncleared original read")
            demo[key] = dict(**control, latency=chosen, route=key, routed=True, corner=tag,
                             launches=len(words), group=net["route"], area=demo[base]["area"],
                             core=demo[base]["core"], fast_peak=routing[key]["peak"],
                             kind="SPICE · coupled RC"+(" · recentered" if name=="ss" else
                                                        " · after reset" if tag=="ff" else ""),
                             pj=data["energy_per_launch_pj"], peak=2, accepted=True, clear=True)


def routed_tiles(sources, trials, demo):
    """Keep failed pulse, reset and carry checks outside every frontier."""
    folder = PHYSICAL / "surfing"
    routing = {}
    for key, case in trials.items():
        generated = key.startswith(("tile", "guide"))
        if not generated and not key.startswith(("split", "carry", "trim")) and key != "heavy":
            continue
        source = folder / ("compact_rc" if generated else "compact_wire") / "evidence" / f"{key}.json"
        run = sources.read(source)
        net = run["annotation"]
        route = layout_file(net["route"])
        layout = sources.read(route)
        require(run["corner"] == "tt" and net["coupled"] == generated
                and net["spef_sha256"] == layout["sha256"]["routed.spef"]
                and net["graph_sha256"] == layout["sha256"]["graph.json"]
                and run["quality"]["receiver_inputs"]["groups"] == 40,
                f"{key}: wrong route or missing receiver coverage")
        period = case["period_ps"]
        errors = case["errors"]
        fixed = run.get("fixed_capture")
        read = (fixed["center_ps"] if fixed else case.get("read_ps") or
                next(iter(case["guarded_read_ps"]), None))
        passed = case["verdict"] == "pass" and case.get("stress_passed") is not False
        if fixed:
            require(not passed or (fixed["inside"] and
                    [r["delay_ps"] for r in fixed["trials"]] == [read-20, read, read+20] and
                    not any(r["bad_bits"] for r in fixed["trials"])), "bad held-out read")
        elif read is not None:
            sample, = (trial for trial in run["read_trials"] if trial["delay_ps"] == read)
            require(read in run["guarded_read_ps"] and len(sample["reads"]) == case["launches"]
                    and not any(w["bad_bits"] for w in sample["reads"]), "bad routed Q read")
        detail = dict(source=relative(source), layout=relative(route), period=period, read=read,
                      input=run["data_offset_ps"], bits=40*case["launches"], route=net["route"],
                      nets=layout["routed_nets"], resistors=net["resistors"], caps=net["coupling_caps"],
                      sinks=layout["sink_pins"], taps=run["quality"]["taps"]["groups"],
                      timing=run["quality"]["timing"]["groups"], peak=run["quality"]["timing"]["min_peak"]["volts"],
                      reset=run["quality"]["gates"]["max_reset"], errors=errors, passed=passed)
        routing[key] = detail
        if generated:
            leads = [r["tx"]["lead_rx_ps"] for r in run["handoffs"]]
            require(len(leads) == case["launches"]-1, "missing receiver handoff")
            detail.update(lead=[min(leads), max(leads)])
            detail["products"] = min(r["products"]["before_first_rx"] for r in run["handoffs"])
        if fixed or key == "trimcarry700":
            detail["reference"] = fixed["reference"] if fixed else "trim700"
            continue
        if not passed and key not in DIRECTED:
            continue
        require(read and not errors and not run["launch"]["failures"], "unqualified routed tile")
        if key == "heavy":
            demo["wire_tt_960"]["route"] = key
            continue
        lo, hi = next((a,b) for a,b in case["common_q_bands_ps"] if a+20 <= read <= b-20)
        require(case["stored_bits"] == detail["bits"] and not case["errors"]
                and abs(case["deck_um2"]-layout["cell_area_um2"]) < .001,
                f"{key}: inconsistent area or output count")
        demo[key] = dict(period=period, latency=read, launches=case["launches"],
                         source=relative(source), route=key, routed=True,
                         kind="SPICE · coupled RC" if generated else "SPICE · routed RC",
                         group=net["route"] if generated else "cut2_strong",
                         area=case["prefill_um2"], core=case["core_um2"], pj=case["energy_per_launch_pj"],
                         peak=case["peak_inflight"], fast_peak=detail["peak"], corner="tt",
                         before=round(read-lo,3), after=round(hi-read,3), accepted=True, clear=True)
        if "probe_source" in case:
            probe = sources.read(WORK / case["probe_source"])
            require(probe["capture"]["center_ps"] == read and not probe["errors"] and
                    probe["worst_reset"] == case["probe_max_reset"], "changed retimed stress")
            demo[key]["probes"] = [dict(source=case["probe_source"], launches=case["probe_bits"]//40,
                                         reset=probe["worst_reset"], passed=True)]
        if key in ("tile650_coupled", "tile680_coupled", "guide640_coupled"):
            model = EDA / "surfing/transfer/routed" / (key.replace("_coupled", "_stream")+".json")
            forecast = sources.read(model)
            require(forecast["reference_sha256"] == run["samples_sha256"] and
                    forecast["launches"] == 10240 and forecast["read_ps"] == read,
                    "stream model differs from its SPICE reference")
            demo[key]["forecast"] = dict(source=relative(model), warnings=forecast["warnings"],
                                         passed=forecast["prediction"] == "pass")
            for kind in DIRECTED.get(key, ()):
                probe = directed_probe(sources, key, kind, run, read)
                if probe["passed"]:
                    demo[key].setdefault("probes", []).append(probe)
                else:
                    detail.update(passed=False, counterexample=probe)
                    demo[key].update(accepted=False, short_pass=True, rejected=probe["reset"]["pin"]+" reset", witness=probe["source"])
    for r in routing.values():
        ref = r.get("reference")
        if ref in demo:
            point = demo[ref]
            require(point["period"] == r["period"] and point["latency"] == r["read"],
                    "different launch or capture on the stress input")
            point.setdefault("controls", []).append(r["source"])
            if not r["passed"] and not point.get("rejected"):
                point.update(accepted=False, short_pass=True, rejected="failed stress")
    require(routing["tile640_coupled"]["reset"]["pin"] == "n574" and
            not demo["tile650_coupled"]["accepted"] and
            routing["carry700"]["reset"]["pin"] == "n1202" and
            not any(routing[k]["passed"] for k in ("tile640_coupled", "split700", "carry700")),
            "a routed reset control entered the frontier")
    routed_corners(sources, demo, routing)
    return routing


def surfing(sources, cases, report):
    """Replay the connected TT traces and compare with two matched routed controls."""
    from reports.surfing.check.verify import physical_case
    sys.path.insert(0, str(HERE.parent/"surfing"))
    from reports.surfing.tile_metrics import launch_clearance, trial_name

    guards = sources.read(PHYSICAL/"surfing/optimized/rates/input_margins.json")
    read_controls(sources)
    demo = {}
    for name in ("pipe2d", "pipe6"):
        control = report["pipeline_controls"][name]
        p, = (q for q in cases["tt/0/100/sdf"]["points"] if q["design"] == name)
        require(p["period"] == control["period_ps"] and p["latency"] == control["capture_ps"]
                and p["area"] == control["prefill_um2"], f"{name}: different routed control")
        demo[name] = dict(period=p["period"], area=p["area"], latency=p["latency"], launches=p["words"],
                          source=f"wave-physical/pareto/route/{name}.json", kind="Routed · STA + VCS")
        precise, = (q for q in cases["tt/0/1/sdf"]["points"] if q["design"] == name)
        nominal, = (q for q in cases["tt/0/1/fixed"]["points"] if q["design"] == name)
        require(precise["period"] == nominal["period"] and precise["words"] == 10000,
                f"{name}: missing gate stream at fine-grid limit")
    for row in report["pulse_traces"]:
        if row["operation"] != "tile":
            continue
        rev, t = row.get("revision", row["kind"]), row["period_ps"]
        path = row["trace_path"]
        compact = "/compact/traces/" in path
        lean = "/lean/traces/" in path or "/lean_pvt/traces/" in path
        tag = row["corner"]
        if not (rev == "sync" or rev.startswith("fanout") and (tag != "tt" or t <= 520) or compact or lean):
            continue
        name = trial_name(row)
        checked = physical_case(str(Path(path).relative_to("wave-physical/surfing")))
        count = checked["launches"]
        read = checked.get("capture_cycles", 2)*t + checked.get("capture_shift_ps", 0)
        summary = report["transistor_tiles"][name]
        digest = report["sha256"][path]
        if name == "fanout_tt_480":
            early, = (r for r in checked["read_trials"] if (r["cycles"], r["shift_ps"]) == (3, 0))
            require((early["wrong_bits"], early["unsettled_bits"], read) == (4, 85, 1560),
                    "different early read on TX4")
        area = summary["prefill_um2"]
        require(checked["trace_sha256"] == row["trace_sha256"] == digest
                and checked["width"] == 40 and count*40 == summary["stored_bits"]
                and checked["period_ps"] == t == summary["period_ps"] and read == summary["read_ps"]
                and abs(1e9/t/area - summary["billion_tiles_s_mm2"]) < .001,
                f"{name}: trace, schedule and area disagree")
        sources.hashes[path] = checked["trace_sha256"]
        group = summary.get("area_key") or ("fanout" if rev.startswith("fanout") else rev)
        if rev=="primary":
            group = "pruned_primary"
        metric = dict(period=t, area=area, latency=read, launches=count, source=path, group=group,
                      kind="SPICE · flops" if rev == "sync" else "SPICE · latches",
                      accepted=checked.get("accepted"), corner=tag, peak=checked.get("peak_inflight"))
        if lean:
            metric["kind"] = "SPICE · drawn cells" if rev.endswith("_gds") else "SPICE · schematic"
        if rev == "sync":
            metric.update(slack=summary["slack_ps"], max_q=summary["max_q_latency_ps"])
        else:
            metric.update(before=summary["min_before_ps"], after=summary["min_after_ps"])
            raw = json.loads((WORK/path).read_bytes())
            if rev == "fanout":
                guard, = (g for g in guards if g["samples_sha256"] == raw["samples_sha256"])
                expected = launch_clearance(raw, guard)
            else:
                expected = checked["guards"]
            for suffix in ("10", "50"):
                key = "tx_"+suffix+"pct_ps"
                require(abs(expected[key]-summary[key]) < .001, f"{rev}: changed TX timing")
                metric["fall"+suffix] = summary[key]
            metric["clear"] = metric["fall10"] > 0
            if rev.startswith("fanout"):
                replay = report["fast_replays"].get(f"{tag}{t}"+rev.removeprefix("fanout"))
                if replay:
                    metric["recovery"] = round(replay["margins_ps"]["recovery"], 3)
                    metric["flags"] = replay.get("recovery_flags", 0)
            metric["drive"] = raw.get("data_offset_ps") if raw.get("data_offset_ps") is not None else -(t//5)
            if lean:
                metric["fast_peak"] = min(r["min_fast_peak_v"] for r in raw["levels"])
            require(metric["clear"] == summary["launch_guard_passed"]
                    and metric["drive"] == summary["data_center_ps"], f"{rev}: different input schedule")
        metric["pj"] = summary["pj_per_launch"]
        demo[name] = metric
    require("pruned_psbuf_tt_480" in demo, "missing static relay circuit")
    require("fanout_tt_480" in demo, "missing delayed-read TX4 evidence")
    from reports.surfing.audit import compact_counterexample, compact_reset, cut2_window, directed_tx4
    fail = compact_counterexample(sources.hashes)
    bundle = cut2_window(sources.hashes)
    stress = directed_tx4(sources.hashes)
    require(fail == report["compact_counterexample"] and bundle == report["cut2_window"]
            and stress == report["directed_tx4"], "different directed measurements")
    point = demo["inset_gds_w095_tt_440"]
    require(point["accepted"] and fail["period_ps"] == point["period"], "different 440 ps setting")
    point.update(accepted=False, short_pass=True, rejected="Q18 · launch 2",
                 witness="wave-eda/surfing/inset/tail440_witness.json", pulse_peak=fail["pulse_peak_v"])
    reset = compact_reset(sources.hashes)
    point = demo["inset_gds_w095_tt_460"]
    require(reset == report["compact_reset"] and point["accepted"] and reset["period_ps"] == point["period"],
            "different 460 ps reset test")
    point.update(accepted=False, short_pass=True, rejected="incomplete reset", missed=reset["missed_reset"]["sbuf"],
                 witness="wave-eda/surfing/inset/tail460_witness.json")
    demo["fanout_d70_tt_400"]["stress"] = (
        "wave-physical/surfing/optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70_stress.json")
    extra, wires = connected_tiles(sources, report)
    demo.update(extra)
    return demo, routed_tiles(sources, wires, demo)


def energy(sources, inputs, probes):
    """Tie equal-rate activity estimates to the same netlist, SDF and accepted gate edge."""
    folder = PHYSICAL/"power/pareto/results"
    rows = []
    for root in (folder/"grid", folder):
        result = sources.read(root/"summary.json")
        wave, pipe = result["wave"], result["registered"]
        for family in ("wave", "registered"):
            p = result[family]
            record = sources.read(root/family/"point.json")
            design, k, t = p["design"], p["k"], p["period_ps"]
            require(record["design"] == design and record["period_ps"] == t == wave["period_ps"]
                    and record["latency"] == k and p["latency_ps"] == k*t
                    and probes[(design, "tt", k)][t]["passed"] and min(p["slack_fs"].values()) >= 0
                    and all(record["sha256"][key] == inputs[design]["sha256"][key]
                            for key in ("routed.v", "tt.sdf", "routed.spef"))
                    and abs(p["pJ"]-record["total_w"]*t) < .0001,
                    f"{design}: inconsistent energy comparison")
        saving = 100*(1-wave["pJ"]/pipe["pJ"])
        require(abs(saving+result["energy_change_pct"]) < 1e-6, "changed power ratio")
        rows.append(dict(period=wave["period_ps"], wave=wave["design"], pipe=pipe["design"],
                         wave_pj=wave["pJ"], pipe_pj=pipe["pJ"], saving=saving,
                         source=relative(root/"summary.json")))
    return rows


def components(sources, inputs, demo):
    """Group cell footprints, attaching timing only to a matched transistor trace."""
    folder = PHYSICAL/"surfing/area"
    rows = {}
    for kind in ("compact", "dense"):
        file = folder/(kind+".json")
        report = sources.read(file)
        if kind == "dense":
            require(report["compact_sha256"] == sources.hashes[relative(folder/"compact.json")],
                    "dense and compact footprint references differ")
        for name, ref in report["controls"].items():
            require(ref["routed_v_sha256"] == inputs[name]["sha256"]["routed.v"]
                    and ref["prefill_um2"] == demo[name]["area"]
                    and ref["period_ps"] == demo[name]["period"], "area comparison uses different controls")
        for name, plan in report["designs"].items():
            a = plan["area_um2"]
            cells = [a["arithmetic"], a["relays"], a["timing"],
                     round(a["interface"]+a["flops"]+a["clock"], 6), a["pads"]]
            total = plan["prefill_um2"]
            require(name not in rows and min(cells) >= 0 and abs(total-sum(cells)) < 1e-5,
                    f"{name}: inconsistent footprint components")
            match = [d for d in demo.values() if d.get("group") == name and d["corner"] == "tt"]
            require(all(abs(d["area"]-total) < .001 for d in match),
                    f"{name}: transistor trial and footprints disagree")
            observed = [d["period"] for d in match if d["accepted"] is not False]
            rows[name] = dict(parts=cells, total=total, source=relative(file),
                              guard_miss=any(d["accepted"] is False for d in match),
                              tested=min(observed, default=None))
    loaded = demo["loaded_tt_480"]
    cells = rows["tail3_inset"]["parts"].copy()
    area = sources.read(WORK/loaded["source"])["area"]
    require(abs(loaded["area"]-area["deck_um2"]-sum(area["added_um2"].values())
                -area["distribution_reserve_um2"]) < .001, "inconsistent loaded clock budget")
    cells[3] = round(cells[3] + loaded["area"] - rows["tail3_inset"]["total"], 6)
    rows["loaded"] = dict(parts=cells, total=loaded["area"], source=loaded["source"],
                          tested=loaded["period"], guard_miss=False)
    file = folder/"powered.json"
    cost = sources.read(file)
    require(cost["registered_status"] == "routed", "unrouted registered area comparison")
    actual = cost["designs"]["registered"]
    a = actual["by_group_um2"]
    boundary = sum(a[k] for k in ("interface", "storage", "clock", "input_drivers"))
    parts = [a["arithmetic"], a["relays"], a["timing"], round(boundary, 4), a["pads"]]
    require(abs(sum(parts)-actual["occupied_um2"]) < .001, "wrong powered tile area")
    circuits = [d for d in demo.values() if d.get("group") == "tile_reg"]
    require(all(d["area"] == actual["occupied_um2"] for d in circuits),
            "registered layout area mismatch")
    rows["tile_reg"] = dict(parts=parts, total=actual["occupied_um2"], source=relative(file),
                            tested=min((d["period"] for d in circuits if d["accepted"]), default=None),
                            guard_miss=any(not d["accepted"] for d in circuits))
    loaded = demo["loaded_pvt_tt"]
    extra = sources.read(WORK / loaded["source"])["footprint"]["spare_area_um2"]
    charged = parts.copy()
    charged[3] = round(boundary + extra, 4)
    require(all(abs(sum(charged)-d["area"]) < .001 for d in demo.values()
                if d.get("group") == "loaded_pvt"), "unpriced clock loads")
    rows["loaded_pvt"] = dict(parts=charged, total=loaded["area"], source=loaded["source"],
                              tested=None, guard_miss=True)
    weak = demo["weak_rc_tt"]
    changes = sources.read(WORK / weak["source"])["annotation"]["transfer"]
    cells = sources.read(PHYSICAL / "surfing/boost_power/weak.json")["cells"]
    amounts = {key: n*cells[key]["area_um2"] for key, n in changes["masters"].items()}
    relay = amounts.pop("sbuf")
    updated = [round(sum(amounts.values()),4), round(relay,4), *parts[2:]]
    require(abs(sum(updated)-weak["area"]) < .001, "different replacement footprint")
    rows["weak_rc"] = dict(parts=updated, total=weak["area"], source=weak["source"],
                           tested=weak["period"] if weak["accepted"] else None, guard_miss=not weak["accepted"])
    generated = {d["group"] for d in demo.values() if d.get("routed") and d["group"] not in rows}
    for key in sorted(generated):
        path = layout_file(key)
        layout = sources.read(path)
        match = [d for d in demo.values() if d.get("group") == key]
        area, counts, widths = (layout[k] for k in ("occupied_um2", "counts", "widths"))
        site = layout["cell_area_um2"] / sum(n*widths[name] for name, n in counts.items())
        relays = site*counts["sbuf"]*widths["sbuf"]
        total = match[0]["area"]
        allowance = total - layout["cell_area_um2"]
        cells = [round(a, 4) for a in (area["logic"]-relays, relays, area["timing"],
                                       area["io"]+allowance, area["pad"])]
        require(all(d["area"] == total for d in match) and min(cells) > 0 and
                abs(sum(cells)-total) < .001, "inconsistent generated tile footprint")
        rows[key] = dict(parts=cells, total=total, source=relative(path), guard_miss=any(not d["accepted"] for d in match),
                         tested=min((d["period"] for d in match if d["accepted"] and d["corner"] == "tt"), default=None))
        require(total == cost["designs"]["common"]["occupied_um2"]
                and layout["cell_area_um2"] == cost["designs"]["held"]["occupied_um2"],
                "wrong routed tile boundary convention")
    for d in demo.values():
        require(d.get("group", "sync") == "sync" or d["group"] in rows,
                "no matched area on a measured transistor case")
    return rows


def relaxation(sources, routes):
    """Keep optimistic continuous delay values apart from the routed schedules."""
    models = sources.read(EDA/"balance/pareto/floors.json")
    out = {}
    for name, model in models.items():
        route = routes[name]
        require(model["stage"] == "continuous TT relaxation"
                and model["seed_sha256"] == route["trial_sha256"], f"{name}: different timing seed")
        floor = route["corners"]["tt"]["pulse_floor_ps"]
        out[name] = {}
        for k, row in enumerate(model["rows"], start=2):
            value = row["including_seed_clock_ps"]
            require(k == row["cycles"] and value == max(floor, ceil(row["model_ps"])),
                    f"{name}: inconsistent continuous estimate")
            out[name][str(k)] = value
    return out


def archived_probes(sources, layouts, routes, inputs):
    """Match a nominal SDF run to a routed hash and its checked launch index."""
    evidence = {}
    folders = [CAL / n for n in layouts] + [CAL / "robust/validation/tile_r3"]
    for folder in folders:
        if folder.name not in layouts:
            continue
        for file in (folder/"fixed.json", folder/"measured.json", folder/"ocv/measured.json"):
            if not file.is_file():
                continue
            d = sources.read(file)
            route = d["inputs"] if file.name == "fixed.json" else d["manifest"]["source_sha256"]
            name = folder.name
            require(route["routed.v"] == layouts[name]["netlist_sha256"], f"{file}: different netlist")
            for tag, case in d["cases"].items():
                corner = tag[:2]
                t = int(tag[3:]) if "_" in tag else case["calibration"]["period_ps"]
                pins = list(case["pins"].values())
                count = case["words"]
                require(case["passed"] and case["first_bad_launch"] is None and count >= 10000
                        and case["annotation"]["sdf_sha256"] == inputs[name]["sha256"][corner+".sdf"]
                        and len(pins) == 40 and {p["bit"] for p in pins} == set(range(40))
                        and all(p["captures"] == count and
                                p["last_capture_fs"] - p["first_capture_fs"] == 1000*t*(count-1)
                                for p in pins), f"{file}: incomplete gate evidence")
                key = name, corner, case["expected_latency"]
                evidence.setdefault(key, {})[t] = dict(passed=True, words=count, source=relative(file))
    folder = PHYSICAL/"pareto/gate"
    sys.path.insert(0, str(folder))
    from archive import verify
    from variation.pareto.hybrid import evaluate

    observed = []
    mixed = []
    hybrids = sources.read(EDA/"variation/pareto/hybrid.json")
    for file in sorted((folder/"results").glob("*.json")):
        data = sources.read(file)
        verify(data)
        name = data["trial"]
        if name in hybrids:
            measured = hybrids[name]
            require(data["route_sha256"]["routed.v"] == measured["sha256"]["routed.v"]
                    and data["area_um2"] == measured["area_um2"], f"{name}: mixed-age layout changed")
            for point in measured["corners"].values():
                require(evaluate(point) == point["results"], f"{name}: mixed-age timing changed")
            for case in data["cases"].values():
                point = measured["corners"][case["tag"]]["results"]["0"]
                mixed.append(dict(name=name, corner=case["tag"], source=relative(file),
                                  area=data["area_um2"], period=case["period_ps"],
                                  span=point["common_ps"], matched=case["matched_words"]))
            continue
        route = routes[name]
        require(data["trial_sha256"] == route["trial_sha256"]
                and data["route_sha256"]["routed.v"] == layouts[name]["netlist_sha256"]
                and data["stage_widths"] == route["widths"],
                f"{file}: simulation and static timing use different tiles")
        for case in data["cases"].values():
            key = name, case["tag"], case["expected_latency"]
            t = case["period_ps"]
            drive = data.get("drive", "capture0")
            if data["phase_ps"]:
                require(data["base_sdf_sha256"][key[1]] == inputs[name]["sha256"][key[1]+".sdf"],
                        f"{file}: mismatched synthetic source")
            observed.append(dict(design=name, corner=key[1], k=key[2], period=t,
                                 phase=data["phase_ps"], drive=drive, source=relative(file),
                                 high=data.get("high_ps"), directed=data.get("directed"),
                                 sdf=case["annotation"]["sdf_sha256"],
                                 failure=case.get("failure_details"),
                                 passed=case["passed"], matched=case["matched_words"]))
            if data["phase_ps"] != 0 or drive != layouts[name]["drive"] or "high_ps" in data:
                continue
            require(case["annotation"]["sdf_sha256"] == inputs[name]["sha256"][case["tag"]+".sdf"],
                    f"{file}: mismatched SDF annotation")
            item = dict(passed=case["passed"], words=case["matched_words"], source=relative(file))
            if not item["passed"]:
                item.update(failed=case["first_bad_launch"]["index"], pin=case["failure_details"]["pin"])
            if "pulse" in case:
                item["pulse"] = case["pulse"]
            probes = evidence.setdefault(key, {})
            require(t not in probes or probes[t]["passed"] == item["passed"],
                    f"{file}: conflicting simulations for the same clock")
            probes[t] = item
    return evidence, observed, mixed


def replays(sources, layouts, inputs, observed):
    """Expose matching replay archives without counting them as VCS evidence."""
    out = {}
    for file in sorted((EDA/"replay/pareto/results").glob("tile_*.json")):
        record = sources.read(file)
        name, corner = record.get("trial"), record.get("corner")
        if name not in layouts or corner not in CORNERS:
            continue
        key = corner+".sdf"
        hashes = {r["sdf"] for r in observed if r["design"] == name and r["corner"] == corner}
        hashes.add(inputs[name]["sha256"][key])
        if record.get("route_sha256", {}).get(key) in hashes:
            out.setdefault(f"{name}/{corner}", []).append(relative(file))
    return out


def dot_cohort(model, period, count, rows):
    """Compare only complete bursts at one launch period and with one wire model."""
    points = []
    for name, gates, row in rows:
        area, power = row["placed_core_area_um2"], row["occupied_mw"]
        require(period > 0 and row["period_ps"] == period and row["launches"] == count
                and area > 0 and power > 0 and len(row["read_margin_ps"]) == 2
                and min(row["read_margin_ps"]) >= 20 and row["burst_pj_per_result"] > 0
                and isclose(power, row["occupied_pj"] * 1000 / period, abs_tol=1e-6)
                and 0 < row["cell_area_um2"] <= area and 0 <= row["occupied_start"] < count
                and isclose(row["gresults_s_mm2_placed"], 1e9 / (period * area), abs_tol=1e-6),
                f"{name}/{model}: inconsistent dot measurement")
        points.append(dict(id=name, period=period, area=area, power=power,
                           cell_area=row["cell_area_um2"], density=row["gresults_s_mm2_placed"],
                           occupied_pj=row["occupied_pj"], energy=row["burst_pj_per_result"], read=row["read_ps"],
                           margin=row["read_margin_ps"], gates=gates, intervals=count-row["occupied_start"]))
    # At a fixed period, smaller placed area means higher result density.
    return dict(points=points, fronts={metric: frontier(points, "area", metric)
                                       for metric in ("power", "energy")}, launches=count)


def routed_dots(report):
    """Keep failed calibrations and replays visible without assigning them a rate."""
    require(report and report.keys() <= {"weak", "repaired"}, "unexpected routed dot variants")
    cohorts = {}
    for period in sorted({c["period_ps"] for c in report.values()}):
        rows, failures = [], []
        for name, circuit in report.items():
            if circuit["period_ps"] != period:
                continue
            train = circuit["training"]
            require(train["launches"] == 8, f"{name}: different training burst")
            role = "fresh" if train["verdict"] == "pass" else "training"
            result = circuit[role]
            require(result["verdict"] == circuit["verdict"], f"{name}: inconsistent routed verdict")
            if result["verdict"] == "fail":
                failures.append(dict(id=name, role=role, launches=result["launches"]))
                continue
            require(role == "fresh" and result["verdict"] == "pass"
                    and not train["errors"] and not result["errors"]
                    and train["read_ps"] == result["read_ps"]
                    and all(circuit[key] == result[key] for key in ("cell_area_um2", "placed_core_area_um2")),
                    f"{name}: unverified routed dot")
            rows.append((name, circuit["gates"], result))
        cohort = dot_cohort("routed", period, 12, rows)
        cohorts[f"routed_{period}"] = dict(cohort, period=period, failures=failures)
    return cohorts


def single_rail_tile(sources, path, group):
    """Use the shared route's 40-bit read and measured cell area for one tile."""
    from surfing.single_rail import tile_evidence

    circuit = sources.read(path)
    tile_evidence.validate(circuit)
    require(circuit["name"] == (tile_evidence.NAME if path == LEAN_TILE else tile_evidence.SPLIT_NAME),
            f"{path.name}: wrong shared tile")
    sources.track(path.with_name(circuit["archive"]))
    route, fresh = circuit["route"], circuit["fresh"]
    bursts = [circuit[key] for key in ("training", "fresh", "challenge", "holdout")]
    before, after = map(min, zip(*(b["margin_ps"] for b in bursts)))
    tile = dict(group=group, design=circuit["name"], corner="tt", accepted=True,
                routed=True, kind="TT ngspice · coupled RC", source=relative(path),
                period=fresh["period_ps"], latency=circuit["read_ps"], area=route["cell_area_um2"],
                core=route["core_area_um2"], core_density=circuit["gtiles_s_mm2"],
                cells=route["cells"], launches=fresh["launches"], checks=[b["launches"] for b in bursts],
                intervals=fresh["occupied_periods"],
                before=before, after=after, d_margin=circuit["min_d_margin_ps"],
                guard=circuit["schedule"]["guard_ps"], power=fresh["occupied_mw"], occupied_pj=fresh["occupied_pj"],
                pj=fresh["energy_fj_per_word"]/1000, static=circuit["static"]["min_period_ps"])
    parts = circuit["parts"]
    area = [parts[k]["area_um2"] for k in ("logic", "pulse", "clock")]
    # The measured tile has external drive and readout, so it has no boundary cells.
    footprint = dict(parts=[*area, 0, parts["padding"]["area_um2"]], total=tile["area"],
                     source=tile["source"], tested=tile["period"], guard_miss=False)
    return tile, footprint


def leaf_measurements(name, circuit):
    """Check the narrow evaluation pulses at the receiver pins in each burst."""
    schedule = circuit["schedule"]
    measurements = circuit.get("leaf_measurements")
    if measurements is None and schedule.get("eval_width_ps", 180) >= 180:
        return None
    roles = {"training", "fresh", "challenge", "holdout"}
    require(measurements and measurements.keys() == roles, f"{name}: missing pulse measurements")
    stages = schedule["stages"]
    require(len(stages) == len(circuit["banks"])
            and all(len(rows) == len(stages) and
                    all(m["min_e_leaf_ps"] >= s["min_eval_ps"] and m["min_e_peak_v"] >= .9*1.8
                        and min(m["min_fast_lead_ps"], m["min_fast_trail_ps"]) >= 20
                        for m, s in zip(rows, stages))
                    for rows in measurements.values()), f"{name}: invalid leaf pulses")
    return {key: min(m[key] for rows in measurements.values() for m in rows)
            for key in ("min_e_leaf_ps", "min_e_peak_v", "min_fast_lead_ps", "min_fast_trail_ps")}


def burst_status(burst):
    """Keep output agreement separate from the relay and read checks."""
    matched = sum(a == b for a, b in zip(burst["observed_words"], burst["expected_words"]))
    return dict(launches=burst["launches"], matched=matched, read=burst["read_ps"], seed=burst.get("seed"),
                errors=burst["errors"], first=next(iter(burst["diagnostics"]), None),
                d_failures=burst.get("d_failures", ())[:2])


def near_ns_dots(sources, dot, optimized):
    """Admit complete TT trials and report independent stress bursts separately."""
    trials = {}
    for path in sorted(NEAR_NS.glob("*.json")):
        from surfing.single_rail import qualification

        circuit = sources.read(path)
        qualification.validate(circuit, path.parent)
        require(circuit["name"] == path.stem, f"{path}: trial name differs from report")
        sources.track((path.parent / circuit["archive"]).resolve())
        name = "Single rail · Balanced " + circuit["name"]
        require(name not in optimized, f"{name}: duplicate trial")
        period = circuit["schedule"]["period_ps"]
        if circuit["verdict"] != "pass":
            roles = [key for key in qualification.ROLES if key in circuit]
            role = roles[-1]
            status = burst_status(circuit[role])
            # Qualification stops at the first failed burst. All earlier sums matched.
            previous = sum(circuit[key]["launches"] for key in roles[:-1])
            status["launches"] += previous
            status["matched"] += previous
            dot.setdefault("incomplete_trials", []).append(dict(
                id=circuit["name"], period=period, source=relative(path), role=role,
                verdict=circuit["verdict"], **status))
            continue
        require("holdout" in circuit, f"{name}: missing independent holdout")
        marker = circuit["marker"]
        require(marker not in trials, f"P{marker}: duplicate chart marker")
        circuit.update(source=relative(path), stress_source=relative(path))
        trials[marker] = (name, circuit)
    if 24 in trials:
        _, circuit = trials.pop(24)
        name = "Single rail · Balanced split carry"
        reference = optimized[name]
        require(all(circuit[k] == reference[k] for k in ("route", "banks", "schedule"))
                and all(circuit[role][key] == reference[role][key] for role in qualification.ROLES
                        for key in ("expected_words", "read_ps", "samples_sha256", "occupied_pj", "energy_fj_per_word")),
                "P24 stress used a different nominal trial")
        reference.update(marker=24, stress=circuit["stress"], stress_source=circuit["stress_source"])
    if trials:
        require(sorted(trials) == list(range(25, 25 + len(trials))), "missing single-rail marker")
        optimized.update(trials[marker] for marker in sorted(trials))


def single_rail_dots(dot, report, optimized=None):
    """Compare externally phased pulse or latch banks on matching routed holdouts."""
    optimized = optimized or {}
    require(not report.keys() & optimized.keys(), "duplicate single-rail design")
    # A new run can join an earlier period. Keep the marker order independent of its cohort.
    dot["optimized_order"] = list(optimized)
    groups, estimates, data_margins = {}, {}, {}
    for name, circuit in (report | optimized).items():
        route, train = circuit["route"], circuit["training"]
        schedule = circuit.get("schedule", {})
        estimate = (schedule.get("calibration") or {}).get("sta_min_period_ps")
        if estimate is not None:
            require(estimate > 0, f"{name}: invalid static period estimate")
            estimates[name] = estimate
        period = train["period_ps"]
        require(route["routed"] and not route["drc"] and not route["antennas"]
                and route["coupling_ff"] > 0 and period > 0, f"{name}: unverified single-rail route")
        parts = []
        cells = circuit["parts"]
        require(("pulse" in cells) != ("latches" in cells), f"{name}: expected pulse relays or latches")
        bank = "pulse" if "pulse" in cells else "latches"
        labels = {"logic": "Logic", "pulse": "FAST relays", "latches": "Latch banks",
                  "padding": "Path padding", "clock": "Clock distribution"}
        for key, label in labels.items():
            if key not in cells:
                continue
            group = cells[key]
            if group["cells"]:
                parts.append(dict(label=label, cells=group["cells"], area=group["area_um2"]))
        require(sum(p["cells"] for p in parts) == route["cells"]
                and isclose(sum(p["area"] for p in parts), route["cell_area_um2"], abs_tol=1e-5),
                f"{name}: inconsistent single-rail inventory")
        role = "fresh" if train["verdict"] == "pass" else "training"
        run = circuit[role]
        if name in optimized:
            challenge = circuit["challenge"]
            bursts = [train, run, challenge]
            if "repair_from" in circuit or "holdout" in circuit:
                extra = circuit.get("holdout")
                require(extra and extra["fixed_read"] and extra["launches"] == 6
                        and extra["read_ps"] == train["read_ps"], f"{name}: missing independent holdout")
                bursts.append(extra)
            guard = schedule["guard_ps"]
            require(bank == "pulse" and circuit["verdict"] == "pass" and schedule["period_ps"] == period
                    and guard >= 30 and circuit["banks"]
                    and sum(b["relays"] for b in circuit["banks"]) == cells["pulse"]["cells"]
                    and circuit["banks"][-1]["relays"] == 10
                    and train["launches"] == 8 and run["launches"] == 12 and challenge["launches"] == 6
                    and all(burst["verdict"] == "pass" and not burst["errors"]
                            and burst["corner"] == "tt" and burst["period_ps"] == period
                            and burst["supply_v"] == 1.8 and 0 < burst["step_ps"] <= 5
                            and burst["guard_ps"] == guard and burst["read_guard_ps"] >= 20
                            and burst["interconnect"]["coupling_caps"] > 0
                            and isclose(burst["interconnect"]["coupling_ff"], route["coupling_ff"], abs_tol=1e-5)
                            and burst["area_um2"] == route["cell_area_um2"]
                            and len(burst["stages"]) == len(circuit["banks"])
                            and all(s["pulses"] == bank_row["relays"] and
                                    s["min_d_margin_ps"] is not None and s["min_d_margin_ps"] >= guard
                                    for s, bank_row in zip(burst["stages"], circuit["banks"]))
                            and len(burst["margin_ps"]) == 2 and min(burst["margin_ps"]) >= 20
                            and burst["observed_words"] == burst["expected_words"]
                            and len(burst["expected_words"]) == burst["launches"]
                            for burst in bursts)
                    and challenge["fixed_read"] and challenge["read_ps"] == train["read_ps"],
                    f"{name}: unverified balanced dot")
            data_margins[name] = min(s["min_d_margin_ps"] for b in bursts for s in b["stages"])
        count = run["launches"] if role == "fresh" else None
        rows, failures = groups.setdefault((bank, period, count), ([], []))
        if run["verdict"] == "fail":
            failures.append(dict(id=name, role=role, launches=run["launches"]))
            continue
        require(role == "fresh" and run["verdict"] == "pass" and not train["errors"] and not run["errors"]
                and run["fixed_read"] and train["read_ps"] == run["read_ps"]
                and not train["fixed_read"] and min(train["margin_ps"]) >= 20,
                f"{name}: unverified single-rail read")
        area = route["core_area_um2"]
        if name in optimized:
            require(isclose(circuit["gdots_s"], 1000/period)
                    and isclose(circuit["gdots_s_mm2"], 1e9/(period*area))
                    and isclose(run["energy_fj_per_word"], 1000*run["energy_pj"]/run["launches"], abs_tol=1e-6),
                    f"{name}: inconsistent balanced dot measurements")
        row = dict(run, cell_area_um2=route["cell_area_um2"], placed_core_area_um2=area,
                   gresults_s_mm2_placed=1e9/(period*area), read_margin_ps=run["margin_ps"],
                   burst_pj_per_result=run["energy_fj_per_word"]/1000)
        rows.append((name, route["cells"], row))
        dot["parts"][name] = parts
    for (bank, period, count), (rows, failures) in groups.items():
        key = f"sr_{bank}_{period}_{count or 'training'}"
        cohort = dot_cohort("single rail", period, count, rows)
        for point in cohort["points"] + failures:
            if point["id"] in estimates:
                point["sta_min_period_ps"] = estimates[point["id"]]
            if point["id"] in optimized:
                circuit = optimized[point["id"]]
                point["source"] = circuit.get("source", relative(OPTIMIZED_DOTS))
                if "marker" in circuit:
                    point["marker"] = circuit["marker"]
                    point["stress_source"] = circuit["stress_source"]
                    calibration = (circuit["schedule"].get("calibration") or {}).get("traces", {})
                    point["stress"] = [dict(label=label, verdict=burst["verdict"], calibration=label in calibration,
                                            **burst_status(burst))
                                       for label, burst in circuit["stress"].items()]
                point["d_margin_ps"] = data_margins[point["id"]]
                point["d_guard_ps"] = optimized[point["id"]]["schedule"]["guard_ps"]
                point["has_holdout"] = "holdout" in optimized[point["id"]]
                pulses = leaf_measurements(point["id"], optimized[point["id"]])
                if pulses:
                    point["leaf_measurements"] = pulses
                    schedule = optimized[point["id"]]["schedule"]
                    point["eval_width_ps"] = schedule["eval_width_ps"]
                    reference = (schedule.get("calibration") or {}).get("sta_reference_180_ps")
                    if reference is not None:
                        require(reference > 0 and point["eval_width_ps"] < 180,
                                f"{point['id']}: invalid 180 ps static reference")
                        point["sta_reference_180_ps"] = reference
                if "repair_from" in optimized[point["id"]]:
                    point["repair_from"] = optimized[point["id"]]["repair_from"]
        eligible = [p for p in cohort["points"] if all(
            s["verdict"] == "pass" for s in p.get("stress", ()))]
        if len(eligible) != len(cohort["points"]):
            cohort["fronts"] = {metric: frontier(eligible, "area", metric) for metric in ("power", "energy")}
        dot["cohorts"][key] = dict(cohort, period=period, failures=failures, bank=bank)


def dot_frontiers(report, routed=None):
    cohorts = {}
    for model, burst, count, names in (
            ("placement", "fresh", 12, ("weak", "repaired")),
            ("default", "holdout", 6, ("folded", "weak", "select", "compact"))):
        rows = [(name, report[name]["gates"], report[name][model][burst]) for name in names]
        cohorts[model] = dot_cohort(model, 720, count, rows)
    if routed is not None:
        cohorts.update(routed_dots(routed))
    failure = report["compact"]["placement"]["rejected"]
    require(failure["verdict"] == "fail" and failure["errors"]["receiver"], "missing compact failure")
    return dict(cohorts=cohorts, rejected=dict(launches=failure["launches"],
                                                 pin=failure["first"]["driver"]["pin"]),
                restored=report["repaired"]["restored_gates"])


def lean_comparison(sources, optimized, routed):
    """Compare matched inputs at each measured period, outside the fixed-period frontiers."""
    from surfing.compile_dot.fast_dot import FRESH
    from reports.surfing.check.decode import result

    base = "Single rail · Balanced lean 2-bank"
    if not routed or base not in optimized:
        return None
    raw = sources.track(FRESH)
    rows = [tuple(int(value, 16) for value in line.split()) for line in raw.splitlines()]
    words, sums = zip(*rows)
    weak = routed["weak"]["fresh"]
    require(len(words) == 12 and list(words) == weak["source"]["words"]
            and tuple(result("dot4", word) for word in words) == sums,
            "different 12-word comparison inputs")
    # P16 is the original five-bank control. P17 onward are the new P15 trials.
    variants = [base, *list(optimized)[7:]]
    trials = []
    for name in variants:
        circuit = optimized[name]
        fresh, route = circuit["fresh"], circuit["route"]
        require(tuple(fresh["expected_words"]) == sums and "holdout" in circuit,
                f"{name}: missing matched comparison or holdout")
        period = fresh["period_ps"]
        row = dict(id=name, period=period, gap=period-weak["period_ps"],
                   occupied_pj=fresh["occupied_pj"], burst_pj=fresh["energy_fj_per_word"]/1000,
                   core_density=1e9/(period*route["core_area_um2"]),
                   cell_density=1e9/(period*route["cell_area_um2"]))
        if trials:
            baseline = trials[0]
            row["energy_ok"] = row["occupied_pj"] <= baseline["occupied_pj"]
            row["density_ok"] = (row["core_density"] >= baseline["core_density"]
                                 and row["cell_density"] >= baseline["cell_density"])
        if circuit.get("stress"):
            row["stress_ok"] = all(burst["verdict"] == "pass" for burst in circuit["stress"].values())
        trials.append(row)
    return dict(weak_ps=weak["period_ps"], inputs=relative(FRESH), trials=trials)


def dot_breakdown(sources, report):
    """Rebuild master counts from the compiler and check drawn footprints against the benchmark."""
    from surfing.compile import area, fast
    from surfing.compile_dot import fast_dot

    root = PHYSICAL / "surfing"
    sources.read(fast_dot.GRAPH)
    plan = DOT.with_name("plan.json")
    sources.read(plan)
    libraries = {name: sources.read(root/path)["cells"] for name, path in (
        ("folded", "cell_shrink/folded.json"), ("weak", "boost_power/weak.json"),
        ("static", "fast_cells/static.json"), ("narrow", "autocell/narrow.json"))}
    inventories = {name: area.inventory(graph, **options)
                   for name, graph, options, _ in fast_dot.circuits()}
    compact = fast_dot.compact(fast_dot.read(fast_dot.GRAPH))[0]
    inventories["repaired"] = area.inventory(compact, selection=fast.load(plan, compact))
    parts = {}
    for name, inv in inventories.items():
        require(all(inv[k] == report[name][k] for k in ("gates", "instances", "area_um2")),
                f"{name}: changed dot inventory")
        cells = {**libraries["narrow"], **libraries["static"],
                 **libraries["folded" if name == "folded" else "weak"]}
        groups = {"Static AND": ("sand_static",), "Timed AND": ("sand",),
                  "Static relays": ("sbuf_static",), "Timed relays": ("sbuf",),
                  "XOR and majority": ("sxor", "sxor3", "smaj"),
                  "Transmitters and receivers": ("surf_tx2", "surf_rx"),
                  "Timing distribution": tuple(k for k in inv["counts"] if k.startswith(("inv_", "surf_tap_")))}
        parts[name] = []
        for label, masters in groups.items():
            count = sum(inv["counts"][k] for k in masters)
            if count:
                footprint = sum(inv["counts"][k] * cells[k]["area_um2"] for k in masters)
                parts[name].append(dict(label=label, cells=count, area=round(footprint, 4)))
        require(sum(p["cells"] for p in parts[name]) == inv["instances"]
                and isclose(sum(p["area"] for p in parts[name]), inv["cell_area_um2"]),
                f"{name}: inconsistent dot footprint")
    return parts


def folded_reference(sources, gates):
    """Join the spread extraction to its six-word replay and supply integration."""
    run = sources.read(FOLDED_DOT)
    route = sources.read(PHYSICAL / "surfing/compile_route/evidence/routes/dot4_tx2_spread.json")
    energy = sources.read(FOLDED_DOT.with_name("intervals.json"))["test"]
    q = run["q"]
    require(run["verdict"] == "pass" and not run["errors"] and run["corner"] == "tt"
            and run["profile"] == route["profile"] == "folded" and route["routed"]
            and not route["router_violations"] and run["cells"] == route["counts"]
            and run["annotation"]["spef_sha256"] == route["annotation"]["spef_sha256"]
            and energy["samples_sha256"] == run["samples_sha256"]
            and q["fixed"] and len(q["samples"]) == 6 and not any(s["bad_bits"] for s in q["samples"]),
            "different routed Folded holdout")
    area, period = route["placed_core_area_um2"], run["source"]["period_ps"]
    row = dict(launches=len(run["expected"]), period_ps=period, read_ps=run["read_ps"],
               read_margin_ps=q["margin_ps"], cell_area_um2=route["cell_area_um2"],
               placed_core_area_um2=area, gresults_s_mm2_placed=1e9/(period*area),
               occupied_mw=1000*energy["occupied_pj"]/period,
               burst_pj_per_result=run["energy_pj"]/len(run["expected"]), **energy)
    return dot_cohort("routed_folded", 720, 6, [("folded", gates, row)])["points"][0]


def collect(surfing_report=None):
    from variation.pareto import sweep

    sources = Sources()
    data = sweep.check()
    inputs = sources.read(EDA/"variation/pareto/inputs.json")
    sources.read(EDA/"variation/pareto/results.json")
    layouts = {k: v for k, v in data["layouts"].items() if v["top"].startswith("tiledcompact_")}
    records = [r for r in data["rows"] if r["design"] in layouts]
    routes = paths(sources, layouts)
    probes, observed, mixed = archived_probes(sources, layouts, routes, inputs)
    replay = replays(sources, layouts, inputs, observed)
    models = relaxation(sources, routes)
    limits = {}
    for name in layouts:
        for corner, point in inputs[name]["corners"].items():
            for g in GUARDS:
                limits[f"{name}/{corner}/{g}"] = sweep.floors(point, g)
            if name in routes and "directional" in point["rows"]:
                c = routes[name]["corners"][corner]
                c["directional_fs"] = sweep.requirements(point, 0)["directional"]
    alternate = sorted(n for n, v in layouts.items() if v["drive"] == "launch0")
    cases = scenarios([r for r in records if layouts[r["design"]]["drive"] == "capture0"], layouts, probes)
    combined = scenarios(records, layouts, probes) if alternate else {}
    unavailable = {f"{n}/{c}": row["reason"] for n, layout in layouts.items()
                   for c, row in layout.get("unavailable", {}).items()}
    for n, c, _ in probes:
        require(f"{n}/{c}" not in unavailable, f"{n}/{c}: gate evidence on unsupported SDF")
    leaves = {n: layout["leaf_offsets_fs"] for n, layout in layouts.items()}
    for name, offsets in leaves.items():
        for corner in CORNERS:
            v = offsets[corner]
            require(v["min"] <= v["capture0"]-v["launch0"] <= v["max"],
                    f"{name}/{corner}: clock offsets do not enclose bit zero")
    require(set(cases) == {f"{c}/{g}/{q}/{m}" for c in CORNERS for g in GUARDS for q in GRIDS
                           for m in MODES}, "missing comparison scenario")
    if surfing_report is None:
        surfing_report = json.loads(SURFING.read_bytes())
    demo, routing = surfing(sources, cases, surfing_report)
    experiments = stream_evidence(sources, surfing_report, demo)
    areas = components(sources, inputs, demo)
    for path, group in SHARED_TILES.items():
        if path.is_file():
            tile, footprint = single_rail_tile(sources, path, group)
            demo[f"{group}_tt"] = tile
            areas[group] = footprint
    measurements = energy(sources, inputs, probes)
    routed = sources.read(ROUTED_DOT) if ROUTED_DOT.is_file() else None
    report = sources.read(DOT)
    dot = dot_frontiers(report, routed)
    dot["parts"] = dot_breakdown(sources, report)
    if SINGLE_RAIL.is_file():
        optimized = sources.read(OPTIMIZED_DOTS) if OPTIMIZED_DOTS.is_file() else {}
        near_ns_dots(sources, dot, optimized)
        single_rail_dots(dot, sources.read(SINGLE_RAIL), optimized)
        dot["lean_comparison"] = lean_comparison(sources, optimized, routed)
        if REJECTED_DOTS.is_file():
            failures = sources.read(REJECTED_DOTS)
            dot["rejected_periods"] = []
            for name, trial in failures.items():
                burst = trial[trial["failed_burst"]]
                period = trial["schedule"]["period_ps"]
                require(burst["verdict"] == "fail" and burst["errors"] and burst["period_ps"] == period,
                        f"{name}: missing rejection evidence")
                errors = Counter()
                for role in ("training", "fresh", "challenge", "holdout"):
                    if role in trial:
                        require(trial[role]["period_ps"] == period, f"{name}: inconsistent period")
                        errors.update(trial[role]["errors"])
                dot["rejected_periods"].append(dict(
                    id=name, role=trial["failed_burst"], period=period, banks=len(burst["stages"]),
                    cell_area=burst["area_um2"], errors=dict(errors),
                    sums_match=burst["observed_words"] == burst["expected_words"]
                    and len(burst["observed_words"]) == burst["launches"],
                    source=relative(REJECTED_DOTS)))
            for name, circuit in optimized.items():
                if "repair_from" in circuit:
                    rejected = failures[circuit["repair_from"]]
                    require(rejected["spef_sha256"] == circuit["route"]["sha256"]["design.spef"]
                            and rejected["mapped_sha256"] == circuit["route"]["sha256"]["mapped.v"],
                            f"{name}: timing repair changed the route")
    dot["folded_reference"] = folded_reference(sources, dot["cohorts"]["default"]["points"][0]["gates"])
    return dict(cases=cases, areas=areas, energy=measurements, mixed=mixed, combined=combined, dot=dot,
                splits=row_splits(sources), routing=routing, experiments=experiments,
                alternate=alternate, observed=observed,
                replay=replay, routes=routes, limits=limits, demo=demo, models=models,
                unavailable=unavailable, leaves=leaves, sources=sources.hashes,
                gates={"/".join(map(str, k)): v for k, v in probes.items()})


def settings(cases):
    out = {}
    for key, case in cases.items():
        feasible = [p for p in case["points"] if p["period"]]
        members = set(case["fronts"]["joint"])
        out[key] = dict(feasible=len(feasible), tested=len(case["points"]), fronts=case["fronts"],
                        settings={p["id"]: [p["area"], p["period"], p["latency"]]
                                  for p in feasible if p["id"] in members})
    return out


def snapshot(data):
    """Store exact integer periods and capture times. Rates follow from 10¹² / T."""
    dot_projections(data["dot"])
    mixed = {}
    for tag in CORNERS:
        pts = [p for p in data["cases"][f"{tag}/0/1/fixed"]["points"] if p["kind"] != "wave" and p["period"]
               and (tag, p["design"], p["period"]) != ("tt", "pipe6", 1379)]
        pts.extend(dict(id=name, **point) for name, point in data["demo"].items()
                   if point.get("corner") == tag and point.get("clear", True) and point["accepted"] is not False)
        density = [dict(p, period=p["period"] * p["area"]) for p in pts]
        mixed[tag] = dict(area=frontier(pts, "area"), latency=frontier(pts, "latency"),
                          joint=frontier(pts, "area", "latency"), efficiency=frontier(density, "latency"))
    return dict(sources=data["sources"], dot=data["dot"], mixed_default=mixed, cases=settings(data["cases"]),
                surfing=data["demo"], routing=data["routing"], splits=data["splits"], experiments=data["experiments"],
                areas=data["areas"], energy=data["energy"],
                models=data["models"], mixed=data["mixed"], alternate=data["alternate"],
                combined=settings(data["combined"]))


def dot_projections(dot):
    """Project independent copies onto tile axes without entering the tile frontier."""
    names = dict(folded="Folded", weak="Weak", select="Per-gate FAST",
                 compact="Compact FAST", repaired="Repaired FAST")
    result = []
    for model, cohort in dot["cohorts"].items():
        wire = {"default": "Lumped loads", "placement": "Placement RC"}.get(model, "Routed RC")
        for p in cohort["points"]:
            source = ROUTED_DOT if model.startswith("routed_") else DOT
            design = f"{names.get(p['id'], p['id'])} · {wire}"
            if model.startswith("sr_"):
                source = WORK / p["source"] if "source" in p else SINGLE_RAIL
                wire = ("Coupled SPEF · external FAST and evaluation roots" if cohort["bank"] == "pulse"
                        else "Coupled SPEF · external latch phases")
                suffix = f" · {p['period']} ps"
                design = p["id"] if p["id"].endswith(suffix) else p["id"] + suffix
            elif model.startswith("routed_"):
                design += f" · {p['period']} ps"
            result.append(dict(id=f"dot_{model}_{p['id']}", kind="projection", model=model,
                               design=design, evidence=wire, source=relative(source),
                               period=p["period"], latency=p["read"], area=4*p["cell_area"],
                               words=cohort["launches"], dot=p))
    folded = dot["folded_reference"]
    result.append(dict(id="dot_routed_folded", kind="projection", model="routed_folded",
                       design="Folded · Routed RC", evidence="Routed RC", source=relative(FOLDED_DOT),
                       period=folded["period"], latency=folded["read"], area=4*folded["cell_area"],
                       words=6, dot=folded))
    order = {name: i for i, name in enumerate(dot.get("optimized_order", ()))}
    result.sort(key=lambda p: order.get(p["dot"]["id"], -1))
    for i, point in enumerate(result, 1):
        require(point["dot"].get("marker", i) == i, f"wrong projection number for {point['design']}")
    return result


def document(data, output):
    """Store the second comparison as a small delta and link sibling evidence files."""
    delta = {key: dict(fronts=case["fronts"],
                       points=[p for p in case["points"] if p["design"] in data["alternate"]])
             for key, case in data["combined"].items()}
    paths = [*data["sources"], "wave-physical/surfing/lean_ocv/README.md",
             "wave-physical/surfing/routed_pvt/README.md", "wave-eda/surfing/transfer/routed/reset.svg",
             "wave-physical/surfing/compact_repairs/rails.svg", "wave-physical/surfing/assembly/tile.svg"]
    if data["dot"]:
        paths.append(relative(DOT.with_name("README.md")))
    if relative(SINGLE_RAIL) in data["sources"]:
        paths.append(relative(SINGLE_RAIL.parents[1] / "README.md"))
    if relative(OPTIMIZED_DOTS) in data["sources"]:
        paths.append(relative(OPTIMIZED_DOTS.parents[1] / "BALANCED.md"))
    if any(relative(path) in data["sources"] for path in SHARED_TILES):
        paths.append(relative(LEAN_TILE.parents[1] / "TILE.md"))
    links = {name: quote(os.path.relpath(WORK/name, output.parent)) for name in paths}
    payload = dict(data, combined=delta, links=links, projections=dot_projections(data["dot"]))
    blob = json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    return (HERE / "viewer.html").read_text().replace("/* DATA */", blob)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="compare with the archived frontier")
    action.add_argument("--record", action="store_true", help="refresh the frontier from checked sources")
    action.add_argument("--record-all", action="store_true", help="recompute both comparison archives")
    args = parser.parse_args()
    try:
        report = None
        if args.record_all:
            # The two physical checkouts load different modules named compare.
            audit = SURFING.with_name("audit.py")
            report = json.loads(subprocess.check_output([sys.executable, "-B", audit, "--json"]))
        data = collect(report)
        saved = snapshot(data)
        if args.record or args.record_all:
            # Compute and serialize both reports before replacing either checked file.
            from reports.local_page import replace
            text = json.dumps(saved, indent=2, sort_keys=True, allow_nan=False)+"\n"
            if args.record_all:
                replace(SURFING, json.dumps(report, indent=2, allow_nan=False)+"\n")
            replace(SAVED, text)
        if args.check:
            require(json.loads(SAVED.read_bytes()) == saved, "Pareto result differs from checked inputs")
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            from reports.local_page import publish
            publish(args.output, document(data, args.output))
            print(args.output)
        for g in GUARDS:
            case = saved["cases"][f"tt/{g}/100/fixed"]
            print(f"TT routed only · 100 ps grid · {g} ppm · area and rate frontier",
                  ", ".join(case["fronts"]["area"]))
        print("TT mixed · 1 ps routed grid · nominal · area and rate frontier",
              ", ".join(saved["mixed_default"]["tt"]["area"]))
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
