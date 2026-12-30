"""Measure final receiver D transitions by bit, launch and matched layout."""

import argparse
from collections import Counter
import csv
import gzip
from hashlib import sha256
import io
from itertools import combinations
import json
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
WORDS = 10_000
FIRST_FS = 50_001_000
MATCHED_PS = 3444
PERCENTILES = (1, 5, 50, 95, 99)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def stream():
    """Recreate the directed prefix and 64-bit xorshift stream from the bench."""
    mask = (1 << 32) - 1
    inputs = [0, mask] * 8
    inputs.extend(1 << bit for bit in range(32))
    inputs.extend(mask ^ (1 << bit) for bit in range(32))
    inputs.extend([0x5555aaaa, 0xaaaa5555] * 8)
    state = 0xd1b54a32d192ed03
    while len(inputs) < WORDS:
        state ^= (state << 13) & ((1 << 64) - 1)
        state ^= state >> 7
        state ^= (state << 17) & ((1 << 64) - 1)
        inputs.append(state & mask)
    return [(word, sum(((word >> i) & 15) * ((word >> (16 + i)) & 15)
                       for i in range(0, 16, 4))) for word in inputs]


def quantiles(values, prefix=""):
    """Interpolate at rank p(N−1)/100 in fs before converting to ps."""
    ordered = sorted(values)
    result = {}
    for p in PERCENTILES:
        i, rest = divmod(p * (len(ordered) - 1), 100)
        total = ordered[i] * (100 - rest) + ordered[min(i + 1, len(ordered) - 1)] * rest
        result[f"{prefix}p{p:02}_ps"] = total / 100_000
    return result


def case_key(case):
    return dict(design=case["design"], corner=case["corner"], period_ps=case["period_ps"])


def check_stimulus(case, vectors, pins):
    """Recover the exact W records using the half-period drive rule."""
    step = case["period_ps"] * 1000
    anchor = FIRST_FS + pins[0]["insertion_fs"]
    lines = []
    for i, (word, total) in enumerate(vectors):
        drive = anchor + i * step - step // 2 if i else 1000
        lines.append(f"W {drive} {i} {word:08x} {total:03x}\n")
    name = f"{case['corner']}_{case['period_ps']}_stimulus.log"
    require(sha256("".join(lines).encode()).hexdigest() == case["log_sha256"][name],
            f"{case['design']} {name}: stimulus changed")


def check_pin(case, bit, pin, sums):
    """Recover the original D, C and E records and verify their byte hash."""
    name = f"{case['corner']}_{case['period_ps']}_bit{bit}_events.log"
    step = case["period_ps"] * 1000
    first = FIRST_FS + 2 * step + pin["insertion_fs"]
    end = first + (WORDS - 1) * step + step * 9 // 10
    bins = case["transitions"][bit]
    require(len(bins) == WORDS + 1 and pin["captures"] == WORDS and
            pin["first_capture_fs"] == first and pin["last_capture_fs"] == first + (WORDS - 1) * step,
            f"{name}: incomplete or shifted captures")
    lines = []
    previous, value, changes = -1, 1, 0
    for launch, group in enumerate(bins):
        origin = FIRST_FS + launch * step
        capture = first + launch * step if launch < WORDS else end
        for delay in group:
            time = origin + delay
            require(type(delay) is int and previous < time < capture, f"{name}: unordered D")
            value ^= 1
            lines.append(f"D {time} {value}\n")
            previous = time
            changes += 1
        if launch < WORDS:
            require(changes and value == (sums[launch] >> bit) & 1,
                    f"{name}: wrong D for launch {launch}")
            lines.append(f"C {capture} {launch} {value}\n")
            previous = capture
    lines.append(f"E {end}\n")
    require(changes == pin["changes"] and
            sha256("".join(lines).encode()).hexdigest() == case["log_sha256"][name],
            f"{name}: changed D or capture record")


def measured(case, vectors):
    report = case["report"]
    pins = sorted(report["pins"].items(), key=lambda item: item[1]["bit"])
    require([p["bit"] for _, p in pins] == list(range(10)) and len(case["transitions"]) == 10,
            f"{case['design']}: missing capture pins")
    sums = [total for _, total in vectors]
    check_stimulus(case, vectors, [pin for _, pin in pins])
    for bit, (name, pin) in enumerate(pins):
        require(pin["insertion_fs"] == case["clocks_fs"][name.removesuffix("/D")],
                f"{name}: inconsistent receiver clock")
        check_pin(case, bit, pin, sums)
    return sums


def range_stats(samples):
    """Samples are (arrival_fs, launch, bit), with earliest launch breaking ties."""
    early, first, low = min(samples)
    late, last, high = max(samples, key=lambda sample: sample[0])
    return dict(early_ps=early / 1000, late_ps=late / 1000, span_ps=(late - early) / 1000,
                early_launch=first, early_bit=low, late_launch=last, late_bit=high,
                **quantiles(sample[0] for sample in samples))


