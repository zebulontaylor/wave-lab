"""Replay the two dot4 witnesses at the last XOR and its receiver."""

import argparse
from bisect import bisect_left
import csv
from dataclasses import dataclass
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
sys.path.insert(0, str(LAB.parent / "wave-physical"))

from surfing.reference.measure import band
from surfing.tile import run, witness
from surfing.tile.measure import expected
from surfing.tile.trace import edges, events, payload_sha256, read_raw, widths

WIRES = ("t464", "n464", "t466", "n466", "f474")
OUTPUTS = ("t474", "n474", "q8")
LIBS = ("models.spice", "and.spice", "dual.spice", "io.spice")
ORIGINAL, REPAIR = "original", "repair"
PAIRS = (ORIGINAL, REPAIR)
SOURCE = HERE / "source.csv.gz"
MANIFEST = HERE / "sources.json"
VDD = 1.8
ROOTS = list(range(200, 8200, 1000))
STOP = 9600
DESIGN = witness.circuit("dot4")
WORDS = DESIGN["source"]["words"]
TRUTH = [expected(DESIGN["graph"], w) for w in WORDS]
IDS = [i for launch, _, _ in witness.WINDOWS["dot4"] for i in range(launch-2, launch+2)]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def table(rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode()


def extract():
    """Keep every sample, including quiet rails and startup, from the two witnesses."""
    records = []
    manifest = dict(words=WORDS, roots_ps=ROOTS, stop_ps=STOP, traces={})
    for name in PAIRS:
        repair = name == REPAIR
        dest = run.BUILD / "witness" / ("dot4_tt_repair" if repair else "dot4_tt")
        d = witness.circuit("dot4", repair=repair)
        if (dest / "run.sp").read_text() != d["deck"]:
            raise ValueError(f"{dest} does not match the eight-word deck")
        path = dest / "trace.raw"
        time, signals = read_raw(path, STOP)
        if edges(time, signals["clk"], VDD/2)["rise_ps"] != ROOTS:
            raise ValueError(f"wrong root schedule in {path}")
        files = {lib: digest(dest / lib) for lib in LIBS}
        if files != manifest.setdefault("includes_sha256", files):
            raise ValueError("the two witnesses use different cell models")
        manifest["traces"][name] = dict(deck_sha256=digest(dest / "run.sp"),
                                        payload_sha256=payload_sha256(path), samples=len(time))
        for i, t in enumerate(time):
            records.append(dict(source=name, time_ps=t, **{n:signals[n][i] for n in WIRES+OUTPUTS}))
    raw = table(records)
    manifest["source_csv_sha256"] = sha256(raw).hexdigest()
    return raw, manifest


def sources():
    manifest = json.loads(MANIFEST.read_text())
    raw = gzip.decompress(SOURCE.read_bytes())
    if (sha256(raw).hexdigest() != manifest["source_csv_sha256"] or
            manifest["words"] != WORDS or manifest["roots_ps"] != ROOTS):
        raise ValueError("wrong witness data")
    data = {name: {n:[] for n in ("time_ps", *WIRES, *OUTPUTS)} for name in PAIRS}
    for row in csv.DictReader(io.StringIO(raw.decode())):
        cols = data[row.pop("source")]
        for field, value in row.items():
            cols[field].append(float(value))
    for name, cols in data.items():
        t = cols["time_ps"]
        if (len(t) != manifest["traces"][name]["samples"] or t[0] != 0 or
                abs(t[-1]-STOP) > .001 or any(x >= y for x, y in zip(t, t[1:]))):
            raise ValueError(f"bad time vector in {name}")
    return data


@dataclass(frozen=True)
class Case:
    name: str
    data: str = ORIGINAL
    fast: str = ORIGINAL
    advance_466: int = 0
    advance_fast: int = 0

    def advance(self, pin):
        if pin == "f474":
            return self.advance_fast
        return self.advance_466 if pin.endswith("466") else 0


def cases():
    for data in PAIRS:
        for fast in PAIRS:
            yield Case(f"{data}_{fast}", data, fast)
        yield Case(f"{data}_off", data, "off")
    # Advance FAST by the same amount as the later operand to hold phase fixed.
    for advance in range(0, 61, 10):
        for relative in (-25, 0, 25, 50, 75, 100):
            if advance or relative:
                yield Case(f"shift_{advance}_{relative}", advance_466=advance,
                           advance_fast=advance+relative)
    yield Case("fast_only", advance_fast=145)
    yield Case("data_only", advance_466=55)


def shifted(time, volts, advance):
    """Translate the entire train. Clip at the trace ends with linear interpolation."""
    def value(t):
        j = bisect_left(time, t)
        if not j or j == len(time):
            return volts[0 if not j else -1]
        fraction = (t-time[j-1])/(time[j]-time[j-1])
        return volts[j-1] + fraction*(volts[j]-volts[j-1])

    yield 0, value(advance)
    for t, v in zip(time, volts, strict=True):
        if 0 < t-advance < STOP:
            yield t-advance, v
    yield STOP, value(STOP+advance)


def deck(data, case, step):
    # Select the cell and loads directly from the connected deck.
    lines = DESIGN["deck"].splitlines()
    keep = ("Vclear", "Xg474", "Xrx8", "Cq8", "Cwiret474", "Cwiren474")
    body = ["dot4 XOR 474", *lines[1:8], "Vdd vdd 0 1.8"]
    body.extend(line for line in lines if line.partition(" ")[0] in keep)
    for pin in WIRES:
        name = case.fast if pin == "f474" else case.data
        if name == "off":
            body.append("Vf474 f474 0 0")
            continue
        src = data[name]
        points = shifted(src["time_ps"], src[pin], case.advance(pin))
        body.append(f"V{pin} {pin} 0 PWL(")
        body.extend(f"+ {t:.17g}p {v:.17g}" for t, v in points)
        body.append("+ )")
    probes = " ".join(f"v({pin})" for pin in (*WIRES, *OUTPUTS, "xg474.gf"))
    body.extend([f".save {probes}", ".control", "set num_threads=1",
                 f"tran {step}p {STOP}p 0 {step}p", "write trace.raw all",
                 "quit", ".endc", ".end", ""])
    return "\n".join(body)


def slots(pulses):
    """Assign each crossing to a fixed time window even when a pulse is missing."""
    out = [[] for _ in ROOTS]
    for t, width, bit in pulses:
        i = int((t-ROOTS[0]-1000)//1000)
        if not 0 <= i < len(ROOTS) or t+width >= ROOTS[i]+2000:
            raise ValueError(f"pulse escapes its slot at {t} ps")
        out[i].append((t, width, bit))
    return out


def measure(case, step, time, signals):
    es = {name: edges(time, signals[name], VDD/2) for name in WIRES+OUTPUTS}
    left, right, output = [slots(events(run.rail(k), es)) for k in (464, 466, 474)]
    fast = es["f474"]
    if len(widths(fast)) != (0 if case.fast == "off" else len(ROOTS)):
        raise ValueError("wrong FAST pulse count")
    rows = []
    for i, root in enumerate(ROOTS):
        if len(left[i]) != 1 or len(right[i]) != 1:
            raise ValueError(f"wrong input count at launch {i}")
        a, aw, av = left[i][0]
        b, bw, bv = right[i][0]
        bit = TRUTH[i][474]
        if (av, bv, av ^ bv) != tuple(TRUTH[i][k] for k in (464, 466, 474)):
            raise ValueError(f"wrong input pulses at launch {i}")
        start, stop = root+1000, root+2000
        lo, hi = bisect_left(time, start), bisect_left(time, stop)
        active, quiet = (signals[n] for n in (("t474", "n474") if bit else ("n474", "t474")))
        if not all(max(signals[n][lo], signals[n][hi]) < .1*VDD for n in OUTPUTS[:2]):
            raise ValueError(f"incomplete output reset at launch {i}")
        peak = max(active[lo:hi])
        rise = width = None
        if not output[i]:
            status = "missing"
        elif len(output[i]) != 1 or output[i][0][2] != bit:
            status = "extra" if len(output[i]) > 1 else "polarity"
        else:
            t, width, _ = output[i][0]
            rise = round(t-root, 3)
            status = "pass" if peak >= .9*VDD else "runt"
        f = fw = phase = None
        if case.fast != "off":
            f = fast["rise_ps"][i]
            fw = widths(fast)[i]
            phase = round(f-max(a, b), 3)
            f = round(f-root, 3)
        before = band(time, signals["q8"], start, VDD)[0]
        read = band(time, signals["q8"], stop, VDD)[0]
        gf = signals.get("xg474.gf")
        rows.append(dict(case=case.name, step_ps=step, launch=i, replay_id=IDS[i],
                         word=f"0x{WORDS[i]:08x}", data=case.data, fast=case.fast,
                         advance_466_ps=case.advance_466, advance_fast_ps=case.advance_fast,
                         a_ps=round(a-root, 3), b_ps=round(b-root, 3), fast_ps=f,
                         width_a_ps=aw, width_b_ps=bw, width_fast_ps=fw,
                         skew_ps=round(b-a, 3), overlap_ps=round(min(a+aw, b+bw)-max(a, b), 3),
                         phase_ps=phase, expected=bit, peak_v=round(peak, 6),
                         quiet_v=round(max(quiet[lo:hi]), 6),
                         gf_min_v=round(min(gf[lo:hi]), 6) if gf is not None else None,
                         rise_ps=rise, width_ps=width,
                         q_before=before, q_read=read, status=status))
    return rows


def reference(data):
    for name, signals in data.items():
        case = Case("connected_"+name, name, name)
        yield from measure(case, 5, signals["time_ps"], signals)


def validate_inputs(rows, baseline):
    """Verify the rails actually seen by ngspice, including the inactive polarity."""
    for row in rows:
        i = row["launch"]
        src = baseline[row["data"]][i]
        for label, advance in (("a", 0), ("b", row["advance_466_ps"]),
                               ("fast", row["advance_fast_ps"])):
            if label == "fast":
                if row["fast"] == "off":
                    continue
                src = baseline[row["fast"]][i]
            if (abs(row[label+"_ps"] - src[label+"_ps"] + advance) > .01 or
                    abs(row["width_"+label+"_ps"] - src["width_"+label+"_ps"]) > .01):
                raise ValueError(f"{row['case']} launch {i} changed {label} waveform")


def compare(coarse, fine):
    """Report classification changes separately from analog differences."""
    if len(coarse) != len(fine):
        raise ValueError("different launch counts")
    changes = []
    diff = {k:[] for k in ("peak_v", "rise_ps", "width_ps")}
    for a, b in zip(coarse, fine, strict=True):
        if a["launch"] != b["launch"]:
            raise ValueError("misaligned launch")
        if any(a[k] != b[k] for k in ("status", "q_read")):
            changes.append(a["launch"])
        for k in diff:
            if a[k] is not None and b[k] is not None:
                diff[k].append(abs(a[k]-b[k]))
    return dict(changed_launches=changes,
                max_abs={k:round(max(v), 6) if v else None for k, v in diff.items()})


def stage(folder):
    run.stage(folder, "tt")
    for lib in ("cells/dual.spice", "io/io.spice"):
        path = run.SURF / lib
        (folder / path.name).write_bytes(path.read_bytes())
    files = {lib:digest(folder / lib) for lib in LIBS}
    if files != json.loads(MANIFEST.read_text())["includes_sha256"]:
        raise ValueError("staged cells differ from the connected run")
    return files


def trial(folder, case, step, data, files, simulate):
    tag = f"{case.name}_{step:g}ps"
    dest = folder / tag
    text = deck(data, case, step)
    path = dest / "run.sp"
    if simulate and not dest.exists():
        dest.mkdir()
        for lib in LIBS:
            (dest / lib).hardlink_to(folder / lib)
        path.write_text(text)
        print(f"Running {tag}", flush=True)
        run.simulate(dest)
    if path.read_text() != text or any(digest(dest / lib) != files[lib] for lib in LIBS):
        raise ValueError(f"wrong deck or models under {dest}")
    log = (dest / "run.log").read_text()
    version = re.search(r"(ngspice-\S+) done", log)
    if not version or any(x in log.lower() for x in ("error", "warning", "aborted")):
        raise ValueError(f"check {dest / 'run.log'}")
    raw = dest / "trace.raw"
    time, signals = read_raw(raw, STOP)
    rows = measure(case, step, time, signals)
    info = dict(ngspice=version[1], deck_sha256=digest(path),
                payload_sha256=payload_sha256(raw), samples=len(time))
    return rows, info


def archive(folder, simulate):
    data = sources()
    files = stage(folder) if simulate else {lib:digest(folder / lib) for lib in LIBS}
    if files != json.loads(MANIFEST.read_text())["includes_sha256"]:
        raise ValueError("wrong models in the build")
    rows = list(reference(data))
    baseline = {name:[r for r in rows if r["data"] == name] for name in PAIRS}
    result = dict(source_sha256=digest(MANIFEST), runs={}, controls={}, convergence={})
    for case in cases():
        control = case.data == case.fast and not (case.advance_466 or case.advance_fast)
        steps = (5, 2.5, 1.25) if control else (2.5, 1.25)
        trials = {}
        for step in steps:
            run_rows, info = trial(folder, case, step, data, files, simulate)
            validate_inputs(run_rows, baseline)
            trials[step] = run_rows
            rows.extend(run_rows)
            result["runs"][f"{case.name}_{step:g}ps"] = info
        if control:
            result["controls"][case.name] = {
                str(step):compare(baseline[case.data], trial_rows)
                for step, trial_rows in trials.items()}
        result["convergence"][case.name] = compare(trials[2.5], trials[1.25])
    csv_bytes = table(rows)
    result["events_sha256"] = sha256(csv_bytes).hexdigest()
    (HERE / "events.csv").write_bytes(csv_bytes)
    (HERE / "results.json").write_text(json.dumps(result, indent=2)+"\n")
    print(len(result["runs"]), "transients,", len(rows), "launches including connected controls")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-sources", action="store_true", help="verify the archived witnesses")
    mode.add_argument("--run", action="store_true", help="run the sweep in a fresh lab build")
    mode.add_argument("--recheck", type=Path, help="recompute tables from an existing sweep")
    args = parser.parse_args()
    if args.check_sources:
        raw, manifest = extract()
        if manifest != json.loads(MANIFEST.read_text()) or raw != gzip.decompress(SOURCE.read_bytes()):
            raise SystemExit("witness mismatch")
        print("Both connected witnesses match the saved samples")
    elif args.run:
        folder = Path(tempfile.mkdtemp(dir=LAB/"build", prefix="dispersion-xor-"))
        print(folder, flush=True)
        archive(folder, True)
    else:
        archive(args.recheck, False)
