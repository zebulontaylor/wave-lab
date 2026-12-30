"""Test two registered boundaries in the directed SKY130 dot product."""

import argparse
from collections import Counter
from dataclasses import dataclass
from functools import partial
import gzip
import json
from math import isfinite
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dot"))
import bench as dot
import analyze

MODES = ("off", "full", "logic")
LEVELS = dot.run.grouped_levels(dot.GRAPH)
ROOTS = dot.Case("full").roots
READ = 4 * dot.PERIOD


@dataclass(frozen=True)
class Case:
    mode: str
    cuts: tuple = (5, 10)
    phases: tuple = (1250, 2500)
    step: float = 5
    tx_drive: float = 2.4
    skew: tuple | None = None
    cut = True  # Include the HD flop models when staging the dot deck.

    def __post_init__(self):
        a, b = self.cuts
        first, second = self.phases
        if self.mode not in MODES or not 0 < a < b < len(LEVELS) - 1:
            raise ValueError("choose two increasing internal levels and a valid FAST mode")
        if not 0 < first < second < READ:
            raise ValueError("capture phases must increase between launch and the 4T read")
        if not isfinite(self.step) or self.step <= 0:
            raise ValueError("step must be positive and finite")
        if not isfinite(self.tx_drive) or self.tx_drive <= 0:
            raise ValueError("TX drive must be positive and finite")
        if self.skew:
            i, j, delay = self.skew
            if i == j or not any(i in LEVELS[c] and j in LEVELS[c] for c in self.cuts):
                raise ValueError("skew needs two distinct gate IDs in one bank")
            if not 0 < delay < dot.PERIOD / 2:
                raise ValueError("skew delay must be between zero and half a period")

    @property
    def tag(self):
        tag = "_".join(map(str, (self.mode, *self.cuts, *self.phases, f"{self.step:g}ps")))
        if self.tx_drive != 2.4:
            tag += f"_tx{self.tx_drive:g}"
        if self.skew:
            i, j, delay = self.skew
            tag += f"_skew{i}_{j}_{delay}"
        return tag


def skew_tree(case, phase, short, wn):
    """Launch two bits from a later ideal clock with its own loaded pulse shaper."""
    i, j, delay = case.skew
    clocks = [r + phase + dot.LEAD + delay for r in ROOTS]
    source = dot.sweep.source("skewclk", "skewclk 0", clocks, dot.PERIOD / 2)
    replica = dot.tapered(3, root="skewclk", prefix="skew_", short=short, wn=wn)
    tree, _ = dot.distribute("skew_0", "skewtx_", [f"cmd{i}", f"cmd{j}"], 64, tx=True)
    return source + replica + tree + "\n".join([
        "Cskew1load skew_1 0 17f", "Cskew2load skew_2 0 17f",
        f"Cdummy{i} dummy{i} 0 6f", f"Cdummy{j} dummy{j} 0 6f",
        ".save v(skewclk) v(skew_0)", ""])


def spines(depth, prefix, short, wn, case):
    """Each segment needs tap zero for its TX and one tap per logic level."""
    lines = []
    for k, (start, end) in enumerate(zip((0, *case.cuts), (*case.cuts, depth - 1), strict=True)):
        local = f"b{k}_"
        root = f"restart{k}" if k else "clk"
        chain = dot.tapered(end - start + 1, root=root, prefix=local, short=short, wn=wn)
        # Keep the original global tap names for the gate trees built by run.design.
        for j in range(1, end - start + 1):
            chain = re.sub(rf"\b{local}{j}\b", f"{prefix}{start+j}", chain)
        bank = LEVELS[start]
        if k and len(bank) > 32 and case.tx_drive != 2.4:
            original = f"X{local}0 {root} {local}neg1 {local}0 vdd surf_tap wn=2.4"
            if chain.count(original) != 1:
                raise ValueError(f"unexpected TX shaper at {local}0")
            chain = chain.replace(original, original.removesuffix("2.4") + f"{case.tx_drive:g}")
        lines.append(chain)
        if k:
            delayed = case.skew[:2] if case.skew and case.skew[0] in bank else ()
            if delayed:
                lines.append(skew_tree(case, case.phases[k-1], short, wn))
            # Each 64-slot tree drives at most 32 TX pins. Balance the two halves.
            groups = (bank,) if len(bank) <= 32 else (bank[::2], bank[1::2])
            for branch, group in enumerate(groups):
                outputs = [f"dummy{i}" if i in delayed else f"cmd{i}" for i in group]
                tree, _ = dot.distribute(f"{local}0", f"rtx{k}_{branch}_", outputs, 64, tx=True)
                lines.append(tree)
    return "".join(lines)


