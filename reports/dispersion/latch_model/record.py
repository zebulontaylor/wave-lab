"""Extract 3444 ps routed delays and latch D offsets from the matched gate builds."""

import gzip
from hashlib import sha256
import json
import re
import sys

from predict import BASE, DESIGNS, HERE, WORDS, analyze, encode, references, require

PHYSICAL = HERE.parents[3] / "wave-physical"
sys.path.insert(0, str(PHYSICAL / "csa_explore/gates"))
import midpoints


def delays(sdf, info, case):
    wires = midpoints.delays(sdf)
    pins = []
    for bit, (inst, capture) in enumerate(zip(info["middles"], info["captures"], strict=True)):
        clock = midpoints.clock(info["storage"], bit)
        rise, fall = midpoints.insertion(wires, inst + "/" + clock)
        receiver, _ = midpoints.insertion(wires, capture + "/CLK")
        middle = case["midpoints"][inst + "/D"]
        require((rise, fall) == (middle["rise_insertion_fs"], middle["fall_insertion_fs"])
                and receiver == case["clocks_fs"][capture], f"{inst}: unexpected clock insertion")
        output, wire_rise, wire_fall = wires[capture + "/D"]
        require(output == inst + "/Q", f"{inst}: expected direct wire")
        cell, = [s for s in sdf.split("\n (CELL\n") if f"(INSTANCE {inst})" in s]
        arcs = {}
        for src in (clock, "D") if clock == "GATE" else (clock,):
            # Index by the new logic value, so falling delay comes first.
            (r, f), = re.findall(rf"\(IOPATH (?:\((?:pos|neg)edge )?{src}\)? Q"
                                 + midpoints.launch.TRIPLET * 2, cell)
            arcs[src] = [int(t.replace(".", "")) for t in (f, r)]
        pins.append(dict(clock=clock, rise_fs=rise, fall_fs=fall, capture_rise_fs=receiver,
                         arcs_fs=arcs, wire_fs=[wire_fall, wire_rise]))
    return pins


def offsets(probe, info, case):
    """Partition the D toggles by consecutive latch closing edges."""
    if info["storage"] != "latch":
        return {}
    step = BASE * 1000
    index = {name + "/D": str(i) for i, name in enumerate(info["middles"]) if i >= 4}
    groups = {bit: [[] for _ in range(WORDS)] for bit in index.values()}
    with probe.open() as lines:
        for line in lines:
            _, time, pin, _ = line.split()
            if pin not in index:
                continue
            first = case["midpoints"][pin]["first_capture_fs"]
            launch = (int(time) - first) // step + 1
            if 0 < launch < WORDS:
                groups[index[pin]][launch].append(int(time) - analyze.FIRST_FS - launch * step)
    return groups


def record():
    cases = references()
    data, designs = {}, {}
    for name in DESIGNS:
        case = cases[name]
        gate = PHYSICAL / "build/gate" / case["gate"]
        probe = PHYSICAL / "build/vcs" / case["run"] / f"tt_{BASE}_probe.log"
        info = json.loads((gate / "manifest.json").read_text())
        sdf = (gate / "tt.sdf").read_bytes()
        sdf_hash = sha256(sdf).hexdigest()
        probe_hash = sha256(probe.read_bytes()).hexdigest()
        require(sdf_hash == case["report"]["annotation"]["sdf_sha256"] and
                probe_hash == case["log_sha256"][probe.name], f"{name}: changed inputs")
        data[name] = offsets(probe, info, case)
        designs[name] = dict(run=case["run"], sdf_sha256=sdf_hash, probe_sha256=probe_hash,
                             pins=delays(sdf.decode(), info, case))
    raw = gzip.compress(encode(data), mtime=0)
    manifest = dict(middle_d_sha256=sha256(raw).hexdigest(), designs=designs)
    (HERE / "sources.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (HERE / "middle_d.json.gz").write_bytes(raw)


if __name__ == "__main__":
    record()
