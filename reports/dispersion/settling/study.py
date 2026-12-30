"""Compare three measures of D activity and the quiet times around local captures."""

import argparse
from bisect import bisect_left
from itertools import combinations
from pathlib import Path
import sys
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "matched"))
import analyze as matched

METRICS = ("changed", "settled", "activity")
EDGES = ("first_changed", "last_changed", "first_settled", "first", "last")
STEP = matched.MATCHED_PS * 1000
WORDS = matched.WORDS
LOW = 0x00f
HIGH = 0x3f0


def ps(fs):
    return fs / 1000


def word(case, launch, vectors):
    """Group activity by consecutive captures at each pin, in the source clock frame."""
    packed, total = vectors[launch]
    previous = vectors[launch - 1][1]
    mask = previous ^ total
    groups = [pin[launch] for pin in case["transitions"]]
    changed = [(group[-1], bit) for bit, group in enumerate(groups) if mask >> bit & 1]
    last = [(group[-1], bit) for bit, group in enumerate(groups) if group]
    first = [(group[0], bit) for bit, group in enumerate(groups) if group]
    active = sum(1 << bit for _, bit in last)
    row = dict(design=case["design"], launch=launch, input_hex=f"{packed:08x}",
               previous_sum=previous, result=total, changed_mask=f"{mask:03x}",
               active_mask=f"{active:03x}", changed_bits=len(changed), active_bits=len(last),
               transitions=sum(map(len, groups)), mixed=bool(mask & LOW and mask & HIGH))
    if last:
        row.update(first=min(first), first_settled=min(last), last=max(last),
                   settled=max(last)[0] - min(last)[0], activity=max(last)[0] - min(first)[0])
    if changed:
        row.update(first_changed=min(changed), last_changed=max(changed),
                   changed=max(changed)[0] - min(changed)[0])
    return row


def word_export(row):
    result = {key: value for key, value in row.items() if key not in METRICS + EDGES}
    for metric in METRICS:
        result[metric + "_ps"] = ps(row[metric]) if metric in row else None
    for key in EDGES:
        time, bit = row.get(key, (None, None))
        result[key + "_ps"] = ps(time) if time is not None else None
        result[key + "_bit"] = bit
    return result


def subsets(words):
    """Fix the population using expected sums before looking at any D events."""
    eligible = [row for row in words if row["changed_bits"] >= 2]
    return dict(all=eligible, mixed=[row for row in eligible if row["mixed"]],
                one_bank=[row for row in eligible if not row["mixed"]],
                nine=[row for row in eligible if row["changed_bits"] == 9])


def distribution(values, prefix):
    q = matched.quantiles(values, prefix + "_")
    return {f"{prefix}_p{p:02}_ps": q[f"{prefix}_p{p:02}_ps"] for p in (5, 50, 95)}


def summary(design, subset, rows):
    result = dict(design=design, subset=subset, words=len(rows),
                  extra_bits=sum(r["active_bits"] > r["changed_bits"] for r in rows),
                  settled_wider=sum(r["settled"] > r["changed"] for r in rows),
                  activity_wider=sum(r["activity"] > r["settled"] for r in rows))
    for metric in METRICS:
        worst = max(rows, key=lambda r: r[metric])
        result.update(distribution([r[metric] for r in rows], metric))
        result[metric + "_max_ps"] = ps(worst[metric])
        result[metric + "_max_launch"] = worst["launch"]
    largest = max(rows, key=lambda r: r["activity"] - r["changed"])
    result.update(max_extension_ps=ps(largest["activity"] - largest["changed"]),
                  extension_launch=largest["launch"])
    earlier = max(rows, key=lambda r: r["activity"] - r["settled"])
    result.update(max_first_extension_ps=ps(earlier["activity"] - earlier["settled"]),
                  first_extension_launch=earlier["launch"])
    return result


def paired(left, right, subset, a, b):
    matched.require([(r["launch"], r["changed_mask"]) for r in a] ==
                    [(r["launch"], r["changed_mask"]) for r in b], "different paired populations")
    for metric in METRICS:
        deltas = [y[metric] - x[metric] for x, y in zip(a, b)]
        yield dict(left=left, right=right, subset=subset, metric=metric, words=len(deltas),
                   right_narrower=sum(d < 0 for d in deltas), tied=sum(d == 0 for d in deltas),
                   right_wider=sum(d > 0 for d in deltas), **distribution(deltas, "delta"))


class Gap(NamedTuple):
    fs: int
    censored: bool
    bit: int


def pin_gaps(groups, insertion, bit):
    """Find strict neighbors across the whole trace, including warmup and the drain."""
    times = [launch * STEP + t for launch, group in enumerate(groups) for t in group]
    for launch in range(WORDS):
        capture = (launch + 2) * STEP + insertion
        index = bisect_left(times, capture)
        if index < len(times) and times[index] == capture:
            raise ValueError(f"bit {bit} launch {launch} D coincides with capture")
        # Simulation starts at time zero. Each pin stops 0.9 periods after its last capture.
        before = capture - times[index - 1] if index else capture + matched.FIRST_FS
        after = times[index] - capture if index < len(times) else (WORDS - launch) * STEP - STEP // 10
        yield Gap(before, index == 0, bit), Gap(after, index == len(times), bit)