def activity(groups):
    counts = Counter(map(len, groups))
    intervals = sum(counts.values())
    changed = sum(n for count, n in counts.items() if count % 2)
    multi = intervals - counts[0] - counts[1]
    return dict(intervals=intervals, changed=changed, multi_intervals=multi,
                multi_fraction=round(multi / intervals, 8),
                changed_multi=changed - counts[1], unchanged_multi=multi - changed + counts[1])


def by_bit(case, bit):
    groups = case["transitions"][bit][1:WORDS]
    samples = [(group[-1], launch, bit) for launch, group in enumerate(groups, 1)
               if len(group) % 2]
    row = dict(**case_key(case), bit=bit, **activity(groups), **range_stats(samples))
    return row, samples


def word_rows(case, vectors, sums):
    for launch in range(1, WORDS):
        mask = sums[launch - 1] ^ sums[launch]
        arrivals = [(case["transitions"][bit][launch][-1], bit) for bit in range(10)
                    if mask >> bit & 1]
        row = dict(**case_key(case), launch=launch, input_hex=f"{vectors[launch][0]:08x}",
                   previous_sum=sums[launch - 1], result=sums[launch],
                   changed_mask=f"{mask:03x}", changed_bits=len(arrivals))
        if arrivals:
            early, low = min(arrivals)
            late, high = max(arrivals, key=lambda sample: sample[0])
            row.update(early_ps=early / 1000, late_ps=late / 1000, span_ps=(late - early) / 1000,
                       early_bit=low, late_bit=high)
        yield row


def word_stats(rows):
    """Exclude empty and single-bit words from the cross-bit spread distribution."""
    worst = max(rows, key=lambda r: r["span_ps"])
    return dict(words=len(rows), worst_word_ps=worst["span_ps"],
                worst_word_launch=worst["launch"], worst_word_changed_bits=worst["changed_bits"],
                **quantiles((round(row["span_ps"] * 1000) for row in rows), "word_"))


def counts(case, rows):
    for count in range(11):
        group = [row for row in rows if row["changed_bits"] == count]
        result = dict(**case_key(case), changed_bits=count, words=len(group))
        if count and group:
            result.update(word_stats(group))
        yield result


def nine_bit_rows(case, rows):
    """Keep the same nine observed pins per launch across every TT layout."""
    for row in rows:
        if row["changed_bits"] == 9:
            launch = row["launch"]
            delays = [group[launch][-1] / 1000 if len(group[launch]) % 2 else None
                      for group in case["transitions"]]
            arrivals = {f"bit{bit}_ps": value for bit, value in enumerate(delays)}
            yield dict(**row, missing_bit=delays.index(None), **arrivals)


def comparison(left, right, left_words, right_words):
    """Compare identical launches and bit masks, including the most active subset."""
    require(len(left_words) == len(right_words) == WORDS - 1, "incomplete paired streams")
    paired = []
    for a, b in zip(left_words, right_words):
        require((a["launch"], a["changed_mask"]) == (b["launch"], b["changed_mask"]),
                "different launch or changed bits")
        if a["changed_bits"] >= 2:
            delta = round(b["span_ps"] * 1000) - round(a["span_ps"] * 1000)
            paired.append((a["changed_bits"], delta))
    for minimum in (2, max(count for count, _ in paired)):
        values = [delta for count, delta in paired if count >= minimum]
        yield dict(left=left["design"], right=right["design"], corner=left["corner"],
                   left_period_ps=left["period_ps"], right_period_ps=right["period_ps"],
                   min_changed_bits=minimum, words=len(values), right_narrower=sum(d < 0 for d in values),
                   equal=sum(d == 0 for d in values), right_wider=sum(d > 0 for d in values),
                   **quantiles(values, "delta_"))


def period_bits(left, right):
    """For each bit, pair the last D on the same transition across TT periods."""
    for bit, (a, b) in enumerate(zip(left["transitions"], right["transitions"])):
        changes = []
        for first, second in zip(a[1:WORDS], b[1:WORDS]):
            require(len(first) % 2 == len(second) % 2, f"bit {bit}: changed mask differs")
            if len(first) % 2:
                changes.append(second[-1] - first[-1])
        yield dict(design=left["design"], bit=bit, left_period_ps=left["period_ps"],
                   right_period_ps=right["period_ps"], changed=len(changes),
                   identical=sum(d == 0 for d in changes), min_delta_ps=min(changes) / 1000,
                   max_delta_ps=max(changes) / 1000, **quantiles(changes, "delta_"))


