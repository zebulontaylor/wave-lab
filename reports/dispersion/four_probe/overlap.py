"""Compare the last transition of one launch with the first of its successor."""

import argparse
from collections import defaultdict
import json
from pathlib import Path

import numpy as np

from collect import CONFIG, WORDS, compare, ledgers, require
from report import save


class Group:
    def __init__(self):
        self.early = np.full(WORDS,2**40,np.int64)
        self.late = np.zeros(WORDS,np.int64)
        self.first = np.full(WORDS,-1,np.int32)
        self.last = self.first.copy()
        self.pins = []
        self.same = 2**40
        self.spacing_pin = None

    def add(self, pin, t, i, step):
        j = len(self.pins)
        self.pins.append(pin)
        # Multiple edges on one pin count toward both extrema.
        end, = np.nonzero(i[1:]!=i[:-1])
        start=np.r_[0,end+1]
        u=i[start]
        lo=t[start]
        hi=t[np.r_[end,len(i)-1]]
        is_first = lo<self.early[u]
        is_last = hi>self.late[u]
        self.early[u[is_first]]=lo[is_first]
        self.first[u[is_first]]=j
        self.late[u[is_last]]=hi[is_last]
        self.last[u[is_last]]=j
        pick=(u[1:]==u[:-1]+1)&(u[:-1]>0)
        if pick.any():
            gap = (step+lo[1:]-hi[:-1])[pick].min()
            if gap<self.same:
                self.same=int(gap)
                self.spacing_pin=pin

    def finish(self, step):
        active = (self.last>=0)
        eligible = active[1:-1]&active[2:]
        spans = self.late[1:]-self.early[1:]
        gap = step+self.early[2:]-self.late[1:-1]
        i = 1+np.where(eligible,gap,2**40).argmin()
        lo,hi = int(self.early[1:].min()),int(self.late[1:].max())
        return dict(pins=len(self.pins),active_pairs=int(eligible.sum()),
                    pooled_fs=hi-lo,max_word_fs=int(spans.max()),
                    overlap=int(((gap<0)&eligible).sum()),simultaneous=int(((gap==0)&eligible).sum()),
                    gap_fs=int(gap[i-1]),launch=i,late_pin=self.pins[self.last[i]],
                    late_fs=int(self.late[i]),next_pin=self.pins[self.first[i+1]],
                    next_early_fs=int(self.early[i+1]),same_pin_fs=self.same,spacing_pin=self.spacing_pin)


def collect(tests, key, cache):
    stream,style = key
    design,period,k=CONFIG[style]
    groups=defaultdict(Group)
    step=period*1000
    for pin,spec,i,x,observed,aligned in compare(tests[key],tests[stream,style+"_slow"],style,cache):
        require(np.array_equal(observed,aligned),"unmatched waves at "+pin)
        if spec["role"].startswith("delay"):
            continue
        depth = spec["depth"] if spec["role"]=="logic" else ""
        name = spec["stage"],spec["role"],depth
        groups[name].add(pin,x+step*spec["cycle"],i,step)
    for (stage,role,depth),group in sorted(groups.items()):
        yield dict(layout=design,stream=stream,period_ps=period,stage=stage,role=role,depth=depth,
                   **group.finish(step))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",nargs="+",type=Path)
    p.add_argument("--cache",type=Path)
    p.add_argument("--out",type=Path,required=True)
    args = p.parse_args()
    tests = ledgers(args.ledger)
    records=[]
    for key in sorted(tests):
        if not key[1].endswith("_slow"):
            items = list(collect(tests,key,args.cache))
            records.extend(items)
            worst=min(items,key=lambda r:r["gap_fs"])
            print(*key, "smallest gap (fs)",worst["gap_fs"],"overlaps",sum(r["overlap"] for r in items))
    save(args.out,records)
