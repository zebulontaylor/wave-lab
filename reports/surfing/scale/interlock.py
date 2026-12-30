#!/usr/bin/env python3
"""Route the interlock shortlist, train and challenge one winner in a fresh directory."""

import argparse
import os
from pathlib import Path
import sys

if __package__:
    from .assess import COMMITMENT, MODES, materialize, rtl_cases, verify
    from .run import digest, load, measure, write
else:
    from assess import COMMITMENT, MODES, materialize, rtl_cases, verify
    from run import digest, load, measure, write


def fixture():
    return next(case for case in rtl_cases.regions() if case.name == "interlock")


def prepare(compiler, placed, out):
    """Bind the snapshot, inputs and promoted graph identities before opening any physical job."""
    case = fixture()
    reference = load(placed / "lock.json")
    key = reference["snapshot_sha256"]
    verify(compiler, key)
    if digest(COMMITMENT) != reference["inputs_sha256"] or rtl_cases.hashes() != load(COMMITMENT):
        raise ValueError("input commitment changed")
    trial = load(placed / case.name / "explore/run.json")
    if (trial["status"] != "pass" or trial["completed"] != "place"
            or trial["policy_sha256"] != reference["policy_sha256"]["explore"]
            or trial["stages"]["policy"]["snapshot_sha256"] != key):
        raise ValueError("a successful placement on the original compiler is required")
    out.mkdir(parents=True)
    source = out / "source"
    materialize(case, source, held=True)
    for name in ("region.sv", "train.hex"):
        if digest(source / name) != digest(placed / case.name / name):
            raise ValueError(f"different {name} from placement")
    candidates = {item["label"]: item["graph_sha256"]
                  for item in trial["stages"]["place"]["candidates"]}
    return dict(snapshot_sha256=key, inputs_sha256=reference["inputs_sha256"], candidates=candidates)


def launch(compiler, placed, out):
    lock = prepare(compiler, placed, out)
    lab = compiler / "wave-lab"
    source = out / "source"
    command = ["scripts/surf_block.py", *MODES["explore"], "--routed", "--train", source / "train.hex"]
    policy = out / "policy"
    result = measure(out / "policy.log", lab, [*command, "--stop-after", "policy", "--out", policy])
    if result["exit"]:
        raise RuntimeError(f"failed to freeze the routed policy, see {out}/policy.log")
    declaration = load(policy / "policy.json")
    if declaration["snapshot_sha256"] != lock["snapshot_sha256"]:
        raise ValueError("routed policy uses another snapshot")
    lock.update(policy_sha256=digest(policy / "policy.json"), versions=declaration["versions"])
    write(out / "lock.json", lock)
    print(f"Routed policy {lock['policy_sha256']}, see {out}/trial", flush=True)
    process = measure(out / "trial.log", lab,
                      [*command, "--rtl", source / "region.sv", "--holdout", source / "holdout.hex",
                       "--expect-policy", lock["policy_sha256"], "--out", out / "trial"])
    write(out / "process.json", process)
    verify(compiler, lock["snapshot_sha256"])
    print(f"Exit {process['exit']}, see {out}/trial/run.json")
    return process["exit"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="same snapshot used by assess.py")
    parser.add_argument("placed", type=Path, help="assess.py results")
    parser.add_argument("out", type=Path, help="fresh directory for physical runs")
    args = parser.parse_args()
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[name] = "1"
    return launch(args.compiler.resolve(), args.placed.resolve(), args.out.resolve())


if __name__ == "__main__":
    sys.exit(main())
