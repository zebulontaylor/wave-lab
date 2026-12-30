"""Export independent TT gate benches and run each one using the lab CAE launcher."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

LAB = Path(__file__).resolve().parents[3]
PHYSICAL = LAB.parent / "wave-physical"
PERIOD = 3444
PLAIN = ("cut", "compact_mix2", "csa5", "csax_low3", "csax_low", "csax_group_mux_mix")
MIXED = ("csax_latchleanfix", "csax_fallpad", "csax_latchpad")
EXTRA = {"cut": ("ff:2100:2", "ss:16000:2"),
         "compact_mix2": ("tt:3100:2", "ff:2000:2", "ss:12000:2")}


@contextmanager
def physical_lock():
    with open("/tmp/wavepipe-csa-explore.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def export(root, trial):
    folder = PHYSICAL/"build/trials"/trial/"route"
    route, = (p for p in folder.iterdir() if p.is_dir())
    name = trial + "_matched_" + root.name.rsplit("-",1)[1]
    gate = PHYSICAL / "build/gate" / name
    if gate.exists():
        raise FileExistsError(gate)
    if trial in PLAIN:
        args = ["gate/trial.py", str(route), name, f"tt:{PERIOD}:2", *EXTRA.get(trial,())]
    else:
        # The storage exporter serializes its own STA runs and records midpoint probes.
        args = ["csa_explore/gates/prepare.py", trial.removeprefix("csax_"), name,
                "--trial", trial, "--tt", str(PERIOD)]
    print(f"Exporting {gate}", flush=True)
    with (root/(name+".export.log")).open("x") as f:
        subprocess.run([sys.executable, "-B", *args], cwd=PHYSICAL, stdout=f,
                       stderr=subprocess.STDOUT, check=True)
    return gate


def validate(root, gate):
    path=root / (gate.name+".cae.log")
    print("Running",gate.name,flush=True)
    with path.open("x") as f:
        result = subprocess.run([str(LAB/"scripts/cae.sh"), "wave-gate",gate.name],
                                cwd=LAB,stdout=f,stderr=subprocess.STDOUT)
    log = re.search(r"^Local results in (.+)$",path.read_text(),re.MULTILINE)
    logs = log[1] if log else None
    print(gate.name,logs,"exit",result.returncode,flush=True)
    return dict(gate=str(gate),logs=logs,status=result.returncode)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design",nargs="*",help="default to all nine layouts")
    selected = parser.parse_args().design or list(PLAIN+MIXED)
    if not os.environ.get("SKY130HD"):
        parser.error("set SKY130HD to the SKY130 HD Liberty directory")
    if len(set(selected))!=len(selected) or not set(selected)<=set(PLAIN+MIXED):
        parser.error("choose unique layouts from "+", ".join(PLAIN+MIXED))
    (LAB/"build").mkdir(exist_ok=True)
    root=Path(tempfile.mkdtemp(prefix="dispersion-matched-",dir=LAB/"build"))
    print(root, flush=True)
    results, gates = {},{}
    with physical_lock():
        for trial in selected:
            if trial in PLAIN:
                gates[trial] = export(root,trial)
    for trial in selected:
        gate = gates[trial] if trial in gates else export(root,trial)
        results[trial]=validate(root,gate)
        tmp=root/"cases.tmp"
        tmp.write_text(json.dumps(results,indent=2)+"\n")
        tmp.replace(root/"cases.json")
    return next((v["status"] for v in results.values() if v["status"]),0)


if __name__=="__main__":
    sys.exit(main())