def registers(case):
    lines = ['.include "hd.spice"', ".save v(clear)"]
    for k, (level, phase) in enumerate(zip(case.cuts, case.phases, strict=True), 1):
        for pin, delay in ((f"mid{k}", phase), (f"restart{k}", phase + dot.LEAD)):
            lines.append(dot.sweep.source(pin, f"{pin} 0", [r + delay for r in ROOTS], dot.PERIOD/2))
        lines.append(f".save v(mid{k}) v(restart{k}) v(b{k}_0)")
        for i in LEVELS[level]:
            lines.extend([f"Xread{i} t{i} n{i} clear md{i} vdd surf_rx",
                          f"Cmd{i} md{i} 0 6f",
                          f"Xff{i} mid{k} md{i} 0 0 vdd vdd mq{i} dfxtp_1",
                          f"Cmq{i} mq{i} 0 1f",
                          f"Xput{i} mq{i} cmd{i} rt{i} rn{i} vdd surf_tx",
                          f"Crt{i} rt{i} 0 1f", f"Crn{i} rn{i} 0 1f",
                          f".save v(md{i}) v(mq{i}) v(cmd{i}) v(rt{i}) v(rn{i})"])
    return lines


def design(case):
    d = dot.run.design("dot4", words=list(dot.WORDS), period=dot.PERIOD, rise=dot.RISE,
                       step=case.step, stop=ROOTS[-1] + READ + 400, wn=1.15,
                       spine_builder=partial(spines, case=case))
    mask = dot.Case(case.mode)
    bank = {i for level in case.cuts for i in LEVELS[level]}
    lines = []
    for line in d["deck"].splitlines():
        key = line.partition(" ")[0]
        if key.startswith("Xg"):
            i = int(key[2:])
            node = analyze.NODES[i]
            pins = line.split()
            if pins[-5] != f"f{i}":
                raise ValueError(f"unexpected FAST pin on {key}")
            if not mask.active(node):
                pins[-5] = "0"
                lines.append(f"Cpadf{i} f{i} 0 3f")
            if node["level"] - 1 in case.cuts:
                if not set(node["args"]) <= bank:
                    raise ValueError(f"bypass at {key}")
                pins[1:-5] = ["r" + pin for pin in pins[1:-5]]
            line = " ".join(pins)
        elif re.fullmatch(r"Cwire[tn]\d+", key) and int(key[6:]) in bank:
            line = line.removesuffix("1f") + "3f"
        elif line == ".control":
            lines.extend(registers(case))
        lines.append(line)
    d["deck"] = "\n".join(lines) + "\n"
    return d


def screen_bank(k, level, phase, time, signals, traces, rows, truth):
    """Express arrivals in the single-cut checker's clock coordinates."""
    shift = phase - dot.CAPTURE
    bank = SimpleNamespace(bank=LEVELS[level], roots=[r + shift for r in ROOTS])
    aliases = dict(signals, mid=signals[f"mid{k}"])
    edges = dict(traces, mid=traces[f"mid{k}"], restart=traces[f"restart{k}"])
    arrivals = [dict(r, arrival_ps=r["arrival_ps"] - shift if r["arrival_ps"] is not None else None)
                for r in rows if r["level"] == level and r["kind"] == "gate"]
    result = analyze.screen_cut(bank, time, aliases, edges, arrivals, truth)
    return dict(level=level, bits=len(bank.bank), phase_ps=phase, **result)


def joins(rows, cuts):
    """Give the single-cut join checker one segment and its source rails at a time."""
    for start, end in zip((0, *cuts), (*cuts, len(LEVELS)-1), strict=True):
        segment = [r for r in rows if (start < r["level"] <= end and r["kind"] == "gate")
                   or (r["level"] == start and r["kind"] in ("input", "relaunch"))]
        yield from analyze.joins(segment)


