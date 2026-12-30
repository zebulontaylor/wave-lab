"""Replay the compact tile's three-wave selection and measured handoff."""

import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from audit import SENSOR, autotune, check, digest, measured, read
from gate.check import stimulus
from variation.pareto import sweep


def reads(logs, tag, case, evidence):
    """Sample all 40 bits immediately before root n+4, including held tail words."""
    cal, period = case["calibration"], case["calibration"]["period_ps"] * 1000
    waves, clock, vectors = [logs / f"{tag}_{kind}.log" for kind in ("q", "calibration", "stimulus")]
    for path in (waves, clock, vectors):
        check(digest(path) == evidence[path.name], f"wrong {path.name}")
    _, answers = stimulus(vectors, case["top"], case["words"], period)
    edges = [int(line.split()[1]) for line in clock.read_text().splitlines()
             if line.startswith("CLK ") and line.split()[2] == "1"]
    stop = edges.index(cal["drained_fs"])
    check(edges[stop + 1] == cal["restart_fs"], "unexpected restart")
    launched = stop + 1 - 4
    samples = edges[4:stop+1] + edges[stop+5:stop+9]
    expected = answers + [answers[-1]] * (launched - len(answers)) + answers[:4]
    changes = [line.split() for line in waves.read_text().splitlines()]
    bus = known = j = 0
    reserve = period
    for edge, result in zip(samples, expected, strict=True):
        while j < len(changes) and int(changes[j][1]) < edge:
            kind, _, bit, value = changes[j]
            check(kind == "Q" and value in ("0", "1"), "unknown result")
            mask = 1 << int(bit)
            known |= mask
            bus = (bus & ~mask) | (int(value) * mask)
            j += 1
        check(known == (1 << 40) - 1 and bus == result, f"{tag}: wrong Q at {edge} fs")
        check(j == len(changes) or int(changes[j][1]) > edge, "Q changed on the read edge")
        reserve = min(reserve, edge - int(changes[j-1][1]))
    return dict(reads=len(samples), held=launched-len(answers), lead_fs=reserve)


def verify(logs=None):
    table = autotune.audit(HERE / "table.json", HERE / "timing.json", HERE / "summary.json",
                           HERE / "directional.json", SENSOR, HERE / "manifest.json",
                           launch_inputs=HERE / "launch_inputs.json", capture_cycles=3)
    check(table["feasible"], "missing three-wave settings")
    run = read(HERE / "measured.json")
    measured.verify(run, HERE, read(HERE / "timing.json"), read(SENSOR), table, latency=3)
    layout = read(sweep.HERE / "inputs.json")["tile_k4"]
    signatures = {**read(HERE / "summary.json")["sha256"], **table["sha256"]}
    check(layout["sha256"].items() <= signatures.items(), "variation inputs differ from gate trial")
    observations = {}
    for tag, case in run["cases"].items():
        point = layout["corners"][tag]
        nominal, _ = sweep.bands(sweep.requirements(point, 0), 3, False)
        stress, conflict = sweep.bands(sweep.requirements(point, sweep.STRESS), 3, False)
        grid = [p for lo, hi in sweep.grid(nominal, 100) for p in range(lo, hi + 1, 100)]
        cal = case["calibration"]
        row = table["scenarios"][tag]
        check(grid == row["periods_ps"] and grid[0] == cal["period_ps"] and not stress,
              f"{tag}: grid, measured selection or ±5% result changed")
        check(cal["restart_bits"] == 160 and case["other_epoch_mismatches"] == 9921,
              f"{tag}: unexpected restart or adjacent-word comparison count")
        if logs:
            observations[tag] = reads(logs, tag, case, run["evidence"])
        print(f"PASS {tag} {cal['samples'][0]['normalized']:02b} -> code {cal['clk_code']} "
              f"-> {grid[0]} ps, K=3, guarded {nominal}, ±5% {conflict[1]} > {conflict[2]}")
    return observations


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--logs", type=Path, help="also sample original CAE Q traces before each n+4 edge")
    observations = verify(parser.parse_args().logs)
    if observations:
        print(observations)
