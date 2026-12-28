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
sys.path.insert(0, str(WORKSPACE / "wave-eda"))
from timing.window import solve, validate, unique_keys


def read(path):
    return json.loads(path.read_text(), object_pairs_hook=unique_keys)


def verify_file(path, hashes):
    if sha256(path.read_bytes()).hexdigest() != hashes[path.name]:
        raise ValueError(f"{path} changed. Regenerate timing inputs.")


def load_top(name, variant, routed):
    top = name + "_" + variant
    mapped = BUILD / top
    folder = BUILD / "route" / top if routed else mapped
    data = read(folder / "timing.json")
    validate(data)
    metadata = read(folder / "summary.json")
    if metadata["top"] != top or metadata["routed"] != routed:
        raise ValueError(f"wrong top or stage in {folder}")
    source = WORKSPACE / DESIGNS[name] / "rtl" / (name + ".sv")
    verify_file(source, read(mapped / "summary.json")["sha256"])
    verify_file(mapped / "mapped.v", metadata["sha256"])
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
    if set(metadata["corners"]) != {c["name"] for c in data["corners"]}:
        raise ValueError(f"{top} missing corners")
    for corner in data["corners"]:
        if metadata["corners"][corner["name"]]["slew_or_cap_violations"]:
            raise ValueError(f"{top} {corner['name']} has electrical violations")
        if len(corner["endpoints"]) != metadata["endpoint_rows"]:
            raise ValueError(f"{top} incomplete endpoint timing")
        if variant == "wave" and (not corner.get("internal") or
                len(corner["internal"]) != metadata["internal_pins"]):
            raise ValueError(f"{top} requires all internal outputs. Re-run with --guard-ps.")
    metadata["sha256"]["timing.json"] = sha256((folder / "timing.json").read_bytes()).hexdigest()
    return data, metadata


def compare(pipe, wave, scenario):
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
    return dict(corner=scenario, baseline=baseline, wave_at_baseline=result, wave_midpoint=middle)


def report(design, routed):
    pipe, pmeta = load_top(design, "pipe", routed)
    wave, wmeta = load_top(design, "wave", routed)
    if pipe["uncertainty_ps"] != wave["uncertainty_ps"] or pmeta["corners"].keys() != wmeta["corners"].keys():
        raise ValueError(f"{design}: mismatched corners or uncertainty")
    for corner in pmeta["corners"]:
        key = "sky130_fd_sc_hd__" + corner + ".lib"
        if pmeta["sha256"][key] != wmeta["sha256"][key]:
            raise ValueError(f"{design}: library mismatch for {corner}")
    guards = sorted({row["guard_ps"] for c in wave["corners"] for row in c["internal"]})
    rows = [compare(pipe, wave, c) for c in [*pmeta["corners"], "all"]]
    return dict(design=design, pipe=pmeta, wave=wmeta, guard_ps=guards, scenarios=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design", choices=DESIGNS)
    parser.add_argument("--routed", action="store_true")
    parser.add_argument("--output", type=Path, help="save full JSON including limiting pins")
    args = parser.parse_args()
    designs = [args.design] if args.design else DESIGNS
    try:
        reports = [report(d, args.routed) for d in designs]
        if args.output:
            args.output.parent.mkdir(exist_ok=True, parents=True)
            args.output.write_text(json.dumps(reports, indent=2, allow_nan=False) + "\n")
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print("All times in ps. Fixed phase 0, k=2, one launch every clock.")
    print("Block    Corner          Pipe min   Wave min   Wave max   Any-phase floor   Window")
    for block in reports:
        for row in block["scenarios"]:
            r = row["wave_at_baseline"]
            status = "open" if r["window_feasible"] else "empty"
            print(f"{block['design']:<8} {row['corner']:<14} {r['evaluated_period_ps']:>9} "
                  f"{r['min_period_ps']:>10} {r['max_period_ps']:>10} "
                  f"{r['min_period_any_phase_ps']:>17}   {status}")


if __name__ == "__main__":
    main()
