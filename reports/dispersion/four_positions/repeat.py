"""Drive all four physical dots with the operand stream from one logical dot."""

import argparse
import json
from pathlib import Path
from tempfile import mkdtemp
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"four_probe"),str(HERE.parent)]
from run import CONFIG, LAB, PHYS, bench, directory, generate, read, require, trial, dump, digest, measure, prepare
from four_pairs import analyze as pairs


def replicate(words, dot):
    """A dot uses its row from the low 32 bits and its column from the high 32."""
    r,c = divmod(dot,2)
    a = (words >> (16*r)) & 0xffff
    b = (words >> (32+16*c)) & 0xffff
    full = (a | (b<<32)) * 65537
    require(np.all(full[:16]==words[:16]),"fill changed")
    require(np.all(pairs.sums(full)==pairs.sums(words)[:,[dot]]),"dot replication failed")
    return full


def drivers(info,cells):
    drivers = {wire:(n,p) for n,(_,ports) in cells.items()
               for p,wire in ports.items() if p in ("Q","X","Y")}
    pins={}
    for inst in info["captures"]:
        net = cells[inst][1]["D"]
        chain = []
        while True:
            name,port=drivers[net]
            if not name.startswith("wp_delay_"):
                break
            require(port=="X" and set(cells[name][1])=={"A","X"},name)
            chain.append(name)
            net=cells[name][1]["A"]
        pins[inst+"/D"] = (name+"/"+port,list(reversed(chain)))
    require(len(pins)==40,"unexpected number of receiver pins")
    return pins


def stage(root, source, key):
    layout,period,k=CONFIG[key]
    name = f'position_{key}_{source:02b}_'+root.name.split("-")[-1]
    prefix=root/f"dot{source:02b}.hex"
    if key=="hybrid":
        prepare(layout,name,[period],prefix)
    else:
        generate(layout,name,[f"tt:{period}"],k,prefix=prefix)
    gate=directory(name)
    info = read(gate/"manifest.json")
    cells = trial.inventory((gate/"routed.v").read_text())
    pins=drivers(info,cells)
    info["depth"]["probes"]=sorted({n for n,_ in pins.values()})
    target=gate/"gate_tb.sv"
    target.write_text(bench(name,info,read(gate/"timing.json"),gate))
    info["sha256"][target.name]=digest(target)
    dump(gate/"manifest.json",info)
    for f in ("routed.v","cells.v","timing.json","tt.sdf"):
        require(digest(gate/f)==digest(directory(layout)/f),"changed "+f)
    return gate


def main():
    cmd=argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("--stream",default="standard",choices=pairs.STREAMS)
    cmd.add_argument("--resume",type=Path,help="finish unrun cases in a saved result directory")
    cmd.add_argument("--layouts",nargs="+",choices=["hybrid","direct","registered"],
                     default=["hybrid","direct","registered"])
    args=cmd.parse_args()
    root=args.resume or Path(mkdtemp(dir=LAB/"build",prefix="dispersion-position-"))
    print(root,flush=True)
    inputs=pairs.load()[args.stream]["inputs"]
    ledger=read(root/"results.json") if args.resume else []
    require(all(r["stream"]==args.stream for r in ledger),"different stimulus stream")
    for source in (2,1,0,3):
        full=replicate(inputs,source)
        prefix=root/f"dot{source:02b}.hex"
        text="".join(f"{word:016x}\n" for word in full[16:])
        if prefix.exists():
            require(prefix.read_text()==text,"stimulus mismatch")
        else:
            prefix.write_text(text)
        for key in args.layouts:
            if any(r["style"]==key and r["source"]==source for r in ledger):
                continue
            gate=stage(root,source,key)
            result=measure(root,key,args.stream,gate)
            result.update(source=source,stimulus=digest(prefix))
            ledger.append(result)
            tmp=root/"results.tmp"
            dump(tmp,ledger)
            tmp.replace(root/"results.json")
            print(f"{source:02b}",key,result["run"],result["status"],flush=True)
    return next((r["status"] for r in ledger if r["status"]),0)


if __name__=="__main__":
    sys.exit(main())
