"""Replay the binary-dot CAE traces and compare the original CSA with TT ngspice."""

import argparse
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "wave-eda"))
from replay import cases, engine
import width
from width import explore

FORK = HERE.parent / "dispersion/fork_circuit"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    with gzip.open(path) as f:
        return json.load(f)


def load(folder, data, tag):
    manifest = data["manifest"]
    sdf = data["sdf"][tag]
    require(sha256(sdf.encode()).hexdigest() == manifest["annotation"][tag]["sdf_sha256"],
            "SDF differs from the gate manifest")
    path = folder / f"{tag}.sdf"
    path.write_text(sdf)
    circuit = width.load(path, manifest)
    ports, pins = cases.interface(circuit, manifest)
    circuit.receivers = {pin: circuit.receivers[pin] for pin in pins}
    if "vcs" in data:
        words, answers = cases._custom_stream(path, manifest, len(ports), len(pins))
    else:
        with (FORK / "vectors.csv").open() as f:
            pairs = list(csv.DictReader(f))
        words = [int(row["word"], 16) for row in pairs]
        answers = [int(row["sum"]) for row in pairs]
    return circuit, pins, ports, words, answers


def compare_vcs(data, tag, circuit, pins, ports, words, answers):
    """Reconstruct D, C and E records including warm-up and an optional fatal stop."""
    point = data["manifest"]["integrated"]["cases"][tag]
    expected = data["vcs"][tag]
    stop = expected["stop_fs"]
    period = point["period_ps"] * 1000
    inputs = engine.WordStreams([words], ports, cases.FIRST_CLOCK_FS, period)
    observed = engine.Packed(circuit, inputs, 3 * len(words)).run().traces[0]
    errors, transitions, captures = [], 0, 0
    gaps = []
    for bit, pin in enumerate(pins):
        first = cases.FIRST_CLOCK_FS + circuit.receivers[pin] + 2 * period
        end = stop or first + (len(words) - 1) * period + 9 * period // 10
        events = observed[pin]
        lines = []
        j = 0
        for n, answer in enumerate(answers):
            edge = first + n * period
            if edge > end:
                break
            while j < len(events) and events[j][0] < edge:
                t, value = events[j]
                lines.append(f"D {t} {cases.BITS[value]}\n")
                j += 1
            want = (answer >> bit) & 1
            if j < len(events) and events[j][0] <= end:
                require(events[j][0] != edge, f"{pin} changed on capture {n}")
                gaps.append((events[j][0] - edge, n, bit))
            if j == 0 or events[j - 1][1] != want:
                errors.append(dict(launch=n, bit=bit, edge_fs=edge,
                                   last_change_fs=events[j - 1][0] if j else None))
            lines.append(f"C {edge} {n} {want}\n")
            captures += 1
        for t, value in events[j:]:
            if t <= end:
                lines.append(f"D {t} {cases.BITS[value]}\n")
                j += 1
        transitions += j
        if not stop:
            lines.append(f"E {end}\n")
        require(sha256("".join(lines).encode()).hexdigest() == expected["log_sha256"][bit],
                f"{data['run']} {tag} {pin} differs from the VCS trace")
    bad = expected["bad"]
    if bad:
        require(len(errors) == 1 and errors[0]["launch"] == bad["index"]
                and pins[errors[0]["bit"]] == bad["pin"] + "/D", "wrong failing capture")
    else:
        require(not errors, f"unexpected capture error {errors[:1]}")
    gap, n, bit = min(gaps)
    return dict(run=data["run"], period_ps=point["period_ps"], code=point["code"],
                next_change=dict(gap_fs=gap, launch=n, bit=bit),
                transitions=transitions, captures=captures, errors=errors)


def measure(trace, answers, predicted=None, *, analog=False):
    """Count all D crossings after initialization, including pulses on unchanged bits."""
    widths, changed, changes = {}, 0, []
    if not analog:
        for bit, events in enumerate(trace[0]):
            require(events and events[-1][1] == (answers[0] >> bit) & 1, "incorrect initial word")
    if predicted is not None:
        require(len(predicted) == len(answers) - 1, "missing launch records")
    for n in range(1, len(answers)):
        offsets = []
        for bit, events in enumerate(trace[n]):
            level = (answers[n - 1] >> bit) & 1
            for t, value in events:
                require(value == 1 - level, f"invalid transition on launch {n}, bit {bit}")
                level = value
                offsets.append(t)
                changes.append((t, n, bit))
            require(level == (answers[n] >> bit) & 1, f"wrong settled result on launch {n}")
            changed += (answers[n - 1] ^ answers[n]) >> bit & 1
        widths[n] = max(offsets) - min(offsets) if offsets else 0
        if predicted is not None:
            record = predicted[n - 1]
            require(record["launch"] == n and record["transitions"] == len(offsets)
                    and (not offsets or (record["first_fs"] == min(offsets)
                                         and record["last_fs"] == max(offsets)
                                         and record["width_fs"] == widths[n])), f"wrong width at launch {n}")
    order = sorted(widths, key=widths.get, reverse=True)
    return dict(transitions=len(changes), changed=changed, early_fs=min(changes)[0],
                late_fs=max(changes)[0], pooled_fs=max(changes)[0] - min(changes)[0],
                top_two=[dict(launch=n, width_fs=widths[n]) for n in order[:2]])


