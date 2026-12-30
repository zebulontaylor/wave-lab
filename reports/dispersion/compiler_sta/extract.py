"""Archive the existing routed pipeline maps and timing checks without rerunning STA."""

import gzip
import json
import sys

from analyze import KERNEL, PARETO, SNAPSHOT, TOP, build, inventory, read

sys.path.insert(0, str(PARETO / "pipeline"))
import stages
import screen


def snapshot():
    reports = read(PARETO / "pipeline/stages.json")
    trials = stages.TRIALS
    template = trials / "compact1" / KERNEL
    kernel = read(template / "mapped.json")["modules"][KERNEL]
    layouts = {}
    for name, report in reports.items():
        mapped = trials / name / TOP
        route = trials / name / "route" / TOP
        if stages.collect(name, template) != report:
            raise ValueError(f"{name} stage checks changed")
        hashes = read(PARETO / "route" / f"{name}.json")["sha256"]
        for file in ("trial.json", "routed.v", "routed.spef", "timing.json", "summary.json"):
            if screen.digest(route / file) != hashes[file]:
                raise ValueError(f"{name} changed {file}")
        tile = read(mapped / "mapped.json")["modules"][TOP]
        pins = inventory(kernel, tile, report["stage_widths"])
        timing = read(route / "timing.json")
        for corner in timing["corners"]:
            paths = route / corner["name"] / "paths.tsv"
            if screen.endpoints(paths, pins) != corner["endpoints"]:
                raise ValueError(f"{name} {corner['name']} changed endpoint checks")
        layouts[name] = dict(trial=(route / "trial.json").read_text(),
                             mapped=(mapped / "mapped.json").read_text(),
                             timing=(route / "timing.json").read_text())
    return dict(kernel=(template / "mapped.json").read_text(), layouts=layouts)


if __name__ == "__main__":
    data = snapshot()
    build(data)
    SNAPSHOT.write_bytes(gzip.compress(json.dumps(data).encode(), mtime=0))
