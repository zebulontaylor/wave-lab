"""Compare per-level matched FAST placements on the reserved dot4 stream."""
import argparse
import json
from pathlib import Path
from random import Random
import tempfile

import numpy as np

import replay as r
import study

SEEDS = range(128)
WITNESS_SEEDS = (*range(8), 471)
ARITHMETIC = next(d for d in r.cases() if d.name == "arithmetic")
COUNTS = [len(ARITHMETIC.fast.intersection(ids)) for ids in r.LEVELS]
OPS = {g["id"]: g["op"] for g in r.NODES}
JOINS = [g for g in r.NODES if g["op"] == "sxor"]


def shuffled(seed):
    rng = Random(seed)
    selected = set()
    for ids, count in zip(r.LEVELS[1:], COUNTS[1:], strict=True):
        selected.update(rng.sample(ids, count))
    return r.Design(str(seed), frozenset(selected))


def placements():
    yield ARITHMETIC
    yield shuffled(471)
    yield r.Design("swap_464_466", ARITHMETIC.fast - {464} | {466})
    for seed in SEEDS:
        yield shuffled(seed)


def structure(mask):
    """Count grounded cells on the longest grounded path into each XOR input."""
    grounded = [0] * len(r.INPUTS)
    for gate in r.NODES:
        grounded.append(max(grounded[p] for p in gate["args"]) + int(gate["id"] not in mask))
    gaps = [abs(grounded[a]-grounded[b]) for a, b in (g["args"] for g in JOINS)]
    # A full adder's final XOR merges a partial sum with a forwarded operand.
    reversed_pairs = sum(OPS[a] == "sxor" and OPS[b] == "sbuf" and a not in mask and b in mask
                         for a, b in (g["args"] for g in JOINS))
    return dict(max_xor_gap=max(gaps), sum_xor_gap=sum(gaps),
                reversed_pairs=reversed_pairs, final_xor_gap=grounded[464]-grounded[466])


def evaluate(words, design):
    run = r.Replay(words, design, 0)
    failed = run.bad.any(axis=0)
    clean = ~(failed | run.clipped.any(axis=0) | run.outside.any(axis=0))
    times = run.rise[r.OUTPUTS]
    within = np.ptp(times, axis=0)
    margin = run.limits["overlap"]
    witness = run.witness(margin["node"], margin["launch"])
    if witness["op"] == "sbuf":
        raise ValueError("Expected a multi-input limiting gate")
    return dict(mask=design.name, active=len(design.fast), mask_sha256=r.digest(sorted(design.fast)),
                **structure(design.fast), words=len(words), invalid_words=int(failed.sum()),
                overlap_rejections=int(run.guard_words["overlap"].sum()),
                guard_events=sum(run.guard_counts.values()), clipped_events=int(run.clipped.sum()),
                outside_events=int(run.outside.sum()), clean_words=int(clean.sum()),
                output_span_ps=study.round_ps(np.ptp(times)),
                clean_span_ps=study.round_ps(np.ptp(times[:, clean])) if clean.any() else "",
                within_p95_ps=study.round_ps(np.percentile(within, 95)),
                within_max_ps=study.round_ps(within.max()),
                min_overlap_slack_ps=study.round_ps(margin["margin_ps"]),
                worst_join=margin["node"], worst_level=witness["level"], worst_launch=margin["launch"],
                worst_word=witness["word"], worst_pattern=witness["pattern"],
                worst_skew_ps=study.round_ps(witness["skew_ps"]),
                worst_overlap_ps=study.round_ps(witness["overlap_ps"]))


def generate():
    words = study.words(r.GRAPH, study.TRAIN+study.HOLDOUT, study.SEED)[study.TRAIN:]
    return [evaluate(words, design) for design in placements()]


class WitnessReplay(r.Replay):
    """Retain the check and node behind every failed guard on the short burst."""

    def __init__(self, words, design):
        self.failures = [[] for _ in words]
        super().__init__(words, design, 0)

    def mark(self, key, node, failed, start):
        super().mark(key, node, failed, start)
        for i in np.flatnonzero(failed):
            self.failures[i+start].append((node, key))


def witness_rows():
    words = json.loads(study.WITNESS.read_bytes())["source"]["words"]
    for seed in WITNESS_SEEDS:
        run = WitnessReplay(words, shuffled(seed))
        times = run.rise[r.OUTPUTS]
        for i, word in enumerate(words):
            failed = run.failures[i]
            first, check = failed[0] if failed else (None, "")
            node = int(np.nanargmin(run.margin[:, i]))
            join = run.witness(node, i)
            yield dict(mask=seed, launch=i, word=f"{word:08x}", invalid=int(bool(failed)),
                       first_level=r.NODES[first-len(r.INPUTS)]["level"] if failed else "",
                       first_node=first, first_check=check,
                       failed_checks=" ".join(sorted({key for _, key in failed})),
                       failed_nodes=" ".join(map(str, sorted({n for n, _ in failed}))),
                       clipped_events=int(run.clipped[:, i].sum()),
                       outside_events=int(run.outside[:, i].sum()),
                       within_span_ps=study.round_ps(np.ptp(times[:, i])),
                       attempted_span_ps=study.round_ps(np.ptp(times)), worst_join=node,
                       min_overlap_slack_ps=study.round_ps(join["margin_ps"]),
                       worst_overlap_ps=study.round_ps(join["overlap_ps"]),
                       burst_worst_join=run.limits["overlap"]["node"],
                       burst_min_overlap_slack_ps=study.round_ps(run.limits["overlap"]["margin_ps"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    build = r.HERE.parents[2] / "build"
    build.mkdir(exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="dispersion-tree-replay-permutations-", dir=build))
    print(dest, flush=True)
    for name, rows in (("permutations.witness.csv", witness_rows()), ("permutations.csv", generate())):
        out = dest / name
        study.write_csv(out, list(rows))
        if args.check and out.read_bytes() != (r.HERE / name).read_bytes():
            raise ValueError(f"Rebuilt {name} differs from the saved report")
    if args.check:
        print("PASS")


if __name__ == "__main__":
    main()