def ngspice(pins, answers, digital):
    spice = read(FORK / "crossings.json.gz")["original"]
    require(spice["config"]["period_ps"] == 6000, "changed reference stimulus period")
    trace = [[[] for pin in pins] for _ in answers]
    for bit, pin in enumerate(pins):
        for n, events in enumerate(spice["pins"][pin.replace("/", ":")]["events"]):
            trace[n][bit] = [[round(t * 1000), value] for t, value in events]
    analog = measure(trace, answers, analog=True)
    differences = {"ngspice_only": 0, "sdf_only": 0}
    for n in range(1, len(answers)):
        for a, d in zip(trace[n], digital[n], strict=True):
            if bool(a) != bool(d):
                differences["ngspice_only" if a else "sdf_only"] += 1
    differences["bit0_launch24_fs"] = dict(ngspice=trace[24][0], sdf=digital[24][0])
    return dict(ngspice=analog, pulse_differences=differences)


def isolated(circuit, pins, ports, words):
    """Independently group receiver events by widely separated source clocks."""
    period = 100_000_000
    inputs = engine.WordStreams([words], ports, 0, period)
    queues = engine.Packed(circuit, inputs, max(512, len(words) * 3)).run().traces[0]
    trace = [[[] for pin in pins] for _ in words]
    for bit, pin in enumerate(pins):
        for t, value in queues[pin]:
            launch, offset = divmod(t, period)
            trace[launch][bit].append([offset, value])
    return trace


def directed(circuit, pins, ports, words, baseline):
    """Replay the widest new pair independently against the binary-dot arithmetic."""
    trial = explore.search(circuit, ports, words, baseline, explore=4, top=8)
    best = trial["witnesses"][0]
    pair = explore.pair(best)
    answers = [(w >> 16) + 8 - ((w ^ (w >> 8)) & 255).bit_count() for w in pair]
    found = measure(isolated(circuit, pins, ports, list(pair)), answers)
    require(found["pooled_fs"] == best["width_fs"] == trial["observed_width_fs"]
            and found["transitions"] == best["transitions"]
            and found["transitions"] - found["changed"] == best["glitches"],
            "search witness failed replay")
    return dict(extra_pairs=trial["additional_transitions"], answers=answers,
                **{key: best[key] for key in ("from_hex", "to_hex", "width_fs", "transitions", "glitches")})


def analyze(key, case, tag, design):
    circuit, pins, ports, words, answers = design
    trace = isolated(circuit, pins, ports, words)
    if "vcs" in case:
        reference = compare_vcs(case, tag, *design)
        result = dict(vcs=reference)
        options = dict(period_fs=reference["period_ps"] * 1000)
    else:
        result = ngspice(pins, answers, trace)
        options = dict(period_fs=6_000_000, capture_cycles=1)
    start = perf_counter()
    estimate = width.measure(circuit, ports, words, expected=answers, **options)
    elapsed = perf_counter() - start
    if key.startswith("retuned_"):
        result["search"] = directed(circuit, pins, ports, words, estimate)
    sdf = measure(trace, answers, estimate["launches"])
    require(estimate["observed_width_fs"] == sdf["top_two"][0]["width_fs"]
            and estimate["pooled_width_fs"] == sdf["pooled_fs"]
            and estimate["bound_width_fs"] >= sdf["pooled_fs"]
            and estimate["glitches"] == sdf["transitions"] - sdf["changed"],
            f"{key} width or glitch count mismatch")
    require(estimate["earliest"]["first_fs"] == sdf["early_fs"]
            and estimate["latest"]["last_fs"] == sdf["late_fs"], "wrong extreme witness")
    sdf["bound_fs"] = estimate["bound_width_fs"]
    sdf["early_launch"] = estimate["earliest"]["launch"]
    sdf["late_launch"] = estimate["latest"]["launch"]
    replay = estimate["continuous"]
    bad = case["vcs"][tag]["bad"] if "vcs" in case else None
    if bad:
        first = replay["first_sample_error"]
        require(first["launch_id"] == bad["index"] and first["pin"] == bad["pin"] + "/D",
                "wrong first sample error")
    else:
        require(replay["sample_errors"] == 0 and replay["captures"] == len(words) * len(pins),
                "wrong capture count or value")
    sdf["full_stream_errors"] = replay["sample_errors"]
    print(f"{key}  {len(words)-1} pairs in {elapsed:.3f} s")
    return dict(**result, sdf=sdf)


def check():
    data = read(HERE / "cases.json.gz")
    results = {}
    with TemporaryDirectory() as temp:
        (Path(temp) / "vectors.hex").write_text(data.pop("vectors"))
        for name, case in data.items():
            for tag in case["sdf"]:
                key = f"{name}_{tag}"
                results[key] = analyze(key, case, tag, load(Path(temp), case, tag))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="write a fresh comparison")
    args = parser.parse_args()
    start = perf_counter()
    results = check()
    if args.out:
        args.out.write_text(json.dumps(results, indent=2) + "\n")
    else:
        require(results == json.loads((HERE / "results.json").read_text()), "comparison differs")
    print(f"Checked {len(results)} comparisons in {perf_counter()-start:.3f} s")
