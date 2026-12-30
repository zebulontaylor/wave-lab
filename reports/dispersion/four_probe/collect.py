"""Recover local wave ages from the routed netlist and compare two launch spacings."""

import argparse
from array import array
import csv
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

import numpy as np

from run import CONFIG, HERE, LAB, PHYS, directory, read, require, trial

FIRST = 50_001_000
WORDS = 10_000
REFERENCE = 8_000_000


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1<<20),b""):
            h.update(chunk)
    return h.hexdigest()


def locations(info, cells):
    """Keep logic depth across storage. Reset the launch epoch at each bank."""
    depth = info["depth"]
    middles = dict(zip(info["middles"],depth["middle_stages"],strict=True))
    banks = {n:0 for n in info["launches"]} | middles
    endpoints = {n:4 for n in info["captures"]}
    drivers = {ports[k]:n for n,(_,ports) in cells.items() for k in ("Q","Y","X") if k in ports}
    logical = re.compile(r"d[01][01]_\d+_")

    @lru_cache(None)
    def age(name):
        if banks.get(name)==0:
            return 0,0,0
        if name in middles:
            return sorted(set(middles.values())).index(middles[name])+1, middles[name], at_d(name)[2]
        require(logical.fullmatch(name) or name.startswith("wp_delay_"), "unexpected driver "+name)
        inputs = [age(drivers[n]) for p,n in cells[name][1].items() if p not in ("X","Y")]
        stage,cycle = {(a,b) for a,b,_ in inputs}.pop()
        require(all(x[:2]==(stage,cycle) for x in inputs), "different source clocks at "+name)
        return stage,cycle,max(x[-1] for x in inputs)+int(logical.fullmatch(name) is not None)

    def at_d(name):
        return age(drivers[cells[name][1]["D"]])

    for pin in depth["probes"]:
        n,p = pin.split("/")
        if n in endpoints:
            a,c,d = at_d(n)
            if p=="Q":
                a,c = a+1,4
            role="output_"+p
        elif n in middles:
            a,c,d = at_d(n) if p=="D" else age(n)
            role="cut_"+p
        elif n in banks:
            a,c,d=age(n)
            role="launch_Q"
        elif n.startswith("wp_delay_"):
            a,c,d=age(n)
            role="delay_"+p
        else:
            a,c,d=age(n)
            role="logic"
        stage = a + (0 if role in ("cut_Q","output_Q") else 1)
        yield pin, dict(role=role,stage=stage,cycle=c,depth=d,ordinal=a)


def raw(path, pins, cache):
    """Signed timestamps encode final logic value, with positive for rising edges."""
    if cache and cache.exists():
        with np.load(cache,allow_pickle=False) as z:
            require(set(z.files)==set(pins),"stale trace cache")
            return {k:z[k] for k in pins}
    per = {p.encode():array("q") for p in pins}
    with path.open("rb") as f:
        for row in f:
            mark,value,pin,level=row.split()
            t=int(value)
            if mark!=b"P" or level not in (b"0",b"1") or t<FIRST:
                raise ValueError(f"bad pin change {row!r}")
            per[pin].append(t if level==b"1" else -t)
    data={k.decode():np.frombuffer(v,np.int64) for k,v in per.items()}
    for k,v in data.items():
        require(len(v) and (np.diff(abs(v))>0).all(), "missing or unordered event at "+k)
        require(np.all((v[:-1]<0) != (v[1:]<0)), "repeated value on "+k)
    if cache:
        cache.parent.mkdir(exist_ok=True,parents=True)
        with cache.open("xb") as f:
            np.savez(f,**data)
    return data


