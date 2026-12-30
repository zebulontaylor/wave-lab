"""Compare receiver D arrival times on matched four-wave tile launches."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SIMULATION = HERE.parents[1] / "four_wave/data/simulation.json"
STREAMS = {"standard": "target", "stress": "stress"}
LAYOUTS = ("direct", "mid21")
WORDS = 10_000
PERIOD_FS = 1_500_000
FIRST_FS = 50_001_000
SHAPE = (WORDS - 1, 4, 10)
DOTS = ("00", "01", "10", "11")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sums(inputs):
    """Multiply two rows by two columns of four unsigned nibbles each."""
    lanes = ((inputs[:, None] >> np.arange(0, 64, 4, dtype=np.uint64)) & 15)
    lanes = lanes.astype(np.uint16).reshape(WORDS, 4, 4)
    return (lanes[:, :2] @ lanes[:, 2:].transpose(0, 2, 1)).reshape(WORDS, 4)


def changed(data):
    masks = data["sums"][1:] ^ data["sums"][:-1]
    return ((masks[..., None] >> np.arange(10)) & 1).astype(bool)


def load():
    """Return time offsets in fs from source launch i for i = 1 through 9999."""
    runs = json.loads(SIMULATION.read_text())
    sources = json.loads((HERE / "sources.json").read_text())
    data = {}
    with np.load(HERE / "traces.npz", allow_pickle=False) as archive:
        for stream, label in STREAMS.items():
            inputs = archive[stream + "_inputs"]
            require(inputs.shape == (WORDS,) and inputs.dtype == "<u8", stream)
            sample = dict(inputs=inputs, sums=sums(inputs))
            changes = changed(sample)
            for layout in LAYOUTS:
                key = f"{layout}_{label}"
                source = sources[key]
                require(source["run"] == runs[key]["run"], key)
                require(source["sdf"] == runs[key]["tt_1500"]["sdf"], key)
                require(source["inputs_sha256"] == sha256(inputs.tobytes()).hexdigest(), key)
                trace = {field: archive[f"{key}_{field}"] for field in ("first_fs", "last_fs", "count")}
                for field, array in trace.items():
                    dtype = "u1" if field == "count" else "<i4"
                    require(array.shape == SHAPE and array.dtype == dtype and
                            sha256(array.tobytes()).hexdigest()
                            == source["sha256"][field], f"{key} {field} differs from archive")
                first, last, count = trace["first_fs"], trace["last_fs"], trace["count"]
                require(np.array_equal(count % 2, changes), f"{key} changed bits")
                require(np.array_equal(first == 0, count == 0) and
                        np.array_equal(first == last, count <= 1) and np.all(first <= last),
                        f"{key} transition times")
                upper = 4 * PERIOD_FS + np.array(source["insertion_fs"]).reshape(4, 10)
                require(np.all((count == 0) | ((first > upper - PERIOD_FS) & (last < upper))),
                        f"{key} local capture interval")
                sample[layout] = trace
            data[stream] = sample
    return data


def final_times(trace, changes):
    """Leave bits that held their value out of both endpoints."""
    last = trace["last_fs"]
    earliest = np.where(changes, last, np.iinfo(last.dtype).max).min(axis=2)
    latest = np.where(changes, last, 0).max(axis=2)
    return earliest, latest


def spreads(data):
    """Pair the same launch and dot for both metrics and both layouts."""
    changes = changed(data)
    eligible = changes.sum(axis=2) >= 2
    result = {}
    for layout in LAYOUTS:
        trace = data[layout]
        earliest, latest = final_times(trace, changes)
        first = trace["first_fs"]
        activity_start = np.where(first > 0, first, np.iinfo(first.dtype).max).min(axis=2)
        result[layout] = {
            "final_fs": (latest - earliest)[eligible],
            "activity_fs": (trace["last_fs"].max(axis=2) - activity_start)[eligible],
        }
    result["delta"] = {field: result["mid21"][field] - result["direct"][field]
                       for field in result["direct"]}
    return result


def quantiles(values):
    """Nearest ranks with exact integer arithmetic, including the 99.9th percentile."""
    ordered = np.sort(values)
    return {p / 10: int(ordered[(p * len(ordered) - 1) // 1000])
            for p in (*range(10, 1000, 10), 999, 1000)}


def paired(direct, mid21):
    """A negative paired difference means the midpoint narrowed the interval."""
    delta = mid21 - direct
    d, m, change = (quantiles(values) for values in (direct, mid21, delta))
    return dict(dots=len(delta), narrower=int((delta < 0).sum()), equal=int((delta == 0).sum()),
                wider=int((delta > 0).sum()), direct_median_fs=d[50], mid21_median_fs=m[50],
                direct_p99_fs=d[99], mid21_p99_fs=m[99], delta_min_fs=int(delta.min()),
                delta_p1_fs=change[1], delta_median_fs=change[50], delta_mean_fs=round(delta.mean(), 3),
                delta_p99_fs=change[99], delta_max_fs=change[100])


def bit_rows(stream, layout, trace, changes, p99):
    """Count spread endpoints in the full sample and at or above the pooled p99."""
    earliest, latest = final_times(trace, changes)
    eligible = changes.sum(axis=2) >= 2
    tail = eligible & (latest - earliest >= p99)
    last = trace["last_fs"]
    first_bit = eligible[..., None] & (last == earliest[..., None])
    last_bit = eligible[..., None] & (last == latest[..., None])
    multiple = trace["count"] > 1
    for dot, columns in [("all", slice(None)), *zip(DOTS, range(4))]:
        for bit in range(10):
            index = np.s_[:, columns, bit]
            changed_bits = changes[index]
            arrivals = last[index][changed_bits]
            q = quantiles(arrivals)
            yield dict(stream=stream, layout=layout, dot=dot, bit=bit, changed=len(arrivals),
                       unchanged_multi=int((multiple[index] & ~changed_bits).sum()),
                       changed_multi=int((multiple[index] & changed_bits).sum()),
                       min_fs=int(arrivals.min()), p1_fs=q[1], median_fs=q[50],
                       p99_fs=q[99], max_fs=q[100],
                       first=int(first_bit[index].sum()), last=int(last_bit[index].sum()),
                       tail_first=int((first_bit[index] & tail[:, columns]).sum()),
                       tail_last=int((last_bit[index] & tail[:, columns]).sum()))


def tables(data):
    runs = json.loads(SIMULATION.read_text())
    rows = {name: [] for name in ("quantiles", "pairs", "counts", "dots", "bits")}
    for stream, sample in data.items():
        changes = changed(sample)
        counts = changes.sum(axis=2)
        eligible = counts >= 2
        measured = spreads(sample)
        for metric in ("final", "activity"):
            field = metric + "_fs"
            for layout, values in measured.items():
                q = quantiles(values[field])
                for percentile, span in q.items():
                    rows["quantiles"].append(dict(stream=stream, metric=metric, layout=layout,
                                                  percentile=f"{percentile:g}", span_fs=span))
                if metric == "final" and layout in LAYOUTS:
                    expected = runs[f"{layout}_{STREAMS[stream]}"]["tt_1500"]["spread"]
                    actual = dict(dots=len(values[field]), median_ps=q[50] / 1000,
                                  p99_ps=q[99] / 1000, max_ps=q[100] / 1000)
                    require(actual == expected, f"{stream} {layout} differs from four_wave")
                    rows["bits"].extend(bit_rows(stream, layout, sample[layout], changes, q[99]))
            direct, mid21 = (measured[layout][field] for layout in LAYOUTS)
            rows["pairs"].append(dict(stream=stream, metric=metric, **paired(direct, mid21)))
        direct, mid21 = (measured[layout]["final_fs"] for layout in LAYOUTS)
        for n in np.unique(counts[eligible]):
            mask = counts[eligible] == n
            rows["counts"].append(dict(stream=stream, changed_bits=n, **paired(direct[mask], mid21[mask])))
        for i, dot in enumerate(DOTS):
            mask = np.nonzero(eligible)[1] == i
            rows["dots"].append(dict(stream=stream, dot=dot, **paired(direct[mask], mid21[mask])))
    return rows


def export(out):
    rows = tables(load())
    out.mkdir(parents=True, exist_ok=True)
    for name, table in rows.items():
        with (out / f"{name}.csv").open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=table[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(table)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE)
    export(parser.parse_args().out)
