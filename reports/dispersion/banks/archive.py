"""Reduce completed two-bank traces, including failures, without rerunning SPICE."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from banks import bench

dot, analyze = bench.dot, bench.analyze
DEFAULT = [bench.Case(mode) for mode in bench.MODES]
STRONG = [bench.Case(mode, phases=(1170, 2550), tx_drive=4.8) for mode in bench.MODES]
STRONG.append(bench.Case("off", phases=(1170, 2550), tx_drive=4.8, skew=(419, 420, 40)))


def extract(case, folder):
    path = folder / case.tag
    d = bench.design(case)
    if (path / "run.sp").read_text() != d["deck"]:
        raise ValueError(f"deck mismatch in {path}")
    log = (path / "run.log").read_text()
    if not log.strip().endswith(" done") or any(w in log.lower() for w in ("error", "warning", "aborted")):
        raise ValueError(f"bad ngspice log in {path}")
    hashes = dot.inputs(path)
    raw = path / "trace.raw"
    time, signals = dot.read_raw(raw, d["source"]["stop_ps"])
    checksum = analyze.payload_sha256(raw)
    original = json.loads((path / "results.json").read_text())
    if original["input_sha256"] != hashes or original["samples_sha256"] != checksum:
        raise ValueError(f"changed inputs or waveform in {path}")
    timing = []
    rows, result = bench.measure(case, d, time, signals, timing=timing)
    if original["passed"] != result["passed"]:
        raise ValueError(f"recheck changed the verdict in {path}")
    result.update(deck_sha256=hashes.pop("run.sp"), includes_sha256=hashes,
                  samples_sha256=checksum, samples=len(time),
                  ngspice=re.search(r"(ngspice-\S+) done", log)[1])
    for key in ("period_ps", "corner", "supply_v", "inputs", "answers"):
        del result[key]
    return rows, timing, result


def levels(rows, timing, result):
    """Stop publishing dispersion once any required signal or bank fails."""
    bad_banks = {b["level"] for b in result["banks"] if b["errors"]}
    valid = True
    for level in analyze.profiles(rows):
        depth, kind = level["level"], level["kind"]
        weak = sum(r["weak"] for r in timing if (r["level"], r["kind"]) == (depth, kind))
        bank_ok = kind != "relaunch" or depth not in bad_banks
        valid = valid and level["complete"] and not weak and bank_ok
        level.update(weak_timing=weak, bank_ok=bank_ok, complete=valid)
        if not valid:
            for key in level:
                if key.endswith("_ps"):
                    level[key] = None
        yield level


def summary(case, result, timing, xor):
    a, b = result["banks"]
    out = dict(case=case.tag, passed=result["passed"], assisted=result["assisted"],
               weak_timing=result["weak_timing_pulses"], bad_rails=sum(result["failures"].values()),
               first_weak_level=result["first_weak_timing"]["level"] if result["first_weak_timing"] else None,
               first_bad_rail_level=result["first_bad_level"], bad_reads=len(result["read_errors"]),
               min_xor_overlap_ps=min((r["overlap_ps"] for r in xor if r["inputs_ok"]), default=None))
    for k, bank in enumerate((a, b), 1):
        commands = [r for r in timing if r["level"] == bank["level"] and r["pin"].startswith("cmd")]
        out[f"cmd{k}_min_v"] = min(r["min_v"] for r in commands)
        for key in ("setup", "hold", "tx_lead", "tx_trail"):
            out[f"bank{k}_{key}_ps"] = bank["slack_ps"][key]
    return out


def archive(sources, dest):
    info = dict(period_ps=dot.PERIOD, supply_v=analyze.VDD, corner="tt", inputs=dot.WORDS,
                answers=[dot.run.graph.reference("dot4", w) for w in dot.WORDS], runs={})
    pulses, timing, profiles, xor, summary_rows = [], [], [], [], []
    for folder, case in sources:
        rows, commands, result = extract(case, folder)
        info["runs"][case.tag] = result
        joins = [r for r in bench.joins(rows, case.cuts) if r["gate"] == 474 or r["output"] != "pass"]
        summary_rows.append(summary(case, result, commands, [r for r in joins if r["gate"] == 474]))
        profiles.extend(levels(rows, commands, result))
        pulses.extend(rows)
        timing.extend(commands)
        xor.extend(joins)
        print(case.tag, result["passed"], result["weak_timing_pulses"], result["failures"],
              result["read_errors"], flush=True)
    dest.mkdir(parents=True, exist_ok=True)
    for fn, rows in (("summary.csv", summary_rows), ("levels.csv", profiles), ("xor.csv", xor),
                     ("timing.csv", timing)):
        (dest / fn).write_bytes(analyze.table(rows))
    raw = analyze.table(pulses)
    info["pulse_table_sha256"] = sha256(raw).hexdigest()
    (dest / "pulses.csv.gz").write_bytes(gzip.compress(raw, mtime=0))
    (dest / "results.json").write_text(json.dumps(info, indent=2, allow_nan=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cases", nargs="+", choices=bench.MODES, default=bench.MODES)
    parser.add_argument("--strengthened", type=Path, help="add the three stronger taps and skewed control")
    args = parser.parse_args()
    sources = [(args.raw, case) for case in DEFAULT if case.mode in args.cases]
    if args.strengthened:
        sources.extend((args.strengthened, case) for case in STRONG if case.mode in args.cases)
    archive(sources, args.out)


if __name__ == "__main__":
    main()
