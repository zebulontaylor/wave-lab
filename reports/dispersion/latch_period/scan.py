"""Sweep the 50% TT digital windows with the frozen midpoint event model."""

import argparse
from bisect import bisect_left, bisect_right
from collections import defaultdict
import csv
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from latch_model import predict

DESIGNS = ("csax_latchleanfix", "csax_latchpad")
METRICS = ("word_p50_ps", "word_p95_ps", "word_p99_ps", "worst_word_ps",
           "activity_p50_ps", "activity_p95_ps", "activity_p99_ps", "activity_max_ps")
LIMITS = (("word_p50_ps", 50), ("word_p95_ps", 200), ("word_p95_ps", 100), ("worst_word_ps", 500))
require = predict.require


def read(path):
    with path.open() as file:
        return list(csv.DictReader(file))


def windows():
    rows = read(HERE.parent / "low_bits/digital.csv")
    return {r["variant"]: range(int(r["min_period_ps"]), int(r["max_period_ps"]) + 1)
            for r in rows if r["variant"] in DESIGNS and r["corner"] == "tt"
            and r["duty_pct"] == "50" and r["feasible"] == "True"}


def segments(periods, pin, old, changes):
    """Split when a moving opening or its pending Q can pass a fixed D edge."""
    cuts = {0, len(periods)}
    gate = pin["rise_fs"]
    pending = gate + pin["arcs_fs"]["GATE"][1 - old]
    for time in changes:
        for delay in (gate, pending):
            boundary = time - delay
            if periods[0] <= boundary <= periods[-1]:
                # Keep exact coincidences separate from both neighboring ranges.
                cuts.update((bisect_left(periods, boundary), bisect_right(periods, boundary)))
    ordered = sorted(cuts)
    return zip(ordered, ordered[1:])


def edge(first, last, periods):
    if first == last:
        return first
    require(last - first == periods[-1] - periods[0], "unexpected trigger change")
    return periods + (first - periods[0])


def summarize(spans, launches, prefix, maximum):
    import numpy as np

    ordered = np.sort(spans, axis=0)
    values = {}
    for percentile in (50, 95, 99):
        i, fraction = divmod(percentile * (len(spans) - 1), 100)
        total = ordered[i] * (100 - fraction) + ordered[i + 1] * fraction
        values[f"{prefix}_p{percentile}_ps"] = total / 100_000
    values[maximum + "_ps"] = ordered[-1] / 1000
    values[maximum + "_launch"] = launches[np.argmax(spans, axis=0)]
    return values


def coincidence(name, bit, launch, pin, period, old, value, changes):
    opening = period + pin["rise_fs"]
    reason = "D_open" if opening in changes else "D_Q"
    time = opening if reason == "D_open" else opening + pin["arcs_fs"]["GATE"][1 - old]
    require(time in changes, "unclassified tie in data events")
    early = late = None
    if old != value:
        # Every possible final arrival uses the opening or a D edge at or
        # after opening. Keeping even canceled edges makes a conservative bound.
        arrivals = [opening + pin["arcs_fs"]["GATE"][value]]
        arrivals.extend(t + pin["arcs_fs"]["D"][value] for t in changes if t >= opening)
        early = min(arrivals) + pin["wire_fs"][value]
        late = max(arrivals) + pin["wire_fs"][value]
    return dict(design=name, period_ps=period // 1000, launch=launch, bit=bit,
                coincidence=reason, time_fs=time, early_fs=early, late_fs=late)


def limits(name, periods, ties, launches, first, last):
    """Bound the distribution over all words without resolving event order."""
    import numpy as np

    affected = defaultdict(list)
    for tie in ties:
        affected[tie["period_ps"]].append(tie)
    result = []
    for period, events in sorted(affected.items()):
        mask = np.isin(launches, [event["launch"] for event in events])
        index = bisect_left(periods, period * 1000)
        lo, hi = first[:, index].copy(), last[:, index].copy()
        for event in events:
            if event["early_fs"] is not None:
                i = event["launch"]
                lo[i] = min(lo[i], event["early_fs"])
                hi[i] = max(hi[i], event["late_fs"])
        upper = (hi - lo)[launches]
        lower = np.where(mask, 0, upper)
        row = dict(design=name, period_ps=period, affected_words=int(mask.sum()))
        for label, column in (("lower", lower), ("upper", upper)):
            values = summarize(column, launches, "word", "worst_word")
            row.update({f"{label}_{key}": values[key].item() for key in METRICS[:4]})
        result.append(row)
    return result


