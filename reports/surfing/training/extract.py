"""Turn raw SKY130 tile transients into output phase sweeps at half supply."""

import argparse
from bisect import bisect_left
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import struct

if __package__:
    from .search import PHASES, STEPS, uncertainty
else:
    from search import PHASES, STEPS, uncertainty

HERE = Path(__file__).resolve().parent
PHYSICAL = HERE.parents[3] / "wave-physical"
SAMPLES = HERE/"samples"


def read(path):
    return json.loads(path.read_bytes())


def flat_record(name):
    """Match a flat extraction to the same graph and distributed stimulus."""
    trial = name.split("_")[1]
    stem = "folded_flat" if trial == "tt680" else f"folded_{trial[:-3]}_flat"
    flat = read(PHYSICAL/f"surfing/rc_crosscheck/tt680/{stem}.json")
    ref = read(PHYSICAL/f"surfing/folded_rc/evidence/routed_{trial}.json")
    if (flat["annotation"]["reference_deck_sha256"] != ref["deck_sha256"] or
            flat["annotation"]["graph_sha256"] != ref["annotation"]["graph_sha256"] or
            flat["source"] != ref["source"] or flat["view"] != "flat"):
        raise ValueError("flat case does not match routed reference")
    return dict(flat, coverage=ref["coverage"], reference=ref["annotation"])


def challenge_record(name):
    """Load the eight-word folded test independently of the older carry trial."""
    folder = PHYSICAL/"surfing/rc_crosscheck"
    row = read(folder/"tt680"/(name+".json"))
    route = read(folder/"tt680/challenge_distributed.json")
    training = read(PHYSICAL/"surfing/folded_rc/evidence/routed_tt680.json")
    if (row["challenge_sha256"] != sha256((folder/"challenge.py").read_bytes()).hexdigest() or
            row["source"] != route["source"] or
            row["annotation"]["graph_sha256"] != training["annotation"]["graph_sha256"] or
            route["annotation"]["spef_sha256"] != training["annotation"]["spef_sha256"] or
            (row["view"]=="flat" and row["annotation"]["reference_deck_sha256"]!=route["deck_sha256"])):
        raise ValueError("inconsistent folded challenge")
    return dict(row,coverage=training["coverage"],reference=route["annotation"])


def outputs(path, metadata):
    """Read time, CLK and Q and hash the entire ngspice sample payload."""
    width = metadata["coverage"]["receivers"]
    size = 2+width
    digest = sha256()
    with path.open("rb") as stream:
        header = {}
        for line in stream:
            key, value = line.decode().strip().split(":", 1)
            if key == "Variables":
                break
            header[key] = value.strip()
        cols, count = int(header["No. Variables"]), int(header["No. Points"])
        if header["Flags"] != "real" or cols < size:
            raise ValueError("unexpected raw file")
        names = []
        for i in range(cols):
            line = stream.readline()
            digest.update(line)
            names.append(line.decode().split()[1])
        pins = metadata.get("pins",{}).get("q",[f"q{i}" for i in range(width)])
        if len(set(pins)) != width or len(pins) != width or len(set(names)) != len(names):
            raise ValueError("expected distinct output signals")
        index = {name:i for i,name in enumerate(names)}
        cols_out = [index["time"],index["v(clk)"],*(index[f"v({q})"] for q in pins)]
        line = stream.readline()
        if line != b"Binary:\n":
            raise ValueError("expected binary raw file")
        digest.update(line)
        rows = []
        for _ in range(count):
            raw = stream.read(8*cols)
            digest.update(raw)
            rows.append(tuple(struct.unpack_from("d",raw,i*8)[0] for i in cols_out))
        if stream.read(1) or digest.hexdigest() != metadata["samples_sha256"]:
            raise ValueError("changed sample data")
    times = [r[0]*1e12 for r in rows]
    # Power-ramp cases count only post-startup samples but hash the whole file.
    start = metadata.get("startup", {}).get("quiet_start_ps", 0)
    if (count - bisect_left(times, start) != metadata["samples"] or
            times[0] != 0 or abs(times[-1] - metadata["source"]["stop_ps"]) > .001 or
            any(not all(map(isfinite, r)) for r in rows) or
            any(not 0 < b-a <= metadata["step_ps"]+.001 for a,b in zip(times, times[1:]))):
        raise ValueError("invalid sample grid")
    return times, rows


def scan(path, record, phases=PHASES):
    times, rows = outputs(path, record)
    src = record["source"]
    threshold = .5 * record["supply_v"]
    digits = (record["coverage"]["receivers"]+3)//4

    def sample(t):
        i = bisect_left(times, t)
        if i == len(times):
            return None
        ratio = (t-times[i-1]) / (times[i]-times[i-1])
        bus = sum((a+(b-a)*ratio >= threshold) << j
                  for j, (a,b) in enumerate(zip(rows[i-1][2:], rows[i][2:], strict=True)))
        return f"{bus:0{digits}x}"

    def sweep(sign):
        readings = []
        for k in phases:
            phase = k/STEPS*src["period_ps"]
            shift = sign * uncertainty(phase)
            burst = [sample(src["rise_ps"] + i*src["period_ps"] + phase + shift)
                     for i in range(len(src["words"]))]
            readings.append(burst if None not in burst else None)
        return readings
    result = dict(samples_sha256=record["samples_sha256"], deck_sha256=record["deck_sha256"],
                  source=src, q=sweep(0), early=sweep(-1), late=sweep(1))
    if path.parent.name=="challenge_distributed":
        # The flat-comparison report hashes generated cells and models.
        # Also bind the shared devices file used by the distributed run.
        result["and_sha256"] = sha256((path.parent/"and.spice").read_bytes()).hexdigest()
    if path.parent.name.endswith(("_extremes", "_neighbor")):
        # The transfer reports retain the deck and observation hashes, but
        # leave the corner and extracted hardware metadata in scratch.
        result["circuit"] = {k:record[k] for k in ("annotation","coverage","corner","data_offset_ps",
                                                  "ramp_ps","supply_v","temperature_c","includes_sha256")}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument("--save", action="store_true", help="write phase sweeps instead of checking")
    args = parser.parse_args()
    for folder in args.folders:
        metadata = folder/"summary.json" if (folder/"summary.json").exists() else folder/"results.json"
        if folder.name.startswith("challenge_"):
            report = challenge_record(folder.name)
        elif folder.name.endswith("_flat"):
            report = flat_record(folder.name)
        else:
            report = read(metadata)
        sweep = scan(folder/"trace.raw", report)
        saved = SAMPLES/(folder.name+".json")
        if args.save:
            SAMPLES.mkdir(exist_ok=True)
            saved.write_text(json.dumps(sweep, separators=(",",":"))+"\n")
        if read(saved) != sweep:
            raise SystemExit(f"mismatch in {saved}")
        print(folder.name, sum(q is not None for q in sweep['q']), "phase codes")