def tables(cases):
    vectors = stream()
    tables = {name: [] for name in ("cases", "bits", "words", "counts", "nine",
                                   "pairs", "periods", "period_bits")}
    matched, controls = {}, {}
    for case in cases:
        key = case_key(case)
        report = case["report"]
        failure = report.get("first_bad_launch") or {}
        row = dict(**key, run=case["run"], status=case["status"], passed=report.get("passed", False),
                   first_bad_launch=failure.get("index"), first_bad_pin=failure.get("pin"),
                   reason=failure.get("reason") or next(iter(report.get("errors", [])), None),
                   area_um2=case["area_um2"], delay_cells=case["delay_cells"])
        if not report.get("passed"):
            if not case["control"]:
                tables["cases"].append(row)
            continue
        sums = measured(case, vectors)
        words = list(word_rows(case, vectors, sums))
        if case["corner"] == "tt":
            target = matched if case["period_ps"] == MATCHED_PS else controls
            require(case["design"] not in target, f"duplicate TT period for {case['design']}")
            target[case["design"]] = (case, words)
            if case["period_ps"] == MATCHED_PS:
                tables["nine"].extend(nine_bit_rows(case, words))
        if case["control"]:
            continue
        bits, samples = zip(*(by_bit(case, bit) for bit in range(10)))
        widest = max(bits, key=lambda r: r["span_ps"])
        groups = [group for pin in case["transitions"] for group in pin[1:WORDS]]
        row.update(**activity(groups), **range_stats([sample for pin in samples for sample in pin]),
                   max_pin_span_ps=widest["span_ps"], widest_bit=widest["bit"],
                   **word_stats([word for word in words if word["changed_bits"] >= 2]))
        tables["cases"].append(row)
        tables["bits"].extend(bits)
        tables["words"].extend(words)
        tables["counts"].extend(counts(case, words))
    for (a, a_words), (b, b_words) in combinations(matched.values(), 2):
        tables["pairs"].extend(comparison(a, b, a_words, b_words))
    for design in sorted(matched.keys() & controls.keys()):
        a, a_words = controls[design]
        b, b_words = matched[design]
        require(a["source_sha256"] == b["source_sha256"] and
                a["report"]["annotation"]["sdf_sha256"] == b["report"]["annotation"]["sdf_sha256"],
                f"{design}: changed route or delay model between periods")
        tables["periods"].extend(comparison(a, b, a_words, b_words))
        tables["period_bits"].extend(period_bits(a, b))
    return tables


def event_rows(cases):
    """Include unchanged bits so multiple-transition rates retain their denominator."""
    for case in cases:
        if case["control"] or not case["report"].get("passed"):
            continue
        for bit, groups in enumerate(case["transitions"]):
            for launch, group in enumerate(groups[1:WORDS], 1):
                changed = len(group) % 2
                yield dict(**case_key(case), launch=launch, bit=bit, transitions=len(group),
                           changed=changed, arrival_ps=group[-1] / 1000 if changed else None)


def write_csv(path, rows):
    if not rows:
        return
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_gzip(path, rows):
    """Stream large tables without holding all pin intervals in memory."""
    first = next(rows, None)
    if first is None:
        return
    with gzip.GzipFile(filename=path, mode="wb", mtime=0) as compressed:
        with io.TextIOWrapper(compressed, newline="") as file:
            writer = csv.DictWriter(file, fieldnames=first, lineterminator="\n")
            writer.writeheader()
            writer.writerow(first)
            writer.writerows(rows)


def save(out, cases, record, detail=False):
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as temp:
        folder = Path(temp)
        results = tables(cases)
        for name, rows in results.items():
            if name != "words":
                write_csv(folder / f"{name}.csv", rows)
        if detail:
            write_gzip(folder / "words.csv.gz", iter(results["words"]))
            write_gzip(folder / "events.csv.gz", event_rows(cases))
        if record:
            traces = [case.pop("transitions", None) for case in cases]
            payload = json.dumps(traces, separators=(",", ":")).encode()
            raw = gzip.compress(payload, mtime=0)
            (folder / "traces.json.gz").write_bytes(raw)
            manifest = dict(traces_sha256=sha256(raw).hexdigest(), cases=cases)
            (folder / "sources.json").write_text(json.dumps(manifest, indent=2) + "\n")
        for file in folder.iterdir():
            file.replace(out / file.name)
    return results["cases"]


def load(folder):
    manifest = json.loads((folder / "sources.json").read_text())
    raw = (folder / "traces.json.gz").read_bytes()
    require(sha256(raw).hexdigest() == manifest["traces_sha256"], "trace archive changed")
    cases = manifest["cases"]
    for item, traces in zip(cases, json.loads(gzip.decompress(raw)), strict=True):
        if traces is not None:
            item["transitions"] = traces
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, help="collect the named CAE runs into a new archive")
    parser.add_argument("--controls", action="store_true", help="include the earlier TT runs")
    parser.add_argument("--archive", type=Path, default=HERE, help="read saved traces from this directory")
    parser.add_argument("--detail", action="store_true", help="also export the per-launch and per-bit CSVs")
    parser.add_argument("--out", type=Path, default=HERE, help="archive and CSV output directory")
    args = parser.parse_args()
    if args.runs:
        from collect import collect
        mapping = json.loads(args.runs.read_text())
        cases = list(collect(mapping, args.controls))
    else:
        cases = load(args.archive)
    rows = save(args.out, cases, bool(args.runs), args.detail)
    for row in rows:
        name = f"{row['design']} {row['corner']} {row['period_ps']} ps"
        if row["passed"]:
            print(f"{name} PASS, {row['span_ps']} ps total, {row['max_pin_span_ps']} ps widest pin")
        else:
            print(f"{name} FAIL, {row['reason']}")
    return next((case["status"] for case in cases if case["status"]), int(not all(
        row["passed"] for row in rows)))


if __name__ == "__main__":
    raise SystemExit(main())
