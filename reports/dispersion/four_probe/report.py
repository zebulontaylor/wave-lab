"""Measure arrival envelopes and edge separation using the isolated-word alignment."""

import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from collect import CONFIG, HERE, WORDS, compare, ledgers, require

EXAMPLES = {"standard":(3564,4607,8455,8744), "stress":(3217,)}
STYLES = ("direct","hybrid","registered")


def checksum(value):
    return sha256(value.astype("<i8",copy=False).tobytes()).hexdigest()


def record(settings, instances, cache):
    pins, examples = [], []
    stream, style = settings
    case = instances[settings]
    other = instances[stream,style+"_slow"]
    design,period,_ = CONFIG[style]
    sample = set(range(4)) | set(EXAMPLES[stream])
    for pin,spec,index,phase,actual,predicted in compare(case,other,style,cache):
        key = dict(layout=design,stream=stream,period_ps=period,pin=pin,**spec)
        require(0<=index[0] and index[-1]<WORDS, f"{key} before fill or after drain")
        if not np.array_equal(actual,predicted):
            common = min(len(actual),len(predicted))
            diff = np.flatnonzero(actual[:common]!=predicted[:common])
            at = int(diff[0]) if diff.size else common
            raise ValueError((key,"overlapping stream differs at index",at,actual[at:at+3],predicted[at:at+3]))
        arrival = phase + spec["cycle"]*period*1000
        # Adjacent entries can belong to launches separated by idle words.
        borders = np.flatnonzero(index[1:]!=index[:-1])
        require(len(borders)>0, "fewer than two words at "+pin)
        spacing = (index[borders+1]-index[borders])*period*1000+phase[borders+1]-phase[borders]
        j = int(spacing.argmin())
        lo,hi = int(arrival.argmin()),int(arrival.argmax())
        counts = np.bincount(index,minlength=WORDS)
        row = dict(**key,edges=len(index),active=int(np.sum(counts>0)),
                   changed=int(np.sum(counts[1:]%2)),multi=int(np.sum(counts[1:]>1)),
                   early_fs=int(arrival[lo]),late_fs=int(arrival[hi]),
                   early_launch=int(index[lo]),late_launch=int(index[hi]),
                   min_spacing_fs=int(spacing[j]), first=int(index[borders[j]]),second=int(index[borders[j]+1]),
                   dense_sha256=checksum(actual), replay_sha256=checksum(predicted))
        pins.append(row)
        for i in sorted(sample):
            start,end=np.searchsorted(index,[i,i+1])
            for k in range(start,end):
                examples.append(dict(layout=design,stream=stream,launch=i,pin=pin,offset_fs=int(arrival[k]),
                                     value=int(actual[k]>0)))
    return pins,examples


def levels(pins):
    groups = defaultdict(list)
    for row in pins:
        if row["role"].startswith("delay_"):
            continue
        k=tuple(row[key] for key in ("layout","stream","period_ps","stage","cycle","role"))
        depth = row["depth"] if row["role"]=="logic" else ""
        groups[k+(depth,)].append(row)
    for key,select in sorted(groups.items()):
        lo = min(select,key=lambda r:int(r["early_fs"]))
        hi = max(select,key=lambda r:int(r["late_fs"]))
        gap = min(select,key=lambda r:int(r["min_spacing_fs"]))
        widest = max(select,key=lambda r:int(r["late_fs"])-int(r["early_fs"]))
        group = dict(zip(("layout","stream","period_ps","stage","cycle","role","depth"),key))
        yield dict(**group,pins=len(select),events=sum(int(r["edges"]) for r in select),
                   early_fs=lo["early_fs"],late_fs=hi["late_fs"],span_fs=int(hi["late_fs"])-int(lo["early_fs"]),
                   max_pin_fs=int(widest["late_fs"])-int(widest["early_fs"]),min_spacing_fs=gap["min_spacing_fs"],
                   early_pin=lo["pin"],late_pin=hi["pin"],widest_pin=widest["pin"],spacing_pin=gap["pin"])


def save(path, rows):
    with path.open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def write(out, instances, cache):
    pins,examples=[],[]
    keys = [k for k in instances if not k[1].endswith("_slow")]
    require(len(instances)==len(keys)*2,"missing isolated or dense experiment")
    for key in sorted(keys):
        rows,sample=record(key,instances,cache)
        pins.extend(rows)
        examples.extend(sample)
        print(*key,len(rows),"probes,",sum(r["edges"] for r in rows),"edges",flush=True)
    for stream in {k[0] for k in keys}:
        require(len({r["words_sha256"] for (s,_),r in instances.items() if s==stream})==1,
                "word sequence differs by implementation")
    out.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=out) as temp:
        folder=Path(temp)
        save(folder/"pins.csv",pins)
        save(folder/"examples.csv",examples)
        save(folder/"levels.csv",list(levels(pins)))
        sums={f.name:sha256(f.read_bytes()).hexdigest() for f in sorted(folder.glob("*.csv"))}
        metadata=dict(cases=[instances[key] for key in sorted(instances)],sha256=sums)
        (folder/"sources.json").write_text(json.dumps(metadata,indent=2)+"\n")
        for path in folder.iterdir():
            path.replace(out/path.name)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger",nargs="+",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--cache",type=Path)
    args=parser.parse_args()
    write(args.out,ledgers(args.ledger),args.cache)
