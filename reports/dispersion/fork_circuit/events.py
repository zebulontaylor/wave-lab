"""Recover threshold crossings and sampled logic at every data driver in csa1."""

from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import sys

import numpy as np

from bench import HERE, OTHER, FORK, Run, SUPPLY, digest
import vectors
import wiring


def require(condition, message):
    if not condition:
        raise ValueError(message)


def topology():
    """Keep depth in original logic gates even after adding a fork cell."""
    gates, _, _ = wiring.circuit()
    drives, depth, pending, captures = {}, {}, {}, {}
    for cell, (kind, pins) in gates.items():
        if cell.startswith("clk") or kind == "diode_2":
            continue
        if kind == "dfxtp_1":
            if pins["Q"].startswith("sum["):
                bit = int(pins["Q"][4:-1])
                captures[bit] = cell
            else:
                drives[pins["Q"]] = cell+":Q"
                depth[cell+":Q"] = 0
        else:
            out, = set(pins) & {"X","Y"}
            drives[pins[out]] = cell+":"+out
            pending[cell+":"+out] = [net for k,net in pins.items() if k!=out]
    while pending:
        prev = len(pending)
        for key,nets in list(pending.items()):
            if all(drives[n] in depth for n in nets):
                depth[key] = max(depth[drives[n]] for n in nets)+1
                del pending[key]
        require(len(pending)<prev, "cycle in the combinational graph")
    with (HERE.parent/"tree_sta/levels.csv").open() as f:
        counts = {int(r["depth"]):int(r["pins"]) for r in csv.DictReader(f)
                  if r["design"]=="csa" and r["point"] in ("launch_Q","logic")}
    require(Counter(depth.values())==counts and sorted(captures)==list(range(10)),
            "data drivers differ from the static timing graph")
    return depth,captures


def raw(path):
    """Memory-map ngspice's native binary output so a full route fits in memory."""
    with path.open("rb") as f:
        header = {}
        for row in f:
            key, value = row.decode().strip().split(":",1)
            header[key] = value.strip()
            if key == "Variables":
                break
        require(header["Flags"] == "real" and header["Plotname"] == "Transient Analysis", path)
        cols, n = int(header["No. Variables"]), int(header["No. Points"])
        names = []
        for i in range(cols):
            j, name, kind = f.readline().decode().split()
            require(i==int(j) and kind==("voltage" if i else "time"), name)
            names.append(name.removeprefix("v(").removesuffix(")"))
        require(len(set(names))==cols and names[0]=="time" and f.readline()==b"Binary:\n", path)
        offset = f.tell()
    require(path.stat().st_size == offset+cols*n*8, "truncated trace")
    values = np.memmap(path, mode="r", offset=offset, shape=(n,cols), dtype=np.float64)
    time = values[:,0]*1e12
    require(np.isfinite(values).all() and time[0]==0 and (np.diff(time)>0).all(), "bad transient")
    return time, {name:values[:,j] for j,name in enumerate(names) if j}


def edges(time, volts):
    high = volts >= SUPPLY/2
    k, = np.nonzero(high[1:]!=high[:-1])
    crossings = time[k] + (time[k+1]-time[k]) * ((SUPPLY/2-volts[k])/(volts[k+1]-volts[k]))
    return crossings, high[k+1].astype(int)


def reference(n):
    with (HERE/"vectors.csv").open() as f:
        ref = list(csv.DictReader(f))[:n]
    require([int(r["word"],16) for r in ref]==list(vectors.words()[:n]), "vector mismatch")
    return ref


def expected_levels(n):
    """Check each settled driver against the Boolean route and the dot product."""
    ref = reference(n)
    depth, captures = topology()
    cells = wiring.inventory(wiring.inputs()[0])
    targets = {pin.replace("/",":"):[int(r[pin]) for r in ref]
               for pin in ref[0] if "/" in pin}
    expected = {k:[] for k in depth}
    for word in vectors.words()[:n]:
        nets, _ = vectors.settled(cells, word)
        for pin, values in expected.items():
            cell, port = pin.split(":")
            values.append(nets[cells[cell][1][port]])
    for key in expected.keys() & targets.keys():
        require(expected[key] == targets[key], "pin mismatch at "+key)
    expected.update(targets)
    for bit, cell in captures.items():
        sums = [(int(r["sum"])>>bit)&1 for r in ref]
        expected[cell+":D"] = expected[cell+":Q"] = sums
    return expected, {cell+":Q" for cell in captures.values()}


