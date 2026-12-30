"""Archive TT pin queries and routed netlists, checking them against the trial reports."""

import argparse
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile

from analyze import HERE, LAB, PHYSICAL, REPORTS, SNAPSHOT, TT, analyze, require

SCRIPTS = PHYSICAL / "scripts"
sys.path.insert(0, str(SCRIPTS))
import screen


def collect(design, trials, work=None, lib=None):
    trial = trials / design
    top = json.loads(REPORTS[design].read_text())["top"]
    route = trial / "route" / top
    record = json.loads((route / "trial.json").read_text())
    hashes = record["sha256"]
    for name in ("routed.v", "routed.spef", "timing.json", "equivalence.json"):
        require(screen.digest(route / name) == hashes[name], f"{design} changed {name}")
    proof = json.loads((route / "equivalence.json").read_text())
    require(proof["equivalent"] and proof["routed"] and proof["edited_sha256"] == hashes["routed.v"]
            and proof["base_sha256"] == hashes["mapped.v"], f"{design} unproved route")
    if work is not None:
        folder = work / design
        folder.mkdir()
        require(screen.digest(lib) == hashes[lib.name], f"{design} changed TT library")
        screen.run(["sta", "-no_init", "-exit", str(SCRIPTS / "measure.tcl")], folder, "sta.log",
                   TOP=top, INTERNAL="1", LIB=str(lib), NETLIST=str(route / "routed.v"),
                   PARASITICS=str(route / "routed.spef"))
    else:
        folder = {"fw4_direct": route / TT,
                  "fw4_mid21": LAB / "build/four_wave/fw4_mid21/extracted" / TT,
                  "pipe4": LAB / "build/four_levels/pipe4"}[design]
    log = (folder / "sta.log").read_text()
    require(log.startswith(record["tools"]["sta"]) and "Warning:" not in log
            and "Error:" not in log and not (folder / "limits.rpt").stat().st_size,
            f"review {folder}/sta.log and limits.rpt")
    screen.check_annotation(folder / "parasitics.rpt")
    paths = folder / "paths.tsv"
    require(paths.read_bytes() == (route / TT / "paths.tsv").read_bytes(),
            f"{design} path report changed")
    timing = json.loads((route / "timing.json").read_text())
    corner, = [c for c in timing["corners"] if c["name"] == TT]
    expected = {row["name"].split(":")[0] for row in corner["endpoints"]}
    require(screen.endpoints(paths, expected) == corner["endpoints"],
            f"{design} endpoint timing changed")
    if "internal" in corner:
        expected = {row["name"] for row in corner["internal"]}
        require(screen.internals(folder / "internal.tsv", expected, 20) == corner["internal"],
                f"{design} internal timing changed")
    data = {name: (route / name).read_text() for name in ("routed.v", "trial.json")}
    data.update({name: (folder / name).read_text() for name in ("paths.tsv", "internal.tsv")})
    print(design, len(analyze(design, data)), "pins")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=Path, default=PHYSICAL / "build/trials")
    parser.add_argument("--sta", action="store_true", help="query all three routes with OpenSTA")
    args = parser.parse_args()
    trials = args.trials.resolve()
    if args.sta:
        lib = Path(os.environ["SKY130HD"]).resolve() / f"{screen.PREFIX}{TT}.lib"
        with tempfile.TemporaryDirectory(prefix="four-levels-") as root:
            data = {name: collect(name, trials, Path(root), lib) for name in REPORTS}
    else:
        data = {name: collect(name, trials) for name in REPORTS}
    archive = gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0)
    manifest = dict(corner=TT, sha256=sha256(archive).hexdigest(),
                    measure_tcl_sha256=screen.digest(SCRIPTS / "measure.tcl"),
                    layouts={design: {key: sha256(text.encode()).hexdigest()
                                      for key, text in files.items()} for design, files in data.items()})
    SNAPSHOT.write_bytes(archive)
    (HERE / "sources.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
