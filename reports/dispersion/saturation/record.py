"""Save the reduced timing tables from one completed csa1 sweep."""

import argparse
import csv
import gzip
import json
from pathlib import Path

import sweep


def record(work):
    manifest = json.loads((work / "manifest.json").read_text())
    if manifest["points"] != len(sweep.grid()):
        raise ValueError("Unexpected sweep grid")
    for path in (sweep.HERE / "sweep.py", sweep.HERE / "sweep.tcl"):
        if sweep.screen.digest(path) != manifest["sha256"][path.name]:
            raise ValueError(f"Changed sweep script {path}")
    with (work / "sweep.csv").open() as stream:
        rows = [{k: v for k, v in row.items() if not k.endswith("_path")}
                for row in csv.DictReader(stream)]
    if [sweep.setting(row) for row in rows] != sweep.grid():
        raise ValueError("Missing or reordered settings")
    sweep.save(sweep.HERE / "sweep.csv", rows)
    paths = (work / "paths.csv").read_bytes()
    (sweep.HERE / "paths.csv.gz").write_bytes(gzip.compress(paths, mtime=0))
    for name in ("wires.csv", "checks.tsv"):
        (sweep.HERE / name).write_bytes((work / name).read_bytes())
    tables = ("sweep.csv", "paths.csv.gz", "wires.csv", "checks.tsv")
    manifest["outputs"] = {name: sweep.screen.digest(sweep.HERE / name) for name in tables}
    sweep.screen.dump(sweep.HERE / "manifest.json", manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="completed dispersion-saturation-* build")
    record(parser.parse_args().work)