def extract(item, cache):
    style=item["style"]
    design,period,k=CONFIG[style]
    gate=directory(item["gate"])
    logs=PHYS/"build/vcs"/item["run"]
    stem=f"tt_{period}"
    trace=logs/(stem+"_probe.log")
    require(item["status"]==0 and digest(trace)==item["trace_sha256"] and
            digest(logs/"pin_checks.json")==item["report_sha256"] and
            digest(gate/"manifest.json")==item["manifest_sha256"],"changed experiment")
    report=read(logs/"pin_checks.json")[stem]
    info=read(gate/"manifest.json")
    require(report["passed"] and report["words"]==WORDS and report["expected_latency"]==k
            and len(report["pins"])==40 and report["other_epoch_mismatches"]>0, "bad run")
    require(info["depth"]["trial"]==design and bool(info["depth"].get("directed"))==(item["stream"]=="stress"),
            "incorrect trial")
    require(all(digest(gate/f)==h for f,h in info["sha256"].items()),"changed gate inputs")
    require(digest(gate/"tt.sdf")==report["annotation"]["sdf_sha256"],"changed annotation")
    stimulus=logs/(stem+"_stimulus.log")
    require(digest(stimulus)==report["stimulus_sha256"],"changed stimulus")
    words = tuple(tuple(x.split()[3:]) for x in stimulus.read_text().splitlines())
    require(len(words)==WORDS,"incomplete stimulus")
    mapping = dict(locations(info,trial.inventory((gate/"routed.v").read_text())))
    # The original receiver archive and the probed runs must have identical
    # D and capture events, independent of the added internal monitors.
    if style in ("direct","hybrid"):
        key = ("mid21" if style=="hybrid" else "direct")+("_stress" if item["stream"]=="stress" else "_target")
        source = read(HERE.parents[1]/"four_wave/data/simulation.json")[key]
        origin = PHYS/"build/vcs"/source["run"]
        for bit in range(40):
            name=f"{stem}_bit{bit}_events.log"
            require(digest(origin/name)==digest(logs/name), "receiver observations changed")
    dest=cache/(item["trace_sha256"]+".npz") if cache else None
    data=raw(trace,mapping,dest)
    item.update(events=sum(map(len,data.values())),pins=len(data),sdf=report["annotation"]["sdf_sha256"],
                words_sha256=sha256(str(words).encode()).hexdigest(),fill=report["fill"])
    return mapping,data


def compare(first,second,key,cache):
    """Reconstruct the dense trace from isolated-word events, retaining glitches."""
    design,period,k=CONFIG[key]
    step=period*1000
    mapping,fast=extract(first,cache)
    isolated,slow=extract(second,cache)
    require(first["sdf"]==second["sdf"] and first["words_sha256"]==second["words_sha256"],
            "unmatched annotation or sequence")
    require(mapping.keys()==isolated.keys(), "probed different pins")
    for pin,spec in mapping.items():
        ord_ = spec["ordinal"]
        require(ord_==isolated[pin]["ordinal"], "stage mapping differs")
        old,new=slow[pin],fast[pin]
        slot,offset=np.divmod(abs(old)-FIRST,REFERENCE)
        launch=slot-ord_
        predicted = (FIRST+(launch+spec["cycle"])*step+offset)*np.sign(old)
        yield pin,spec,launch,offset,new,predicted


def ledgers(names):
    tests={}
    for file in names:
        for r in read(file):
            key=r["stream"],r["style"]
            require(key not in tests,"duplicate run")
            tests[key]=r
    return tests


def inspect(tests,cache):
    for (stream,key),case in tests.items():
        if key.endswith("_slow"):
            continue
        count=failed=outside=0
        for pin,spec,i,x,new,pred in compare(case,tests[stream,key+"_slow"],key,cache):
            count+=len(new)
            if i[0]<0 or i[-1]>=WORDS:
                outside+=1
            if not np.array_equal(new,pred):
                if failed<3:
                    print(pin,len(new),len(pred),new[:3],pred[:3])
                failed+=1
        print(stream,key,case["pins"],count,"different pins",failed,"outside",outside,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger",nargs="+",type=Path)
    parser.add_argument("--cache",type=Path)
    args=parser.parse_args()
    inspect(ledgers(args.ledger),args.cache)
