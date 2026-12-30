#!/usr/bin/env python3
"""Compare a two-stage pipeline and a two-cycle wave at one launch per period."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

LAB = Path(__file__).resolve().parents[1]
WORKSPACE = LAB.parent
BUILD = WORKSPACE / "wave-physical" / "build"
DESIGNS = {"dot4": "wave-array", "sll": "wave-rv32", "parity": "wave-array"}
DEPENDENCIES = {"tiled": ("dot4.sv", "dot4cut.sv"), "tiledcsa": ("dot4csa.sv",),
                "tiledcompact": ("dot4compact.sv",)}
BASELINES = {
    **{name: ("dot4", "dot4cut") for name in ("dot4", "dot4csa", "dot4compact")},
    **{name: ("tiled",) for name in ("tiled", "tiledcsa")},
    "tiledcompact": ("tiled", "tiledcompact"),
    **{name: (name,) for name in ("parity", "sll", "small_hd")},
}
CORNERS = {"tt_025C_1v80", "ff_n40C_1v95", "ss_n40C_1v40"}
sys.path.insert(0, str(WORKSPACE / "wave-eda"))
from timing.window import solve, validate, unique_keys


def read(path):
    return json.loads(path.read_text(), object_pairs_hook=unique_keys)


def verify_file(path, hashes):
    if sha256(path.read_bytes()).hexdigest() != hashes[path.name]:
        raise ValueError(f"{path} changed. Regenerate timing inputs.")


def load_top(name, variant, routed, build=BUILD):
    build = Path(build).resolve()
    top = name + "_" + variant
    mapped = build / top
    folder = build / "route" / top if routed else mapped
    data = read(folder / "timing.json")
    validate(data)
    metadata = read(folder / "summary.json")
    if metadata["top"] != top or metadata["routed"] != routed:
        raise ValueError(f"wrong top or stage in {folder}")
    mapped_hashes = read(mapped / "summary.json")["sha256"]
    rtl = WORKSPACE / DESIGNS.get(name, "wave-array") / "rtl"
    for filename in (name + ".sv", *DEPENDENCIES.get(name, ())):
        verify_file(rtl / filename, mapped_hashes)
    if mapped_hashes["mapped.v"] != metadata["sha256"]["mapped.v"]:
        raise ValueError(f"{top} uses a different mapping")
    verify_file(mapped / "mapped.v", metadata["sha256"])
    if "timing.json" in metadata["sha256"]:
        verify_file(folder / "timing.json", metadata["sha256"])
    elif build != BUILD:
        raise ValueError(f"{top} missing trial timing hash")
    if routed:
        for filename in ("routed.v", "routed.spef"):
            verify_file(folder / filename, metadata["sha256"])
        log = (folder / "openroad.log").read_text()
        if f"ROUTE top={top} routed=1 drc=0 antenna=0" not in log:
            raise ValueError(f"{top} has no clean router report")
        area = re.findall(r"^Design area ([0-9.]+) um\^2", log, re.MULTILINE)
        if not area:
            raise ValueError(f"{top} missing pre-filler design area")
        metadata["routed_area_um2"] = float(area[-1])
    if set(metadata["corners"]) != CORNERS or {c["name"] for c in data["corners"]} != CORNERS:
        raise ValueError(f"{top} missing corners")
    for corner in data["corners"]:
        checks = metadata["corners"][corner["name"]]
        if build != BUILD or "pulse" in checks:
            pulse = checks.get("pulse", {})
            period = pulse.get("min_period_ps")
            if (pulse.get("checks") != 2 * metadata["flops"] or
                    type(period) is not int or period <= 0):
                raise ValueError(f"{top} {corner['name']} incomplete pulse checks")
        if checks["slew_or_cap_violations"]:
            raise ValueError(f"{top} {corner['name']} has electrical violations")
        if len(corner["endpoints"]) != metadata["endpoint_rows"]:
            raise ValueError(f"{top} incomplete endpoint timing")
        if variant == "wave" and (not corner.get("internal") or
                len(corner["internal"]) != metadata["internal_pins"]):
            raise ValueError(f"{top} requires all internal outputs. Re-run with --guard-ps.")
    metadata["sha256"]["timing.json"] = sha256((folder / "timing.json").read_bytes()).hexdigest()
    return data, metadata


def compare(pipe, wave, scenario, pmeta=None, wmeta=None):
    def selected(data):
        return {**data, "corners": [c for c in data["corners"]
                                   if scenario == "all" or c["name"] == scenario]}

    baseline = solve(selected(pipe), 1)
    if not baseline["window_feasible"]:
        raise ValueError(f"{scenario}: registered baseline fails hold")
    t = baseline["min_period_ps"]
    result = solve(selected(wave), 2, period_ps=t)
    low, high = result["min_period_ps"], result["max_period_ps"]
    # Choose the central integer period, without claiming optimal slack.
    middle = solve(selected(wave), 2, period_ps=(low + high) // 2) if low <= high else None
    row = dict(corner=scenario, baseline=baseline, wave_at_baseline=result, wave_midpoint=middle)
    if pmeta is not None and wmeta is not None:
        corners = [c["name"] for c in selected(pipe)["corners"]]
        have_pulse = ["pulse" in m["corners"][c] for m in (pmeta, wmeta) for c in corners]
        if any(have_pulse) and not all(have_pulse):
            raise ValueError(f"{scenario}: incomplete pulse coverage")
        if all(have_pulse):
            # Keep data-only bounds available for comparison with the frozen controls.
            p, w = (max(m["corners"][c]["pulse"]["min_period_ps"] for c in corners)
                    for m in (pmeta, wmeta))
            base, lower = max(t, p), max(low, w)
            pulse = dict(pipe_min_ps=p, wave_min_ps=w, baseline_ps=base,
                         lower_ps=lower, upper_ps=high, feasible=lower <= high)
            if base != t:
                pulse["wave_at_baseline"] = solve(selected(wave), 2, period_ps=base)
            row["pulse"] = pulse
    return row


def report(design, routed, build=BUILD, baseline_design=None, baseline_build=None):
    allowed = BASELINES[design]
    base = baseline_design or allowed[0]
    if base not in allowed:
        raise ValueError(f"{base} and {design} do not compute the same function")
    pipe, pmeta = load_top(base, "pipe", routed, baseline_build or build)
    wave, wmeta = load_top(design, "wave", routed, build)
    if pipe["uncertainty_ps"] != wave["uncertainty_ps"] or pmeta["corners"].keys() != wmeta["corners"].keys():
        raise ValueError(f"{design}: mismatched corners or uncertainty")
    for corner in pmeta["corners"]:
        key = "sky130_fd_sc_hd__" + corner + ".lib"
        if pmeta["sha256"][key] != wmeta["sha256"][key]:
            raise ValueError(f"{design}: library mismatch for {corner}")
    guards = sorted({row["guard_ps"] for c in wave["corners"] for row in c["internal"]})
    rows = [compare(pipe, wave, c, pmeta, wmeta) for c in [*pmeta["corners"], "all"]]
    return dict(design=design, pipe=pmeta, wave=wmeta, guard_ps=guards, scenarios=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design", choices=sorted(BASELINES))
    parser.add_argument("--build", type=Path, default=BUILD)
    registered = {name for group in BASELINES.values() for name in group}
    parser.add_argument("--baseline-design", choices=sorted(registered))
    parser.add_argument("--baseline-build", type=Path)
    parser.add_argument("--routed", action="store_true")
    parser.add_argument("--output", type=Path, help="save full JSON including limiting pins")
    args = parser.parse_args()
    if args.baseline_design and not args.design:
        parser.error("--baseline-design requires --design")
    designs = [args.design] if args.design else DESIGNS
    try:
        reports = [report(d, args.routed, args.build, args.baseline_design, args.baseline_build)
                   for d in designs]
        if args.output:
            args.output.parent.mkdir(exist_ok=True, parents=True)
            args.output.write_text(json.dumps(reports, indent=2, allow_nan=False) + "\n")
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print("All times in ps. Fixed phase 0, k=2, one launch every clock.")
    print("Block      Corner          Pipe min   Wave min   Wave max   Any-phase floor   Window  Pulse")
    for block in reports:
        for row in block["scenarios"]:
            r = row["wave_at_baseline"]
            pulse = row.get("pulse", {})
            base = pulse.get("baseline_ps", r["evaluated_period_ps"])
            low = pulse.get("lower_ps", r["min_period_ps"])
            high = r["max_period_ps"]
            floor = max(r["min_period_any_phase_ps"], pulse.get("wave_min_ps", 0))
            status = "open" if low <= high else "empty"
            print(f"{block['design']:<10} {row['corner']:<14} {base:>9} "
                  f"{low:>10} {high:>10} {floor:>17}   {status:<7} "
                  f"{'included' if pulse else 'unavailable'}")


if __name__ == "__main__":
    main()
