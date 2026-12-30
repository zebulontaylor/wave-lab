"""Follow the two branches of dot 01 through their first shared gates."""

import argparse
from functools import lru_cache
import json
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

from run import HERE, LAB, PHYS, directory, read, require, trial, stage, measure
from collect import FIRST, REFERENCE, digest, raw
from report import save

ROOTS = ("d01_171_", "d01_214_")
JOINS = ("d01_211_", "d01_213_")
LAUNCHES = (881,897,5662,8216)


def routes(cells):
    drivers = {net:n for n,(_,ports) in cells.items() for p,net in ports.items() if p in ("X","Y","Q")}

    @lru_cache(None)
    def paths(n):
        wires = cells[n][1]
        if n in ROOTS:
            return [(n,)]
        if "Q" in wires:
            return []
        return [path+(n,) for p,w in wires.items() if p not in ("X","Y") for path in paths(drivers[w])]

    branches = [path for j in JOINS for path in paths(j)]
    require(sorted((p[0],p[-1]) for p in branches)==[(a,b) for a in ROOTS for b in JOINS],
            "expected one route from each driver to each join")
    return sorted(branches)


def monitors(info,cells):
    selected = {node for path in routes(cells) for node in path}
    return [n+"/"+p for n in sorted(selected) for p in sorted(cells[n][1])]


def run():
    root = Path(mkdtemp(dir=LAB/"build",prefix="dispersion-branches-"))
    print(root,flush=True)
    items = []
    for key in ("direct","direct_slow"):
        gate = stage(root,key,"standard",monitors)
        result = measure(root,key,"standard",gate)
        items.append(result)
        (root/"results.json").write_text(json.dumps(items,indent=2)+"\n")
        if result["status"]:
            return result["status"]
    return 0


def extract(path):
    items=read(path)
    require([x["style"] for x in items]==["direct","direct_slow"],"incomplete experiment")
    rows={}
    for period,item in zip([1500,8000],items):
        gate=directory(item["gate"])
        logs=PHYS/"build/vcs"/item["run"]
        trace=logs/f"tt_{period}_probe.log"
        parent=next(r for r in read(HERE/"sources.json")["cases"] if
                    r["stream"]=="standard" and r["style"]==item["style"])
        old=PHYS/"build/vcs"/parent["run"]
        for log in [f"tt_{period}_stimulus.log"]+[f"tt_{period}_bit{i}_events.log" for i in range(40)]:
            require(digest(logs/log)==digest(old/log),"changed input or result")
        require(item["status"]==0 and digest(trace)==item["trace_sha256"]
                and digest(gate/"manifest.json")==item["manifest_sha256"] and
                digest(logs/"pin_checks.json")==item["report_sha256"] and
                digest(gate/"tt.sdf")==parent["sdf"], "changed trace or run metadata")
        info=read(gate/"manifest.json")
        cells=trial.inventory((gate/"routed.v").read_text())
        pins=monitors(info,cells)
        require(pins==info["depth"]["probes"],"monitor locations changed")
        rows[period]=raw(trace,pins,None)
    edges=[]
    initial={}
    for pin,values in rows[8000].items():
        launch,offset=np.divmod(abs(values)-FIRST,REFERENCE)
        compressed=(FIRST+1_500_000*launch+offset)*np.sign(values)
        require(np.array_equal(compressed,rows[1500][pin]),"overlap affected "+pin)
        for n in LAUNCHES:
            start,end=np.searchsorted(launch,[n,n+2])
            require(start>0,"unresolved initial level at "+pin)
            initial.setdefault(str(n),{})[pin]=int(values[start-1]>0)
            for i in range(start,end):
                edges.append(dict(pair=n,pin=pin,launch=launch[i],offset_fs=offset[i],value=int(values[i]>0)))
    save(HERE/"branches.csv",edges)
    metadata=dict(runs=items,paths=routes(cells),pins=len(pins),initial=initial,
                  edges=sum(len(x) for x in rows[8000].values()),table_sha256=digest(HERE/"branches.csv"))
    (HERE/"branches.json").write_text(json.dumps(metadata,indent=2)+"\n")
    print(metadata["pins"],"pins,",metadata["edges"],"matched transitions")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    choice=p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--run",action="store_true")
    choice.add_argument("--ledger",type=Path)
    args=p.parse_args()
    if args.run:
        raise SystemExit(run())
    extract(args.ledger)