def timing_records(case, pins, signals, traces, vdd):
    """Record weak commands when the crossing counts still identify each launch."""
    groups = []
    for level, names in enumerate(pins["leaves"]):
        groups.append((level, "gate" if level else "input", [pins["taps"][level], *names]))
    for k, level in enumerate(case.cuts, 1):
        names = [f"b{k}_0", *(f"cmd{i}" for i in LEVELS[level])]
        if case.skew and case.skew[0] in LEVELS[level]:
            names.append("skew_0")
        groups.append((level, "relaunch", names))
    for level, kind, names in groups:
        for pin in names:
            trace = traces[pin]
            widths = analyze.widths(trace)
            if (len(widths) != len(ROOTS) or min(widths) <= 0 or
                    max(signals[pin][0], signals[pin][-1]) > .1*vdd):
                raise ValueError(f"malformed timing pulses at {pin}")
            peaks = trace["peak_v"]
            yield dict(case=case.tag, level=level, kind=kind, pin=pin, pulses=len(widths),
                       weak=sum(v < .9*vdd for v in peaks), min_v=min(peaks), max_v=max(peaks),
                       min_width_ps=min(widths), max_width_ps=max(widths))


def measure(case, d, time, signals, *, timing=None):
    vdd = d["supply_v"]
    pins = d["pins"]
    traces = {n: analyze.edges(time, v, vdd/2) for n, v in signals.items()}
    if traces["clk"]["rise_ps"] != ROOTS or analyze.widths(traces["clk"]) != [dot.PERIOD/2]*len(ROOTS):
        raise ValueError("wrong root schedule")
    if signals["clear"][0] < .9*vdd or traces["clear"]["fall_ps"] != [115] or traces["clear"]["rise_ps"]:
        raise ValueError("wrong receiver clear")
    if any(signals[q][0] > .1*vdd for q in pins["q"]):
        raise ValueError("terminal SR did not start low")
    if case.skew:
        i, _, delay = case.skew
        k = next(k for k, cut in enumerate(case.cuts) if i in LEVELS[cut])
        clocks = [r + case.phases[k] + dot.LEAD + delay for r in ROOTS]
        if traces["skewclk"]["rise_ps"] != clocks or analyze.widths(traces["skewclk"]) != [dot.PERIOD/2]*len(ROOTS):
            raise ValueError("wrong skew clock schedule")
    records = list(timing_records(case, pins, signals, traces, vdd))
    weak = [r for r in records if r["weak"]]
    if timing is None and weak:
        raise ValueError(f"malformed timing pulses at {weak[0]['pin']}")
    if timing is not None:
        timing.extend(records)
    truth = [analyze.expected(dot.GRAPH, w) for w in dot.WORDS]
    rows = []
    for level, ids in enumerate(LEVELS):
        for i in ids:
            kind = "gate" if level else "input"
            rows.extend(analyze.classify(time, signals, traces, dot.run.rail(i),
                                         traces[f"f{i}"]["rise_ps"], ROOTS, i, level, kind, case.tag, truth))
        if level in case.cuts:
            for i in ids:
                rows.extend(analyze.classify(time, signals, traces, (f"rt{i}", f"rn{i}"),
                                             traces[f"cmd{i}"]["rise_ps"], ROOTS, i, level,
                                             "relaunch", case.tag, truth))
    banks = [screen_bank(k, level, phase, time, signals, traces, rows, truth)
             for k, (level, phase) in enumerate(zip(case.cuts, case.phases, strict=True), 1)]
    answers = [dot.run.graph.reference("dot4", w) for w in dot.WORDS]
    reads = [r + READ for r in ROOTS]
    stored = []
    for t in reads:
        bits = [analyze.band(time, signals[q], t, vdd)[0] for q in pins["q"]]
        stored.append(None if None in bits else sum(bit << i for i, bit in enumerate(bits)))
    failures = [r for r in rows if r["status"] != "pass"]
    errors = [j for j, (a, b) in enumerate(zip(stored, answers, strict=True)) if a != b]
    result = dict(mode=case.mode, corner=d["corner"], supply_v=vdd, step_ps=case.step,
                  period_ps=dot.PERIOD, read_ps=READ, checked_events=len(rows),
                  restart_delay_ps=dot.LEAD, tx_drive_um=case.tx_drive, skew=case.skew,
                  inputs=dot.WORDS, answers=answers, stored=stored,
                  assisted=sum(dot.Case(case.mode).active(g) for g in dot.GRAPH["nodes"]),
                  banks=banks, read_errors=errors, failures=dict(Counter(r["status"] for r in failures)),
                  first_bad_level=failures[0]["level"] if failures else None,
                  first_bad_event=failures[0] if failures else None, storage_error=None)
    result["weak_timing_pulses"] = sum(r["weak"] for r in weak)
    result["first_weak_timing"] = weak[0] if weak else None
    if not failures and not errors:
        try:
            windows = analyze.check_q(time, signals, traces, pins, answers, reads, vdd)
            left, right = zip(*[(w["stable_ps"][0]-r, w["stable_ps"][1]-r)
                                for w, r in zip(windows, ROOTS, strict=True)])
            result["read_window_ps"] = [analyze.fmt(max(left)), analyze.fmt(min(right[:-1]))]
            result["last_observed_until_ps"] = analyze.fmt(right[-1])
        except analyze.Reject as err:
            result["storage_error"] = err.failure
    result["passed"] = not (weak or failures or errors or result["storage_error"] or
                            any(b["errors"] for b in banks))
    return rows, result


