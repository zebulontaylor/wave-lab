"""Collect each rotated stream, including cases with correct outputs but a tight aperture."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from repeat import CONFIG, HERE, PHYS, digest, directory, pairs, read, replicate, require
from gate.check import clock_insertions
from check_depth import check

FIRST = pairs.FIRST_FS
N = pairs.WORDS
LAYOUTS = ("direct","hybrid","registered")


def pin_data(path, pin, bit, expected, edge, step):
    """Measure every edge relative to its preceding and following local captures."""
    values = np.zeros((N-1,3),dtype="<i4")
    limits = np.array([pin["margins_fs"][str(v)] for v in [0,1]])
    base = FIRST
    word = 0
    previous = -1
    state = -1
    changes = []
    violations = []
    worst = [None,None]
    selected = []
    within = np.full((N,2),np.iinfo(np.int32).max,dtype=np.int32)
    for line in path.read_text().splitlines():
        kind,t,*parts = line.split()
        t = int(t)
        require(t>previous, "non-increasing events at "+path.name)
        previous = t
        if kind=="D":
            val = int(parts[0])
            require(val in (0,1) and val!=state, "invalid level")
            state = val
            changes.append(t)
            for side,j in ((0,word),(1,word-1)):
                if j<0 or j>=N:
                    continue
                offset = t-(edge+j*step)
                limit = int(limits[val,side])
                slack = abs(offset)-limit
                outcome = dict(side=("setup","hold")[side], slack_fs=slack, launch=j, value=val,
                               transition_fs=t-base-j*step, capture_fs=edge-base,
                               delta_fs=offset,required_fs=limit)
                if slack < within[j,side]:
                    within[j,side] = slack
                if j in (8640,9304) and side==0:
                    selected.append(outcome)
                if slack<0 or offset==0:
                    violations.append(outcome)
                if worst[side] is None or worst[side]["slack_fs"]>slack:
                    worst[side]=outcome
        elif kind=="C":
            require(word<N and t==edge+word*step and
                    list(map(int,parts))==[word,int(expected[word])]==[word,state], "incorrect capture")
            if word and changes:
                zero=base+word*step
                values[word-1]=changes[0]-zero,changes[-1]-zero,len(changes)
            changes=[]
            word+=1
        else:
            require(kind=="E" and t==edge+(N-1)*step+step*9//10 and word==N, "drain")
    require(word==N and not changes and values[:,2].max()<256 and
            np.array_equal(values[:,2]%2,expected[:-1]^expected[1:]),"incomplete receiver")
    require(bool(violations)==("error" in pin), "different aperture verdict on bit "+str(bit))
    return values,worst,violations,within,selected


def events(item, inputs, arrays):
    style,stream,source = item["style"],item["stream"],item["source"]
    layout,period,_=CONFIG[style]
    key=dict(stream=stream,style=style,source=f"{source:02b}")
    step=1000*period
    run=PHYS/"build/vcs"/item["run"]
    gate=directory(item["gate"])
    stem="tt_"+str(period)
    manifest=read(gate/"manifest.json")
    original=read(HERE.parent/"four_probe/sources.json")["cases"]
    ref=next(r for r in original if r["style"]==style and r["stream"]==stream)
    require(digest(gate/"tt.sdf")==ref["sdf"]==digest(run/"tt.sdf") and
            manifest["depth"]["trial"]==layout,"different timing annotation")
    report=read(run/"pin_checks.json")
    require(check(gate,run)==report,"cannot reproduce VCS checks")
    checks=report[stem]
    require(checks["passed"]==(item["status"]==0),"wrong exit status")
    summary=(run/"summary.log").read_text().splitlines()
    require("VCS Y-2026.03_Full64  top gate_tb" in summary and "Regression exit code 0" in summary,
            "missing gate test")
    words = replicate(inputs,source)
    sums = pairs.sums(words)
    changes=int(np.sum(sums[1:,0]!=sums[:-1,0]))
    marker=f"PASS gate_tb period_ps={period} expect_cycles=4 checked={N} other_epoch_mismatches={changes}"
    require(marker in summary and marker in (run/(stem+".log")).read_text().splitlines(),"incorrect output")
    captures=manifest["captures"]
    clocks=clock_insertions((gate/"tt.sdf").read_text(),captures)
    stimulus=run/(stem+"_stimulus.log")
    w=stimulus.read_text().splitlines()
    require(len(w)==N,"incomplete stimulus")
    for i,line in enumerate(w):
        time = 1000 if not i else FIRST+clocks[captures[0]]+i*step-step//2
        answer=int(sums[i,0])*sum(1<<j for j in range(0,40,10))
        require(line==f"W {time} {i} {words[i]:016x} {answer:010x}","stream differs at "+str(i))
    files=[run/"summary.log",run/"pin_checks.json",run/(stem+".log"),stimulus,run/(stem+"_probe.log")]
    traces=np.empty((N-1,4,10,3),dtype=np.int32)
    margins,errors,witness=[],[],[]
    local = np.full((N,4,2),np.iinfo(np.int32).max,dtype=np.int32)
    clock_fs,limits=[],[]
    for i,c in enumerate(captures):
        d,b=divmod(i,10)
        name=c+"/D"
        row=dict(**key,dot=f"{d:02b}",bit=b,pin=name)
        edge=FIRST+4*step+clocks[c]
        file=run/f"{stem}_bit{i}_events.log"
        files.append(file)
        expectation=(sums[:,d]>>b)&1
        data,tight,bad,within,selected=pin_data(file,checks["pins"][name],i,expectation,edge,step)
        clock_fs.append(clocks[c])
        limits.append(checks["pins"][name]["margins_fs"])
        local[:,d] = np.minimum(local[:,d],within)
        if source==2 and stream=="standard":
            witness += [dict(**row,**event) for event in selected]
        traces[:,d,b]=data
        margins += [dict(**row,**event) for event in tight]
        errors += [dict(**row,**event) for event in bad]
    require(bool(errors)==bool(item["status"]),"unexplained case result")
    for j,label in enumerate(("first_fs","last_fs","count")):
        arrays[f"{stream}_{style}_{source:02b}_{label}"]=traces[...,j].astype("u1" if label=="count" else "<i4")
    arrays[f"{stream}_{style}_{source:02b}_slack_fs"]=local
    record=dict(**key,run=item["run"],gate=item["gate"],returncode=item["status"],passed=checks["passed"],
                q_captures=N*40,violations=len(errors),period_ps=period,sdf=ref["sdf"],
                clock_fs=clock_fs,limits_fs=limits,files={f.name:digest(f) for f in files})
    return record,margins,errors,witness


def save(path,rows):
    with path.open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def archive(ledgers,out):
    base=pairs.load()
    arr,cases,margins,violations,witness={},[],[],[],[]
    for path in ledgers:
        for item in read(path):
            result,tight,bad,selected=events(item,base[item["stream"]]["inputs"],arr)
            witness.extend(selected)
            cases.append(result)
            margins.extend(tight)
            violations.extend(bad)
            print(item["style"],item["source"],"capture violations",len(bad),flush=True)
    out.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=out) as temp:
        dest=Path(temp)
        np.savez_compressed(dest/"traces.npz",**arr)
        save(dest/"margins.csv",margins)
        if witness:
            save(dest/"witness.csv",witness)
        if violations:
            save(dest/"violations.csv",violations)
        hashes={p.name:digest(p) for p in dest.iterdir()}
        (dest/"sources.json").write_text(json.dumps(dict(cases=cases,hashes=hashes),indent=2)+"\n")
        for p in dest.iterdir():
            p.replace(out/p.name)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("ledgers",nargs="+",type=Path)
    cli.add_argument("--out",type=Path,required=True)
    args=cli.parse_args()
    archive(args.ledgers,args.out)
