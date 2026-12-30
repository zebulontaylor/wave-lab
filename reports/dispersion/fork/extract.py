"""Measure the ten alternating steps and a late rise at the carry fork."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path

import numpy as np


HERE = Path(__file__).resolve().parent
PHYS = HERE.parents[3]/"wave-physical"
TT = PHYS/"build/csa_cells/tt"
FORK = PHYS/"build/csa_fork"
PERIOD = 3200
VDD = 1.8
CASES = ("fixed","cap20","boost2c20","boost4c20","boost4c32","dlxtn_1")


def write(path, rows):
    with path.open("w",newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def when(t, v, threshold):
    idx = np.where((v[1:]>=threshold) & (v[:-1]<threshold))[0]
    if len(idx)!=1:
        raise ValueError(f"expected a single {threshold} crossing")
    i = idx[0]
    return round(float(np.interp(threshold,v[i:i+2],t[i:i+2])),3)


def extract(folder):
    folder.mkdir(exist_ok=True,parents=True)
    with (TT/"arrivals.csv").open() as f:
        steps = list(csv.DictReader(f))
    names = list(dict.fromkeys(r["cell"] for r in steps))
    stimuli = [r for r in steps if r["cell"]==names[0]]
    probe = (TT/"run.sp").read_text().split("wrdata trace.dat v(data) ")[1].partition("\n")[0]
    if [f"v(y{k})" for k in names] != probe.split()[::2]:
        raise ValueError("changed SPICE trace order")
    trace = np.loadtxt(TT/"trace.dat")
    t = trace[:,0]*1e12
    if abs(t[-1]-(len(stimuli)+1)*PERIOD)>.01 or not np.all(np.diff(t)>0):
        raise ValueError("unexpected simulation length")
    records = []
    cycle = [i for i,r in enumerate(stimuli) if r["kind"]=="stream"]
    if len(cycle)!=10:
        raise ValueError("unexpected stream")
    for j,i in enumerate(cycle):
        source = stimuli[i]
        origin = (i+1)*PERIOD
        window = slice(*np.searchsorted(t,[origin+900,origin+PERIOD+700]))
        x = t[window]-origin
        def step(volts):
            return volts/VDD if source["edge"]=="rise" else 1-volts/VDD
        data = step(trace[window,1])
        start = when(x,data,.5)
        if abs(start-float(source["input_ps"]))>.01:
            raise ValueError(f"wrong input in cycle {j}")
        for cell in CASES:
            ref = steps[i*len(names)+names.index(cell)]
            y = step(trace[window,2+2*names.index(cell)])
            half = when(x,y,.5)
            if not ref["output_ps"] or abs(float(ref["output_ps"])-half)>.01:
                raise ValueError(f"changed crossing of {cell}")
            records.append(dict(cell=cell,cycle=j,edge=source["edge"],input_ps=start,
                output_ps=half,delay_ps=round(half-start,3),out90_ps=when(x,y,.9),
                end_fraction=round(float(np.interp(PERIOD,x,y)),6),status=ref["status"]))
    frame = cycle[2]
    if stimuli[frame]["edge"]!="rise" or float(stimuli[frame]["input_ps"])!=2792.558:
        raise ValueError("no late edge")
    origin = PERIOD*(frame+1)
    lines = [dict(t_ps=round(t[i]-origin,5),data=round(trace[i,1],6),
                  **{c:round(trace[i,2+2*names.index(c)],6) for c in CASES})
             for i in np.where((t>origin+2590)&(t<origin+3410))[0]]
    write(folder/"late.csv",lines)
    pulses = []
    for j,slot in enumerate(stimuli,1):
        if (slot["kind"],slot["edge"],slot["width_ps"])!=("pulse","rise","400"):
            continue
        origin = PERIOD*j+float(slot["input_ps"])
        indices = np.where((t>=origin-160)&(t<=origin+1060))[0]
        for i in indices:
            pulses.append(dict(start_ps=slot["input_ps"],t_ps=round(t[i]-origin,5),
                    data=round(trace[i,1],6),**{name:round(trace[i,2+2*names.index(name)],6)
                    for name in CASES}))
    write(folder/"pulse400.csv",pulses)
    write(folder/"stream.csv",records)
    write(folder/"phases.csv",[r for r in steps if r["kind"] in ("phase","pulse") and r["cell"] in CASES])
    src = [TT/path for path in ("run.sp","arrivals.csv","trace.dat")]
    src.extend(PHYS/"csa_explore/cell"/path for path in
               ("sweep.py","assist.spice","manifest.json"))
    for name in ("results.csv","injected.csv"):
        path = FORK/name
        src.append(path)
        with path.open() as f:
            write(folder/name, [r for r in csv.DictReader(f) if r["corner"]=="tt"])
    manifest = {str(path.relative_to(PHYS)):sha256(path.read_bytes()).hexdigest() for path in src}
    (folder/"inputs.json").write_text(json.dumps(manifest,indent=2)+"\n")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    extract(p.parse_args().out)
