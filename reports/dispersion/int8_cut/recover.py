"""Replay the eight initial cuts from an existing ABC graph using OpenSTA once."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PHYSICAL = HERE.parents[3] / "wave-physical"
HASHES = {
    "logic.json": "604db7ce2ed64513f1f9d628ebaf8d32cce1e73989a5d7437131e88d5dc5ce98",
    "search.json": "1ed3f041cc665ceb64c9b25680b25e35207bf043a99557717dab8f79ae3e8a93",
}


def saved(name):
    raw = gzip.decompress((HERE / (name + ".gz")).read_bytes())
    if sha256(raw).hexdigest() != HASHES[name]:
        raise ValueError(f"changed {name}")
    return json.loads(raw)


def mapping(report):
    sys.path.insert(0, str(PHYSICAL))
    from surfing.single_rail import generic_frontend

    return generic_frontend.read_graph(saved("logic.json")["modules"][report["top"]])


def checked(report, netlist, cuts):
    """Reassemble the initial circuits to compare all cell names, types, pins and stages."""
    from surfing.single_rail import generic

    seeds = [r for r in report["explored"] if r["cut_sha256"] == r["cells_sha256"]]
    result = []
    for row, (label, assignment) in zip(seeds, cuts, strict=True):
        design = generic.assemble(*netlist, report["interface"], 2, assignment)
        digest = sha256(json.dumps(design["cells"], sort_keys=True).encode()).hexdigest()
        if (row["steps"] != ["abc", "2 banks", label] or row["banks"] != design["banks"]
                or row["cut_sha256"] != digest):
            raise ValueError(f"replayed cells differ for {label}")
        later = sorted(n for n in netlist[1] if assignment[n] == 1)
        result.append(dict(cut=label, cut_sha256=digest, stage1=later))
    return result


def replay(report, liberty):
    netlist = mapping(report)
    from surfing.single_rail import generic_cutgen

    if sha256(liberty.read_bytes()).hexdigest() != report["liberty_sha256"]:
        raise ValueError("TT library differs from the saved search")
    cuts = generic_cutgen.cuts(*netlist, 2, liberty=liberty, limit=report["options"]["variants"])
    return checked(report, netlist, cuts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="fresh working directory")
    parser.add_argument("--liberty", type=Path, help="defaults to the path in search.json")
    args = parser.parse_args()
    report = saved("search.json")
    args.out.mkdir(parents=True)
    tempfile.tempdir = str(args.out.resolve())
    results = replay(report, args.liberty or Path(report["liberty"]))
    out = args.out / "assignments.json"
    out.write_text(json.dumps(results, indent=2) + "\n")
    print(f"{len(results)} cuts match the original cell hashes in {out}")


if __name__ == "__main__":
    main()
