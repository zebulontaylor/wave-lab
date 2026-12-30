#!/usr/bin/env python3
"""Simulate the two-bit adder in ngspice and replay a 2×2 tile with measured TT pulses."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

LAB = Path(__file__).resolve().parents[1]
ARRAY = LAB.parent / "wave-array"
PHYSICAL = LAB.parent / "wave-physical"
EDA = LAB.parent / "wave-eda"
PYTHON = (sys.executable, "-B")
LAUNCHES = 10240
ARCHIVE = EDA / "surfing/native/results"
TABLES = {"cells": "Isolated cells", "fitted": "Connected-cell fit"}

sys.path[:0] = [str(LAB), str(ARRAY), str(PHYSICAL), str(EDA)]
from surfing.compare import compare_paths
from surfing.graph import build
from reports.surfing.check.decode import require
from reports.surfing.check.verify import verify_native, verify_spice


def read(path):
    return json.loads(path.read_text())


def confirm(result, decoded, launches):
    # The long CPU run emits a separate 16-word burst with all pulse edges.
    require(result["passed"] is True and result["corner"] == decoded["corner"] == "tt"
            and result["launches"] == launches and decoded["launches"] == 16
            and result["period_ps"] == decoded["period_ps"],
            f"{decoded['operation']}: run and independent pulse decode disagree")
    return decoded


def adder(out):
    lock = PHYSICAL / "build/surfing/spice.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["flock", lock, *PYTHON, "surfing/arithmetic/add2.py", "--quick", "--out", out],
                   cwd=PHYSICAL, stdout=subprocess.DEVNULL, check=True)
    trace = out / "traces/tt_add2.json"
    decoded = verify_spice(read(trace), "add2", "tt")
    summary = confirm(read(out / "quick.json"), decoded, 16)
    comparison, = compare_paths([trace], TABLES)
    for key, label in TABLES.items():
        model = comparison["models"][key]
        require(model["passed"] and comparison["bit_checks"] == 48, f"{label} adder model failed")
        print(f"{label} vs ngspice adder, largest signed errors in ps: "
              f"rise {model['rise']['worst_signed_ps']:+.2f}, width {model['width']['worst_signed_ps']:+.2f}",
              flush=True)
    summary["cell_model"] = comparison["models"]["cells"]
    summary["fitted_model"] = comparison["models"]["fitted"]
    subprocess.run([*PYTHON, LAB / "traceview/surfing/render.py", trace,
                    "-o", out.parent / "adder.html"], check=True)
    return summary


def compare_run(actual, saved, passed):
    """Compare all solver fields except durations and separately reconstructed local pulses."""
    require(actual["passed"] is passed, "Unexpected pulse replay verdict")
    measured = {k: v for k, v in actual.items() if k not in ("pack_ms", "solve_ms")}
    expected = {k: v for k, v in saved.items() if k != "witnesses"}
    for key in measured.keys() | expected.keys():
        require(key in measured and key in expected and measured[key] == expected[key],
                f"Pulse replay differs from the archived run at {key}")


def replay_tile(out, variant):
    isolated = variant == "cells"
    tables = "cells" if isolated else "fitted"
    passed = variant != "fitted"
    result = out / ("replay.json" if isolated else f"{variant}.json")
    archive = ARCHIVE / ("bursts.json" if isolated else f"{variant}.json")
    saved, = (s for s in read(archive)["cases"]
              if s["name"] == "tile" and s["corner"] == "tt" and s["assist"])
    command = [*PYTHON, "-m", "surfing.native", "--graph", out / "tile.json",
               "--cells", PHYSICAL / "surfing" / tables / "tt.json",
               "--output", result, "--count", str(LAUNCHES)]
    if isolated:
        command.extend(["--trace", out / "trace.json"])
    if variant == "tapered":
        command.extend(["--profile", "tapered", "--timing", PHYSICAL / "surfing/pulses/sizing.json"])
    chain = "tapered" if variant == "tapered" else "original"
    print(f"{TABLES[tables]} with the {chain} timing chain, "
          f"expecting {'a pass' if passed else 'an overlap failure'}", flush=True)
    run = subprocess.run(command, cwd=EDA, env={**os.environ, "SURFING_NATIVE_DIR": str(out)})
    if run.returncode != (0 if passed else 1):
        run.check_returncode()
        raise ValueError("The fitted replay no longer reproduces the overlap failure")
    actual = read(result)
    compare_run(actual, saved, passed)
    return actual


def tile(out):
    graph = build("tile")
    (out / "tile.json").write_text(json.dumps(graph, separators=(",", ":")) + "\n")
    subprocess.run(["make", "-C", "surfing/native", f"OUT={out}"], cwd=EDA, check=True)
    replay = replay_tile(out, "cells")
    burst = read(out / "trace.json")
    decoded = verify_native(burst, "tile", "tt")
    for field in ("graph_sha256", "cells_sha256", "timing_file_sha256", "io_file_sha256",
                  "assist", "frozen", "seed", "capture_cycles", "receiver"):
        require(replay[field] == burst[field], f"Tile replay and trace use different {field}")
    require(not replay["frozen"] and replay["good"] == LAUNCHES and replay["bit_checks"] == 40 * LAUNCHES
            and replay["observed_sha256"] == replay["expected_sha256"], "Incomplete 2×2 replay")
    summary = confirm(replay, decoded, LAUNCHES)
    fitted = replay_tile(out, "fitted")
    first = fitted["first_error"]
    require(first["check"] == "overlap" and fitted["observed_sha256"] == fitted["expected_sha256"],
            "Expected an overlap violation with matching predicted output bits")
    worst = fitted["limiting"]["overlap"]
    gates = {node["id"]: node["op"] for node in graph["nodes"]}
    for label, fault, margin in (("First", first, first["margin_ps"]),
                                 ("Worst", worst, fitted["margins_ps"]["overlap"])):
        print(f"{label} overlap violation at launch {fault['launch']}, "
              f"{gates[fault['node']]} {fault['node']}, margin {margin:+.3f} ps")
    print(f"Reproduced {fitted['errors']['overlap']} modeled violations with matching output bits. "
          f"{fitted['outside_table']} events fell outside the measured phase range. See {out / 'fitted.json'}")
    tapered = replay_tile(out, "tapered")
    print(f"Tapered TT minimum overlap margin {tapered['margins_ps']['overlap']:+.3f} ps. "
          f"See {out / 'tapered.json'}")
    print("Tile checks use TT pulse models. Run make surfing-tile for a transistor simulation.")
    return summary


def main():
    try:
        for tool in ("ngspice", "flock", "make"):
            require(shutil.which(tool), f"Missing executable: {tool}")
        (LAB / "build").mkdir(exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="surfing_", dir=LAB / "build"))
        print(f"Saving TT runs in {out}", flush=True)
        results = {"add2": adder(out / "add2"), "tile": tile(out)}
        summary = out / "summary.json"
        summary.write_text(json.dumps(results, indent=2, allow_nan=False) + "\n")
        for label, row in zip(("ngspice adder", "Isolated-cell tile trace"), results.values()):
            print(f"{label}: independently decoded {row['launches']} launches × {row['width']} bits, "
                  f"{row['period_ps']} ps period, {row['peak_inflight']} peak in flight")
        print(f"Independent pulse checks in {summary}")
    except subprocess.CalledProcessError as error:
        print(error, file=sys.stderr)
        return error.returncode if error.returncode > 0 else 128 - error.returncode
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