def quiet(case):
    """Align receiver edges for a common offset, then also measure the unshifted trace."""
    pins = sorted(case["report"]["pins"].values(), key=lambda pin: pin["bit"])
    insertion = [pin["insertion_fs"] for pin in pins]
    streams = [pin_gaps(groups, clock, bit)
               for bit, (groups, clock) in enumerate(zip(case["transitions"], insertion))]
    for launch, gaps in enumerate(zip(*streams)):
        before, after = map(min, zip(*gaps))
        # A censored lower bound can win a minimum only when no smaller observed gap exists.
        local = min(Gap(p.fs + q.fs, p.censored or q.censored, p.bit) for p, q in gaps)
        source_before = min(Gap(p.fs - insertion[p.bit], p.censored, p.bit) for p, _ in gaps)
        source_after = min(Gap(q.fs + insertion[q.bit], q.censored, q.bit) for _, q in gaps)
        common = Gap(before.fs + after.fs, before.censored or after.censored, before.bit)
        source = Gap(source_before.fs + source_after.fs, source_before.censored or source_after.censored,
                     source_before.bit)
        matched.require(source.fs > 0, f"overlapping source-frame transitions at launch {launch}")
        yield dict(design=case["design"], launch=launch, pre=before, post=after, common=common,
                   local=local, source=source, source_pre=source_before, source_post=source_after,
                   censored_pins=sum(p.censored or q.censored for p, q in gaps))


def quiet_export(row):
    result = dict(design=row["design"], launch=row["launch"], censored_pins=row["censored_pins"])
    for key in ("pre", "post", "common", "local", "source"):
        gap = row[key]
        result[key + "_ps"] = ps(gap.fs)
        result[key + "_censored"] = gap.censored
    for key in ("pre", "post", "local", "source_pre", "source_post"):
        result[key + "_bit"] = row[key].bit
    return result


def quiet_summary(case, rows):
    """A bound is sufficient for a minimum only when it clears the observed minimum."""
    clocks = [pin["insertion_fs"] for pin in case["report"]["pins"].values()]
    result = dict(design=case["design"], captures=len(rows), clock_skew_ps=ps(max(clocks) - min(clocks)),
                  censored_pin_intervals=sum(r["censored_pins"] for r in rows))
    for metric in ("pre", "post", "common", "source", "local"):
        complete = [r for r in rows if not r[metric].censored]
        worst = min(rows, key=lambda r: r[metric])
        matched.require(not worst[metric].censored, f"unresolved {metric} minimum")
        result[metric + "_observed"] = len(complete)
        result[metric + "_min_ps"] = ps(worst[metric].fs)
        result[metric + "_min_launch"] = worst["launch"]
        result[metric + "_p50_ps"] = matched.quantiles([r[metric].fs for r in complete])["p50_ps"]
    common = rows[result["common_min_launch"]]
    result.update(common_pre_bit=common["pre"].bit, common_pre_ps=ps(common["pre"].fs),
                  common_post_bit=common["post"].bit, common_post_ps=ps(common["post"].fs))
    return result


def quiet_pairs(left, right, a, b):
    """Compare only captures where both ends of both common intervals are observed."""
    for metric in ("pre", "post", "common", "source", "local"):
        deltas = [y[metric].fs - x[metric].fs for x, y in zip(a, b, strict=True)
                  if not x[metric].censored and not y[metric].censored]
        yield dict(left=left, right=right, metric=metric, captures=len(deltas),
                   right_longer=sum(d > 0 for d in deltas), tied=sum(d == 0 for d in deltas),
                   right_shorter=sum(d < 0 for d in deltas), **distribution(deltas, "delta"))


def examples(case, rows, launches):
    for launch in sorted(launches):
        row = word_export(rows[launch - 1])
        for bit, pin in enumerate(case["transitions"]):
            row[f"bit{bit}_ps"] = " ".join(str(ps(t)) for t in pin[launch])
        yield row


def study():
    vectors = matched.stream()
    cases = [c for c in matched.load(matched.HERE) if c["corner"] == "tt" and
             c["period_ps"] == matched.MATCHED_PS and not c["control"]]
    matched.require(len(cases) == len({c["design"] for c in cases}) == 9, "expected nine TT runs")
    tables = {name: [] for name in ("summary", "pairs", "quiet", "quiet_pairs", "examples",
                                    "words", "captures")}
    populations, captures = {}, {}
    launches = set()
    for case in cases:
        design = case["design"]
        matched.require(case["report"]["passed"], f"{design} failed")
        matched.measured(case, vectors)
        rows = [word(case, launch, vectors) for launch in range(1, WORDS)]
        populations[design] = subsets(rows)
        for subset, group in populations[design].items():
            stats = summary(design, subset, group)
            tables["summary"].append(stats)
            if subset == "all":
                launches.update((stats["extension_launch"], stats["first_extension_launch"]))
        launches.update(row["launch"] for row in populations[design]["nine"])
        tables["words"].extend(rows)
        captures[design] = list(quiet(case))
        gaps = quiet_summary(case, captures[design])
        tables["quiet"].append(gaps)
        if gaps["common_min_launch"] > 0:
            launches.add(gaps["common_min_launch"])
        tables["captures"].extend(captures[design])
    for left, right in combinations(populations, 2):
        for subset, a in populations[left].items():
            tables["pairs"].extend(paired(left, right, subset, a, populations[right][subset]))
        tables["quiet_pairs"].extend(quiet_pairs(left, right, captures[left], captures[right]))
    for case in cases:
        design = case["design"]
        rows = [r for r in tables["words"] if r["design"] == design]
        tables["examples"].extend(examples(case, rows, launches))
    return tables


def write(tables, out, detail):
    out.mkdir(exist_ok=True, parents=True)
    for name in ("summary", "pairs", "quiet", "quiet_pairs", "examples"):
        matched.write_csv(out / f"{name}.csv", tables[name])
    if detail:
        for name, export in (("words", word_export), ("captures", quiet_export)):
            matched.write_gzip(out / f"{name}.csv.gz", (export(row) for row in tables[name]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE)
    parser.add_argument("--detail", action="store_true", help="also output every word and capture")
    args = parser.parse_args()
    write(study(), args.out, args.detail)


if __name__ == "__main__":
    main()
