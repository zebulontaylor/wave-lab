"""Record timing through the same tile with consecutive launches and isolated words."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import mkdtemp

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
WAVE = LAB / "reports/four_wave"
PHYS = LAB.parent / "wave-physical"
sys.path[:0] = [str(WAVE),str(PHYS/"pareto/gate")]
from prepare_depth import bench, directory, generate, read, require, trial
from prepare import prepare
from screen import digest, dump

# A long period separates adjacent launches enough to assign each logic edge
# to an operand without guessing which in-flight word caused it.
CONFIG = {
    "hybrid": ("fw4_mid21", 1500, 4),
    "hybrid_slow": ("fw4_mid21", 8000, 2),
    "direct": ("fw4_direct", 1500, 4),
    "direct_slow": ("fw4_direct", 8000, 1),
    "registered": ("pipe4", 1780, 4),
    "registered_slow": ("pipe4", 8000, 4),
}


def monitors(info, cells):
    ff = set(info["launches"] + info["middles"] + info["captures"])
    pins = [name+"/Q" for name in info["launches"]]
    for name in info["middles"]+info["captures"]:
        pins.extend([name+"/D", name+"/Q"])
    logic = 0
    for name,(_,ports) in sorted(cells.items()):
        if name in ff:
            continue
        if re.fullmatch(r"d[01][01]_\d+_",name):
            pin, = {"X","Y"} & ports.keys()
            pins.append(f"{name}/{pin}")
            logic += 1
        elif name.startswith("wp_delay_"):
            # Keep the two chains that limit consumer pulse separation.
            if name.startswith(("wp_delay_94_","wp_delay_95_","wp_delay_584_")):
                pins.extend([name+"/A",name+"/X"])
    require(logic==952 and len(set(pins))==len(pins), "unrecognized gate graph")
    return pins


def stage(root, key, stream, select=monitors):
    layout, period, k = CONFIG[key]
    prefix = root/"stress.hex" if stream=="stress" else None
    token = root.name.rsplit("-",1)[1]
    name = f"flight_{key}_{stream}_{token}"
    if key=="hybrid":
        prepare(layout, name, [period], prefix)
    else:
        generate(layout,name,[f"tt:{period}"],k,prefix=prefix)
    gate = directory(name)
    info = read(gate/"manifest.json")
    base = directory(layout)
    for f in ("tt.sdf","cells.v","routed.v","timing.json"):
        require(digest(gate/f)==digest(base/f), "altered "+f)
    path=gate/"gate_tb.sv"
    timing=read(gate/"timing.json")
    require(bench(name,info,timing,gate)==path.read_text(), "unexpected bench")
    info["depth"]["probes"]=select(info,trial.inventory((gate/"routed.v").read_text()))
    path.write_text(bench(name,info,timing,gate))
    info["sha256"][path.name]=digest(path)
    dump(gate/"manifest.json",info)
    return gate


def measure(root, key, stream, gate):
    log = root/(gate.name+".log")
    with log.open("x") as f:
        run=subprocess.run([str(LAB/"scripts/cae.sh"),"wave-pareto",gate.name],
                           cwd=LAB,stdout=f,stderr=subprocess.STDOUT)
    found = re.search(r"^Local results in (.+)$",log.read_text(),re.M)
    result = dict(style=key, stream=stream, gate=gate.name, run=Path(found[1]).name if found else None,
                  status=run.returncode)
    if run.returncode==0:
        logs=Path(found[1])
        name="tt_"+str(CONFIG[key][1])
        trace=logs/(name+"_probe.log")
        require(trace.stat().st_size>0, "no probe records")
        result.update(trace_sha256=digest(trace), report_sha256=digest(logs/"pin_checks.json"),
                      manifest_sha256=digest(gate/"manifest.json"))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("case",nargs="+",choices=CONFIG)
    p.add_argument("--stream",choices=("standard","stress"),default="standard")
    p.add_argument("--stage",action="store_true")
    args=p.parse_args()
    require(len(args.case)==len(set(args.case)), "duplicate experiment")
    root=Path(mkdtemp(dir=LAB/"build",prefix="dispersion-flight-"))
    print(root,flush=True)
    if args.stream=="stress":
        data = subprocess.check_output([sys.executable,"-B",str(WAVE/"stress.py")],cwd=LAB)
        saved = read(directory("fw4_mid21_stress")/"manifest.json")["depth"]
        require(sha256(data).hexdigest()==saved["directed_sha256"], "stress inputs changed")
        (root/"stress.hex").write_bytes(data)
    results=[]
    for key in args.case:
        gate = stage(root,key,args.stream)
        if args.stage:
            continue
        result=measure(root,key,args.stream,gate)
        results.append(result)
        tmp=root/"results.tmp"
        dump(tmp,results)
        tmp.replace(root/"results.json")
        print(key,result["run"],result["status"],flush=True)
        if result["status"]:
            return result["status"]
    return 0


if __name__=="__main__":
    sys.exit(main())