def execute(case, folder):
    dest = folder / case.tag
    d = design(case)
    if dest.exists():
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            dot.stage(case, d, Path(tmp))
            if dot.inputs(dest) != dot.inputs(Path(tmp)):
                raise ValueError(f"different inputs under {dest}")
    else:
        dot.stage(case, d, dest)
    raw = dest / "trace.raw"
    log = dest / "run.log"
    if not (raw.exists() and log.exists() and log.read_text().strip().endswith(" done")):
        print(f"Running {dest}", flush=True)
        dot.run.simulate(dest)
    text = log.read_text()
    if any(key in text.lower() for key in ("error", "warning", "aborted")):
        raise ValueError(f"ngspice diagnostic in {log}")
    time, signals = dot.read_raw(raw, d["source"]["stop_ps"])
    try:
        rows, result = measure(case, d, time, signals)
    except ValueError as err:
        result = dict(passed=False, validation_error=str(err))
    else:
        levels = list(analyze.profiles(rows))
        invalid = {b["level"] for b in result["banks"] if b["errors"]}
        valid = True
        for level in levels:
            if level["kind"] == "relaunch" and level["level"] in invalid:
                valid = False
            level["banks_ok"] = valid
        (dest / "levels.csv").write_bytes(analyze.table(levels))
        (dest / "joins.csv").write_bytes(analyze.table(list(joins(rows, case.cuts))))
        (dest / "pulses.csv.gz").write_bytes(gzip.compress(analyze.table(rows), mtime=0))
    result.update(input_sha256=dot.inputs(dest), samples_sha256=analyze.payload_sha256(raw),
                  samples=len(time), ngspice=re.search(r"(ngspice-\S+) done", text)[1])
    (dest / "results.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(case.tag, "PASS" if result["passed"] else "FAIL", result.get("validation_error", ""),
          result.get("failures"), result.get("stored"),
          [b["errors"] for b in result.get("banks", [])], flush=True)
    return result["passed"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("modes", nargs="+", choices=MODES)
    p.add_argument("--cuts", type=int, nargs=2, default=(5, 10))
    p.add_argument("--phases", type=int, nargs=2, default=(1250, 2500))
    p.add_argument("--step", type=float, default=5)
    p.add_argument("--tx-drive", type=float, default=2.4,
                   help="tap output inverter NMOS width in µm for banks with more than 32 TX pins")
    p.add_argument("--skew", type=int, nargs=3, metavar=("GATE", "GATE", "PS"),
                   help="delay two TX commands in one bank using a separate ideal restart clock")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    try:
        cases = [Case(mode, tuple(args.cuts), tuple(args.phases), args.step,
                      args.tx_drive, tuple(args.skew) if args.skew else None) for mode in args.modes]
    except ValueError as err:
        p.error(str(err))
    build = dot.LAB / "build"
    build.mkdir(exist_ok=True)
    folder = args.out or Path(tempfile.mkdtemp(dir=build, prefix="dispersion-banks-"))
    folder.mkdir(parents=True, exist_ok=True)
    print(folder, flush=True)
    passed = [execute(case, folder) for case in cases]
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