def sweep(name, config, grid):
    """Replay each set of fixed trigger choices at its two endpoints, in fs."""
    import numpy as np

    periods = [t * 1000 for t in grid]
    require(periods and periods == sorted(set(periods)), "expected increasing periods")
    ticks = np.array(periods, dtype=np.int32)
    sums = [total for _, total in predict.analyze.stream()]
    launches = np.array([i for i in range(1, len(sums)) if (sums[i - 1] ^ sums[i]).bit_count() >= 2])
    require(len(launches) == 9719, "changed-bit population")
    shape = (len(sums), len(periods))
    first = np.full(shape, np.iinfo(np.int32).max, dtype=np.int32)
    last = np.zeros(shape, dtype=np.int32)
    active_first, active_last = first.copy(), last.copy()
    ties = []

    for bit, pin in enumerate(config["pins"]):
        is_latch = pin["clock"] == "GATE"
        if is_latch:
            # Bound all possible receiver arrivals, including either order at ties.
            delays = [delay for arc in pin["arcs_fs"].values() for delay in arc]
            require(pin["rise_fs"] + min(delays) + min(pin["wire_fs"]) > pin["capture_rise_fs"]
                    and pin["fall_fs"] + max(delays) + max(pin["wire_fs"]) <
                    periods[0] // 2 + pin["capture_rise_fs"], "latch could violate receiver bounds")
            # The earliest closing edge is at the shortest period, and the
            # latest previous close at the longest. No regrouping is allowed.
            earliest = periods[-1] // 2 + pin["fall_fs"]
            latest = periods[0] * 3 // 2 + pin["fall_fs"]
        for i in range(1, len(sums)):
            old, value = (sums[i - 1] >> bit) & 1, (sums[i] >> bit) & 1
            if is_latch:
                changes = pin["d"][i]
                require(len(changes) % 2 == old ^ value, f"bad D parity at {name} {i} bit {bit}")
                if not changes:
                    continue
                require(earliest < changes[0] and changes[-1] < latest,
                        f"D touches or crosses a closing edge at {name} {i} bit {bit}")
                ranges = segments(periods, pin, old, changes)
            elif old != value:
                ranges = [(0, len(periods))]
            else:
                continue
            for start, end in ranges:
                a, b = periods[start], periods[end - 1]
                if is_latch:
                    try:
                        left = predict.latch(pin, a, old, changes)[0]
                        right = predict.latch(pin, b, old, changes)[0]
                    except ValueError as error:
                        if not str(error).startswith("D exactly at"):
                            raise
                        require(a == b, "unclassified tie across a range of periods")
                        ties.append(coincidence(name, bit, i, pin, a, old, value, changes))
                        continue
                else:
                    left = predict.flop(pin, a, old, value)[0]
                    right = predict.flop(pin, b, old, value)[0]
                require(len(left) == len(right) and len(left) % 2 == old ^ value,
                        "event count changed within a segment")
                if not left:
                    continue
                for period, events in ((a, left), (b, right)):
                    capture = 2 * period + pin["capture_rise_fs"]
                    require(capture - period < events[0] and events[-1] < capture,
                            f"receiver crossing at {name} {i} bit {bit}")
                # A surviving GATE edge moves with T. Data edges stay fixed.
                times = ticks[start:end]
                lo = edge(left[0], right[0], times)
                hi = edge(left[-1], right[-1], times)
                idx = (i, slice(start, end))
                active_first[idx] = np.minimum(active_first[idx], lo)
                active_last[idx] = np.maximum(active_last[idx], hi)
                if old != value:
                    first[idx] = np.minimum(first[idx], hi)
                    last[idx] = np.maximum(last[idx], hi)

    ambiguous = {row["period_ps"] for row in ties}
    spans = (last - first)[launches]
    bounds = limits(name, periods, ties, launches, first, last)
    values = summarize(spans, launches, "word", "worst_word")
    values.update(summarize((active_last - active_first)[launches], launches, "activity", "activity_max"))
    rows = []
    for index, period in enumerate(grid):
        status = "ambiguous" if period in ambiguous else "ok"
        row = dict(design=name, period_ps=period, status=status, words=len(launches))
        row.update({key: array[index].item() if status == "ok" else None for key, array in values.items()})
        rows.append(row)
    ties.sort(key=lambda row: (row["period_ps"], row["launch"], row["bit"]))
    return rows, ties, bounds


def thresholds(name, cases, bounds):
    valid = [r for r in cases if r["status"] == "ok"]
    for metric, limit in LIMITS:
        best = next(r for r in valid if r[metric] <= limit)
        period = best["period_ps"]
        before, = [r for r in valid if r["period_ps"] == period - 1]
        require(all(r[f"lower_{metric}"] > limit for r in bounds if r["period_ps"] < period),
                f"an earlier tie could meet {metric} <= {limit} ps")
        require(all(r[f"upper_{metric}"] <= limit for r in bounds if r["period_ps"] > period),
                f"a later tie could exceed {metric} <= {limit} ps")
        yield dict(design=name, metric=metric, limit_ps=limit, period_ps=period,
                   previous_ps=before[metric], predicted_ps=best[metric],
                   later_misses=sum(r[metric] > limit for r in valid if r["period_ps"] > period))


def steps(name, cases):
    adjacent = [(a, b) for a, b in zip(cases, cases[1:]) if a["status"] == b["status"] == "ok"]
    for key in METRICS:
        increases = [(round(b[key] - a[key], 5), a["period_ps"]) for a, b in adjacent if b[key] > a[key]]
        size, start = max(increases, default=(0, None))
        yield dict(design=name, metric=key, adjacent_pairs=len(adjacent), increases=len(increases),
                   max_increase_ps=size, from_period_ps=start, to_period_ps=start + 1 if start else None)


def witness(models):
    """Follow the change in bit 8 that moves launch 1731 across the 99th percentile."""
    name, launch = "csax_latchpad", 1731
    vectors = predict.analyze.stream()
    prev, total = vectors[launch - 1][1], vectors[launch][1]
    for period in (3664000, 3665000, 3666000):
        changed, activity = [], []
        for bit, pin in enumerate(models[name]["pins"]):
            old, new = (prev >> bit) & 1, (total >> bit) & 1
            if pin["clock"] == "GATE":
                events, cause, _ = predict.latch(pin, period, old, pin["d"][launch])
            else:
                events, cause, _ = predict.flop(pin, period, old, new)
            activity.extend(events)
            if old != new:
                changed.append((events[-1], bit))
            if bit == 8:
                opening = period + pin["rise_fs"]
                due = opening + pin["arcs_fs"]["GATE"][new]
                _, fall, rise = pin["d"][launch]
                row = dict(design=name, period_ps=period // 1000, launch=launch,
                           previous_sum=prev, result=total, bit=bit, opening_fs=opening,
                           gate_q_due_fs=due, d_fall_fs=fall, d_rise_fs=rise,
                           fall_minus_due_fs=fall - due, trigger=cause, receiver_fs=events[-1])
        first, low = min(changed)
        last, high = max(changed)
        yield dict(**row, first_bit=low, last_bit=high, word_ps=(last - first) / 1000,
                   activity_ps=(max(activity) - min(activity)) / 1000)


def tables():
    models = predict.load()
    grids = windows()
    result = {key: [] for key in ("cases", "ties", "bounds", "thresholds", "steps")}
    for name in DESIGNS:
        rows, issues, bounds = sweep(name, models[name], grids[name])
        result["cases"].extend(rows)
        result["ties"].extend(issues)
        result["bounds"].extend(bounds)
        result["thresholds"].extend(thresholds(name, rows, bounds))
        result["steps"].extend(steps(name, rows))
    result["witness"] = list(witness(models))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    for key, table in tables().items():
        predict.analyze.write_csv(args.out / f"{key}.csv", table)
        print(len(table), "rows in", args.out / f"{key}.csv")


if __name__ == "__main__":
    main()