def read(dest):
    meta = json.loads((dest/"inputs.json").read_text())
    require(all(digest(dest/name)==h for name,h in meta["sha256"].items()), "stale deck")
    config = Run(**meta["parameters"])
    n = len(meta["inputs"])
    require(config.launches(n)==meta["roots_ps"] and meta["inputs"]==list(vectors.words()[:n]), "inputs")
    time, waves = raw(dest/"trace.raw")
    require(abs(time[-1]-meta["stop_ps"]) < .01, "simulation ended early")
    roots = np.array(meta["roots_ps"])
    # Read D just before the next external edge. Read Q after the next capture
    # including insertion and clock-to-Q, before any subsequent capture.
    expected, q = expected_levels(n)
    all_pins = meta["probes"].copy()
    for key in (FORK, OTHER):
        all_pins.setdefault(key+"@source",all_pins[key])
        expected[key+"@source"] = expected[key]
        if key+"@in" in all_pins:
            expected[key+"@in"] = expected[key]
    require(not (expected.keys()-all_pins.keys()), sorted(expected.keys()-all_pins.keys()))
    pins = {}
    for key,node in all_pins.items():
        v = waves[node]
        schedule = roots[1:] + (1500 if key in q else -25)
        volts = np.interp(schedule,time,v)
        levels = np.where(volts > SUPPLY*.9,1,np.where(volts < SUPPLY*.1,0,-1))
        changes, rising = edges(time,v)
        # Receiver Q belongs to the word launched one edge earlier. Keep
        # offsets relative to its original launch, as for the D crossings.
        boundaries = np.searchsorted(changes,roots+(config.period_ps if key in q else 0))
        events = [[[round(float(t-root),3),int(bit)] for t,bit in
                   zip(changes[a:b],rising[a:b],strict=True)]
                  for root,a,b in zip(roots[:-1],boundaries[:-1],boundaries[1:],strict=True)]
        pins[key] = dict(levels="".join("x" if x<0 else str(x) for x in levels),
                         events=events, min_v=round(float(volts.min()),6),
                         max_v=round(float(volts.max()),6))
        if key in expected:
            pins[key]["expected"] = "".join(map(str,expected[key]))
    return dict(config=meta["parameters"], sha256=meta["sha256"], samples=len(time),
                raw_sha256=digest(dest/"trace.raw"), pins=pins)


def violations(data):
    for pin, item in data["pins"].items():
        if "expected" in item:
            for i,(target,value) in enumerate(zip(item["expected"],item["levels"],strict=True)):
                if target!=value:
                    yield (pin,i,target,value)


def intervals(data, pins):
    """Keep activity on unchanged pins, including both edges of a glitch."""
    for key in pins:
        r = data["pins"][key]
        previous = r["levels"][0]
        for i in range(1,len(r["levels"])):
            now, changes = r["levels"][i], r["events"][i]
            if "x" in (previous,now):
                raise ValueError(f"unresolved level on {key} at word {i}")
            active = now != previous
            if len(changes)%2 != active or (changes and changes[-1][1]!=int(now)):
                raise ValueError(f"unsettled trace on {key} at word {i}")
            yield dict(pin=key, launch=i, changed=active, count=len(changes),
                       first_ps=changes[0][0] if changes else None,
                       final_ps=changes[-1][0] if changes else None,
                       value=int(now))
            previous = now


def span(values):
    return round(max(values)-min(values),3)


def stats(data,pins):
    events = list(intervals(data,pins))
    arrivals = [e for e in events if e["changed"]]
    activity = [e for e in events if e["count"]]
    out = dict(pins=len(pins), changed=len(arrivals), multi=sum(t["count"]>1 for t in events),
               extra=sum(t["count"] for t in events)-len(arrivals))
    if not arrivals:
        return out
    lo = min(arrivals,key=lambda e:e["final_ps"])
    hi = max(arrivals,key=lambda e:e["final_ps"])
    word = defaultdict(list)
    for event in arrivals:
        word[event["launch"]].append(event["final_ps"])
    spreads = [span(values) for values in word.values() if len(values)>1]
    tail = [e["final_ps"] for e in activity]
    out.update(early_ps=lo["final_ps"], late_ps=hi["final_ps"],
               span_ps=round(hi["final_ps"]-lo["final_ps"],3),
               early_word=lo["launch"], late_word=hi["launch"],
               early_pin=lo["pin"],late_pin=hi["pin"],
               settled_span_ps=span(tail),last_event_ps=max(tail),
               max_word_ps=max(spreads,default=None),
               median_word_ps=round(float(np.median(spreads)),3) if spreads else None)
    return out


def summarize(data):
    key = data["config"]
    depth, caps = topology()
    out = [caps[i]+":D" for i in range(10)]
    by_level = defaultdict(list)
    for pin,d in depth.items():
        by_level[d].append(pin)
    for level,pins in sorted(by_level.items()):
        yield dict(**key,group="level",point=level,**stats(data,pins))
    for pin in (FORK+"@source",FORK,OTHER+"@source",OTHER,
                "_491_:Y","_494_:Y","_495_:Y","_496_:Y","_497_:Y","_498_:Y","_501_:Y",*out):
        yield dict(**key,group="pin",point=pin,**stats(data,[pin]))
    for group,pins in (("high",out[8:]),("all",out)):
        yield dict(**key,group="bank",point=group,**stats(data,pins))


def inspect(folder):
    data = read(Path(folder))
    print(data["config"], "sample errors", list(violations(data))[:15])
    for r in summarize(data):
        if r["point"] in (FORK+"@source",FORK,"_510_:D","_511_:D","high","all"):
            print(r["point"],*(r.get(s) for s in ("changed","early_ps","late_ps","span_ps","extra")))
    return data


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        inspect(arg)
