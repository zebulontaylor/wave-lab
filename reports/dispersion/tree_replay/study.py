"""Measure launch sensitivity, cross-net dispersion and pulse guards on dot4."""
import argparse
import csv
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import tempfile

import numpy as np

import replay as r
from surfing.native import SEED, words

WITNESS = r.operating.PHYSICAL / "tile/witness/dot4_tt_repair.json"
TRAIN = 1024
HOLDOUT = 10_240
FILES = ("levels.csv", "joins.csv", "witness.csv", "summary.json")


def round_ps(value):
    return round(float(value), 6)


def metrics(split, run, early, late):
    """Compute spreads over the entire rectangle of launches × nets."""
    for level, ids in enumerate(r.LEVELS):
        times = run.rise[ids]
        within = np.ptp(times, axis=0)
        per_net = np.ptp(times, axis=1)
        shift = late.rise[ids] - early.rise[ids]
        pooled = max(times.max(), early.rise[ids].max(), late.rise[ids].max())
        pooled -= min(times.min(), early.rise[ids].min(), late.rise[ids].min())
        phase = run.phase[ids]
        active = phase[np.isfinite(phase)]
        yield dict(split=split, design=run.design.name, offset_ps=run.offset,
                   level=level, assisted=len(run.design.fast.intersection(ids)),
                   net_count=len(ids), words=run.count, arrival_min_ps=round_ps(times.min()),
                   arrival_max_ps=round_ps(times.max()), span_ps=round_ps(np.ptp(times)),
                   within_p50_ps=round_ps(np.median(within)),
                   within_p95_ps=round_ps(np.percentile(within, 95)),
                   within_max_ps=round_ps(within.max()), net_span_p50_ps=round_ps(np.median(per_net)),
                   net_span_max_ps=round_ps(per_net.max()),
                   cross_net_mean_span_ps=round_ps(np.ptp(times.mean(axis=1))),
                   wave_mean_span_ps=round_ps(np.ptp(times.mean(axis=0))),
                   shift_abs_max_ps=round_ps(abs(shift).max()),
                   shift_abs_p95_ps=round_ps(np.percentile(abs(shift), 95)),
                   pooled_span_ps=round_ps(pooled),
                   trigger_phase_min_ps=round_ps(active.min()) if active.size else "",
                   trigger_phase_max_ps=round_ps(active.max()) if active.size else "",
                   invalid_words=int(run.bad[ids].any(axis=0).sum()),
                   outside_events=int(run.outside[ids].sum()),
                   clipped_events=int(run.clipped[ids].sum()))


def joins(run):
    """Keep every multi-input gate, including those on unsuccessful waves."""
    for gate in r.NODES:
        if gate["op"] == "sbuf":
            continue
        node = gate["id"]
        margins = run.margin[node]
        i = int(margins.argmin())
        w = run.witness(node, i)
        yield dict(design=run.design.name, offset_ps=run.offset, level=gate["level"],
                   node=node, op=gate["op"], fanout=max(1, r.LOADS[node]),
                   assisted=int(node in run.design.fast), min_margin_ps=round_ps(margins[i]),
                   negative_words=int((margins < 0).sum()), clipped_events=int(run.clipped[node].sum()),
                   launch=i, word=w["word"], pattern=w["pattern"], skew_ps=round_ps(w["skew_ps"]),
                   overlap_ps=round_ps(w["overlap_ps"]), required_ps=round_ps(w["overlap_ps"]-w["margin_ps"]))


def summarize(run):
    failed = run.bad.any(axis=0)
    clipped = run.clipped.any(axis=0)
    outside = run.outside.any(axis=0)
    node, i = np.unravel_index(np.nanargmin(run.margin), run.margin.shape)
    invalid = np.flatnonzero(failed)
    first = None
    if invalid.size:
        j = int(invalid[0])
        first = dict(launch=j, word=f"{run.words[j]:08x}", nodes=np.flatnonzero(run.bad[:, j]).tolist())
    last_tx = r.TX + run.offset
    prior = run.rise[r.OUTPUTS, :-1]
    lead = prior.min(axis=0) - (r.PERIOD + last_tx)
    return dict(offset_ps=run.offset, words=run.count, invalid_words=int(failed.sum()),
                settled_logic_mismatches=run.settled_mismatches,
                guard_words={k: int(v.sum()) for k, v in run.guard_words.items()},
                first_invalid=first, guard_counts=dict(run.guard_counts), limits=run.limits,
                capture_ps=run.captures, outside_events=int(run.outside.sum()),
                clipped_events=int(run.clipped.sum()), clipped_words=int(clipped.sum()),
                outside_words=int(outside.sum()),
                guarded_unclipped_words=int((~(failed | clipped | outside)).sum()),
                worst_join=run.witness(int(node), int(i)),
                next_tx_before_any_prior_output=int((lead > 0).sum()),
                next_tx_lead_min_ps=round_ps(lead.min()))


def witness_rows(run, observed):
    """Report every terminal pulse, including the measured full-FAST reference."""
    roots = observed["edges"][observed["pins"]["root"]]["rise_ps"]
    for i, word in enumerate(run.words):
        for bit, node in enumerate(r.OUTPUTS):
            measured = observed["outputs"][i]["rise_ps"][bit] - roots[i]
            reference = run.design.name == "full" and run.offset == 0
            yield dict(design=run.design.name, offset_ps=run.offset, launch=i, word=f"{word:08x}", bit=bit,
                       node=node, value=int(run.bit[node, i]), arrival_ps=round_ps(run.rise[node, i]),
                       width_ps=round_ps(run.width[node, i]), invalid_word=int(run.bad[:, i].any()),
                       failing_nodes=" ".join(map(str, np.flatnonzero(run.bad[:, i]))),
                       failed_checks=" ".join(k for k, v in run.guard_words.items() if v[i]),
                       observed_full_ps=round_ps(measured) if reference else "",
                       error_ps=round_ps(run.rise[node, i] - measured) if reference else "")


