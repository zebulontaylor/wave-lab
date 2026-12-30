"""Sweep every complete register boundary on the TT dot4 pulse graph."""
import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import tempfile

import numpy as np

import replay as r
import study

MASKS = ("full", "arithmetic", "grounded")
DEPTHS = range(1, r.GRAPH["depth"])
ANCHOR = 8
ALTERNATE = 10
RELAUNCH_PS = 170
# TT sync/check.py budgets for a 1 ns clock. Only the midpoint has a DFF.
SETUP_PS = 167
HOLD_PS = 26
TX_LIMIT = 32


class CutReplay(r.Replay):
    """Count failures on each side of the cut, including the two receivers."""

    def __init__(self, words, design, offset):
        self.events = Counter()
        super().__init__(words, design, offset)

    def mark(self, key, node, failed, start):
        super().mark(key, node, failed, start)
        self.events[node] += int(failed.sum())


def segment(run, depths, prefix):
    ids = [node for depth in depths for node in r.LEVELS[depth]]
    # Each level has its own baseline. Mixing consecutive levels would count
    # propagation time as dispersion.
    spans = [np.ptp(run.rise[r.LEVELS[d]]) for d in depths]
    joins = [n for n in ids if r.NODES[n-len(r.INPUTS)]["op"] != "sbuf"]
    result = {
        f"{prefix}_guard_events": sum(run.events[n] for n in ids),
        f"{prefix}_invalid_words": int(run.bad[ids].any(axis=0).sum()),
        f"{prefix}_clipped_events": int(run.clipped[ids].sum()),
        f"{prefix}_outside_events": int(run.outside[ids].sum()),
        f"{prefix}_worst_span_ps": study.round_ps(max(spans)),
        f"{prefix}_worst_level": depths[int(np.argmax(spans))],
    }
    if joins:
        margins = run.margin[joins]
        node, launch = np.unravel_index(np.argmin(margins), margins.shape)
        result[f"{prefix}_min_overlap_ps"] = study.round_ps(margins[node, launch])
        result[f"{prefix}_worst_join"] = joins[node]
        result[f"{prefix}_worst_launch"] = int(launch)
    else:
        # Level one has only buffers.
        result.update({f"{prefix}_{key}": "" for key in ("min_overlap_ps", "worst_join", "worst_launch")})
    return result


def row(split, run):
    cut = run.design.cut
    width = len(r.LEVELS[cut])
    mid = run.captures[1500]
    out = run.captures[3000]
    setup = 1500-mid["earliest_ps"], 3000-out["earliest_ps"]
    hold = mid["latest_ps"]-1500, out["latest_ps"]-3000
    slack = min(*setup, *hold)
    guarded = min(setup[0]-SETUP_PS, hold[0]-HOLD_PS, setup[1], hold[1])
    result = dict(split=split, design=run.design.name, cut=cut, dff_bits=width,
                  offset_ps=run.offset, words=run.count, estimated_only=int(width > TX_LIMIT),
                  invalid_words=int(run.bad.any(axis=0).sum()),
                  cut_setup_ps=study.round_ps(setup[0]), cut_hold_ps=study.round_ps(hold[0]),
                  out_setup_ps=study.round_ps(setup[1]), out_hold_ps=study.round_ps(hold[1]),
                  cut_guarded_setup_ps=study.round_ps(setup[0]-SETUP_PS),
                  cut_guarded_hold_ps=study.round_ps(hold[0]-HOLD_PS),
                  min_slack_ps=study.round_ps(slack), guarded_slack_ps=study.round_ps(guarded),
                  output_span_ps=study.round_ps(np.ptp(run.rise[r.OUTPUTS])),
                  cut_span_ps=study.round_ps(np.ptp(run.rise[r.LEVELS[cut]])))
    result.update(segment(run, range(1, cut+1), "pre"))
    result.update(segment(run, range(cut+1, len(r.LEVELS)), "post"))
    return result


def sweep(split, words):
    masks = [d for d in r.cases() if d.name in MASKS]
    depths = (ANCHOR, ALTERNATE) if split == "witness" else DEPTHS
    for mask in masks:
        for depth in depths:
            design = replace(mask, cut=depth, relaunch_shift=RELAUNCH_PS)
            # Recheck the reference and the frozen alternate at both extremes.
            offsets = r.OFFSETS if depth in (ANCHOR, ALTERNATE) else (0,)
            for offset in offsets:
                yield row(split, CutReplay(words, design, offset))


def generate():
    traffic = study.words(r.GRAPH, study.TRAIN+study.HOLDOUT, study.SEED)
    rows = list(sweep("train", traffic[:study.TRAIN]))
    rows.extend(sweep("holdout", traffic[study.TRAIN:]))
    witness = json.loads(study.WITNESS.read_bytes())["source"]["words"]
    rows.extend(sweep("witness", witness))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare against the saved sweep")
    args = parser.parse_args()
    build = r.HERE.parents[2] / "build"
    build.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="dispersion-tree-replay-cuts-", dir=build)) / "cuts.csv"
    print(out, flush=True)
    study.write_csv(out, generate())
    if args.check:
        if out.read_bytes() != (r.HERE / out.name).read_bytes():
            raise ValueError("Rebuilt cut sweep differs from the saved report")
        print("PASS")


if __name__ == "__main__":
    main()
