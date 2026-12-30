"""Render the verified link traces into a self-contained HTML inspector."""

import json
import sys

from evidence import FEC, overlap, verify
from schedule import HERE, results
sys.path.insert(0, str(HERE.parent))
from local_page import publish


def render():
    schedules = results()
    report = json.loads((HERE/"schedule.json").read_text())
    if report != schedules:
        raise ValueError("stale FEC schedule")
    timed, probes = overlap()
    data = dict(groups=verify(), key_ps=schedules["mapped_key"]["period_ps"],
                timed=timed, probes=probes, candidate=schedules["conventional_projection"])
    for key, top in (("banked", "fec_link"), ("striped", "fec_link_striped")):
        resource = json.loads((FEC/"rx/resources"/(top+".json")).read_text())["wave"]["cells"]
        data[key] = {name: resource[name] for name in ("flops", "logic_cells", "memory_bits")}
    template = (HERE/"viewer.html").read_text()
    return template.replace("LINK_DATA", json.dumps(data, separators=(",", ":")).replace("<", "\\u003c"))


if __name__ == "__main__":
    path = HERE.parents[1] / "build/fec.html"
    publish(path, render())
    print(path)