def witness_pair(early, nominal, late, observed):
    """Pair the same bit and packed operand across the three eight-word bursts."""
    runs = (early, nominal, late)
    times = np.stack([run.rise[r.OUTPUTS] for run in runs])
    shift = times[-1] - times[0]
    result = dict(offsets_ps=r.OFFSETS, runs=[summarize(run) for run in runs],
                  spans_ps=[round_ps(np.ptp(t)) for t in times],
                  pooled_span_ps=round_ps(np.ptp(times)), shift_abs_max_ps=round_ps(abs(shift).max()),
                  bit_mean_ps=times.mean(axis=2).round(6).tolist(),
                  bit_mean_shift_ps=shift.mean(axis=1).round(6).tolist())
    if nominal.design.name == "full":
        roots = observed["edges"][observed["pins"]["root"]]["rise_ps"]
        actual = np.array([row["rise_ps"] for row in observed["outputs"]]).T - roots
        result["bit_mean_error_ps"] = (times[1] - actual).mean(axis=1).round(6).tolist()
    return result


def check_measured(observed):
    source = observed["source"]
    if source["period_ps"] != r.PERIOD or len(source["words"]) != 8:
        raise ValueError("Expected the repaired TT witness burst")
    result = [r.graph.reference("dot4", w) for w in source["words"]]
    if result != [row["word"] for row in observed["outputs"]]:
        raise ValueError("Wrong arithmetic in witness burst")
    if [row["word"] for row in observed["inputs"]] != source["words"]:
        raise ValueError("Wrong inputs in witness burst")


def write_csv(dest, rows):
    with dest.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def design_record(design):
    return dict(fast_ids=sorted(design.fast), cut=design.cut,
                capture_cycles=2*design.cycles if design.cut else 2,
                relaunch_shift_ps=design.relaunch_shift)


def study(dest):
    measured = json.loads(WITNESS.read_bytes())
    check_measured(measured)
    traffic = words(r.GRAPH, TRAIN+HOLDOUT, SEED)
    streams = dict(train=traffic[:TRAIN], holdout=traffic[TRAIN:],
                   witness=measured["source"]["words"])
    sources = (r.TT, r.operating.BOUNDARY, r.operating.WIDTHS, WITNESS,
               Path(r.graph.__file__), Path(r.model.__file__))
    report = dict(graph_sha256=r.digest(r.GRAPH), source_sha256={
        str(p.relative_to(r.ROOT)): sha256(p.read_bytes()).hexdigest() for p in sources},
        period_ps=r.PERIOD, tx_rise_ps=round_ps(r.TX), tx_width_ps=r.IO["tx_width_ps"],
        taps_ps=[round_ps(t) for t in r.TAPS], offsets_ps=r.OFFSETS,
        seed=hex(SEED), streams={k: dict(words=len(v), sha256=r.digest(v)) for k, v in streams.items()},
        designs={}, runs={}, witness_pairs={})
    levels, join_rows, witness = [], [], []
    cases = r.cases()
    hybrid = next(d for d in cases if d.name == "hybrid")
    finite = replace(hybrid, name="hybrid_delayed", relaunch_shift=170)
    for design in cases + [finite]:
        report["designs"][design.name] = design_record(design)
        for split, data in streams.items():
            if design == finite and split != "witness":
                continue
            if split == "witness":
                nominal = r.Replay(data, design, 0)
                witness.extend(witness_rows(nominal, measured))
                runs = [nominal]
                if design.name in ("full", "arithmetic", "fanout2"):
                    early, late = (r.Replay(data, design, offset) for offset in (-35, 35))
                    for run in (early, late):
                        witness.extend(witness_rows(run, measured))
                    report["witness_pairs"][design.name] = witness_pair(early, nominal, late, measured)
            else:
                runs = [r.Replay(data, design, offset) for offset in r.OFFSETS]
                if any(not np.array_equal(run.bit, runs[0].bit) for run in runs):
                    raise ValueError("A phase shift changed the settled logic")
                for run in runs:
                    levels.extend(metrics(split, run, runs[0], runs[-1]))
                    if split == "holdout":
                        join_rows.extend(joins(run))
            report["runs"].setdefault(split, {})[design.name] = [summarize(run) for run in runs]
            del runs
    # Probe beyond the measured response without folding phase into a neighboring wave.
    full = next(d for d in cases if d.name == "full")
    report["phase_stress"] = [summarize(r.Replay(streams["holdout"], full, offset))
                              for offset in (-250, 250)]
    write_csv(dest / "levels.csv", levels)
    write_csv(dest / "joins.csv", join_rows)
    write_csv(dest / "witness.csv", witness)
    (dest / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare a fresh replay with the archives")
    args = parser.parse_args()
    build = r.HERE.parents[2] / "build"
    build.mkdir(exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="dispersion-tree-replay-", dir=build))
    print(dest, flush=True)
    study(dest)
    if args.check:
        for name in FILES:
            if (dest / name).read_bytes() != (r.HERE / name).read_bytes():
                raise ValueError(f"Rebuilt {name} differs from the saved report")
        print("PASS")


if __name__ == "__main__":
    main()
