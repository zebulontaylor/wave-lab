"""Generate a CAE trial from one measured burst for each archived sensor request."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
TILE = HERE.parent / "tile_cm3100"
PHYSICAL = LAB.parent / "wave-physical"
CLOCK = PHYSICAL / "clock/oscillator"
BOUNDS = LAB.parent / "wave-eda/variation/results/tile_cm3100_bounds.json"
PROFILES = {"fixed": BOUNDS, "slew": HERE / "slew_bounds.json"}
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "arithmetic")]
import measured
from replay import check, digest, read
from variation import bounds

TAGS = measured.TAGS


def words(seed, pulses):
    """One zero prime, full-scale transitions and xorshift64 inputs, then three zero drains."""
    mask = 2**64 - 1
    stream = [0] + [mask, 0] * 4
    while len(stream) < pulses - 3:
        seed ^= (seed << 13) & mask
        seed ^= seed >> 7
        seed ^= (seed << 17) & mask
        stream.append(seed)
    return stream + [0] * 3


def edges(record, tag, request, case="nominal"):
    spec = record["spec"]
    supply, temp = {"tt": (1.8, 25), "ff": (1.95, -40), "ss": (1.4, -40)}[tag]
    check(spec["case"] == case and spec["shift_mv"] == 0
          and spec["corner"] == tag and spec["codes"] == [request]
          and spec["supply_v"] == supply and spec["temperature_c"] == temp,
          f"{tag}: expected the {case} source at the SDF corner")
    state = record["readback"]
    check(record["corner"] == tag and type(record["code"]) is int
          and state["q0"] + 2 * state["q1"] == record["code"] == request
          and [state[f"sel{i}"] for i in range(1, 4)] == [int(i == request) for i in range(1, 4)],
          f"{tag}: oscillator does not match the recorded request")
    pairs = record["gated_fs"]
    minimum = 3 if case in ("gds", "short") else 65
    check(isinstance(pairs, list) and len(pairs) >= minimum, f"{tag}: short burst")
    previous = 1
    for pair in pairs:
        check(isinstance(pair, list) and len(pair) == 2 and all(type(t) is int for t in pair)
              and previous < pair[0] < pair[1] < 2**63, f"{tag}: invalid clock edges")
        previous = pair[1]
    return pairs


def screen(pairs, rows, preset):
    """Apply the routed bounds to observed spacings, including startup and drain."""
    rise = [r for r, _ in pairs]
    periods = [b - a for a, b in zip(rise, rise[1:])]
    two = [b - a for a, b in zip(rise, rise[2:])]
    high = [f - r for r, f in pairs]
    low = [r - f for (_, f), r in zip(pairs, rise[1:])]
    lo, hi = (1000 * preset[k] for k in ("short_ps", "long_ps"))
    half = 1000 * preset["short_half_ps"]
    model = dict(period_range_fs=[lo, hi], min_half_fs=half,
                 periods_outside=sum(not lo <= p <= hi for p in periods),
                 short_highs=sum(h < half for h in high), short_lows=sum(l < half for l in low))
    # Half the routed 50% period floor covers either polarity, including duty distortion.
    floor = (max(-r["offset_fs"] for r in rows["pulse"]) + 1) // 2
    data = {kind: group for kind, group in rows.items() if kind != "pulse"}

    def checks(ppm, skew_fs):
        separation = min(periods) - skew_fs
        budget = dict(setup=min(two) - skew_fs, hold=-max(periods) - skew_fs,
                      internal=separation, directional=separation)
        return bounds.margins(data, budget, ppm, ppm)

    return dict(period_fs=[min(periods), max(periods)], two_period_fs=[min(two), max(two)],
                high_fs=[min(high), max(high)], low_fs=[min(low), max(low)],
                pulse_floor_fs=floor, high_slack_fs=min(high) - floor, low_slack_fs=min(low) - floor,
                preset_comparison=model, nominal=checks(0, 0),
                data_50000ppm_skew_20ps=checks(50000, 20000))


def expected(name, mode="fixed"):
    check(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", name), "expected a trial name")
    gate = read(TILE / "manifest.json")
    table = read(TILE / "ocv/table.json")
    run = read(TILE / "ocv/measured.json")
    measured.verify(run, TILE, read(TILE / "timing.json"), read(PHYSICAL / "sensor/results.json"),
                    table, TILE / "ocv")
    profile = PROFILES[mode]
    report = read(profile)
    if mode != "fixed":
        for tag, coverage in report["annotation"].items():
            original = gate["annotation"][tag]
            check({k: v for k, v in coverage.items() if not k.endswith("sha256")} ==
                  {k: v for k, v in original.items() if not k.endswith("sha256")},
                  f"{tag}: changed SDF arc coverage")
        gate["annotation"] = report["annotation"]
        gate["sha256"]["timing.json"] = report["sha256"]["timing.json"]
        gate["source_sha256"]["timing.json"] = gate["sha256"]["timing.json"]
    hashes = {file: gate["sha256"][file] for file in ("routed.v", "cells.v", "timing.json")}
    hashes.update({tag + ".sdf": gate["annotation"][tag]["sdf_sha256"] for tag in TAGS})
    check((mode != "fixed" or digest(BOUNDS) == table["sha256"]["bounds.json"]) and
          report["sha256"] == dict(gate["source_sha256"], **{t + ".sdf": hashes[t + ".sdf"] for t in TAGS}),
          "variation bounds do not match the archived export")
    lines, cases = [], {}
    for tag in TAGS:
        cal = run["cases"][tag]["calibration"]
        path = CLOCK / f"{tag}.json"
        record = read(path)
        pairs = edges(record, tag, cal["clk_code"])
        if mode != "fixed":
            corner = report["corners"][tag]
            check(corner["source_sha256"] == digest(path)
                  and corner["slew_fs"] == record["max_20_80_slew_fs"]["gated"],
                  f"{tag}: clock trace differs from slew export")
        stream = words(int(gate["seed"], 16), len(pairs))
        cases[tag] = dict(code=cal["clk_code"], ideal_period_ps=cal["period_ps"],
                          source_sha256=digest(path), launches=len(pairs) - 4,
                          max_gated_slew_20_80_fs=record["max_20_80_slew_fs"]["gated"],
                          first_launch_root_fs=pairs[1][0], last_capture_root_fs=pairs[-2][0],
                          screen=screen(pairs, report["corners"][tag]["rows"],
                                        table["scenarios"][tag]["point"]))
        lines.extend([f"`ifdef CORNER_{tag.upper()}",
                      f'        $sdf_annotate("../oscillator/{name}/{tag}.sdf", dut, , , "MAXIMUM");',
                      f'        fd = $fopen("{tag}_events.log", "w");',
                      '        if (!fd) $fatal(1, "Cannot open trace");', "        #1 data = 0;"])
        for (rise, fall), word in zip(pairs, stream[1:] + [0]):
            lines.append(f"        pulse(64'd{rise}, 64'd{fall}, 64'h{word:016x});")
        lines.append("`endif")
    source = (HERE / "oscillator_tb.sv.in").read_text().replace("@REPLAY@", "\n".join(lines))
    for pin in ("CLK", "D", "Q"):
        pins = [f"dut.{inst}.{pin}" for inst in gate["launches"] + gate["captures"]]
        source = source.replace("@" + pin + "@", "{" + ", ".join(reversed(pins)) + "}")
    hashes["oscillator_tb.sv"] = sha256(source.encode()).hexdigest()
    manifest = dict(trial=name, seed=gate["seed"], sha256=hashes, cases=cases,
                    bounds_sha256=digest(profile), sensor_run_sha256=digest(TILE / "ocv/measured.json"))
    if mode != "fixed":
        manifest["mode"] = mode
    return source, manifest


def stage(name, export, mode="fixed"):
    source, manifest = expected(name, mode)
    files = {file: export / file for file in manifest["sha256"] if file != "oscillator_tb.sv"}
    gate = read(PROFILES[mode] if mode != "fixed" else TILE / "manifest.json")
    if mode != "fixed":
        check(digest(export / "slew_bounds.json") == manifest["bounds_sha256"], "changed slew profile")
    for file, path in files.items():
        check(digest(path) == manifest["sha256"][file], f"changed gate export {path}")
    # Keep the original input-flop setup and hold checks local. VCS gets propagation only.
    for tag in TAGS:
        path = export / tag / "raw.sdf"
        check(digest(path) == gate["annotation"][tag]["raw_sdf_sha256"], f"changed raw SDF {path}")
        files[f"{tag}.raw.sdf"] = path
    dest = LAB / "build/oscillator" / name
    dest.mkdir(parents=True)
    for file, path in files.items():
        (dest / file).write_bytes(path.read_bytes())
    (dest / "oscillator_tb.sv").write_text(source)
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--gate", type=Path, default=PHYSICAL / "build/gate/tile_cm3100")
    parser.add_argument("--mode", choices=PROFILES, default="fixed")
    args = parser.parse_args()
    stage(args.name, args.gate, args.mode)
