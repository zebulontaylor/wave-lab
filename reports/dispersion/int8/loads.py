"""Isolate the error in the relay's load interpolation at each of the 156 X pins."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
sys.path.insert(0, str(LAB.parent/"wave-physical"))
from surfing.single_rail.generic_schedule import relay_timing
from surfing.single_rail.pulse_cell import probe

QUANTITIES = ("rise", "reset", "ready", "low", "rise_slew", "fall_slew")


def relays():
    with (HERE/"relays.csv").open() as f:
        return list(csv.DictReader(f))


def sample(load, result):
    highs = [slot for slot in result["slots"] if "rise_ps" in slot]
    lows = [slot for slot in result["slots"] if "rise_ps" not in slot]
    if len(highs) != 2 or len(lows) != 2:
        raise ValueError("expected two ones and two zeros")
    data = dict(zero_peak_v=max(slot["peak_v"] for slot in lows))
    for key, estimate in zip(QUANTITIES, relay_timing(load), strict=True):
        value = max(slot[key+"_ps"] for slot in highs)
        data[key+"_ps"] = value
        data[key+"_error_ps"] = round(value-estimate,4)
    return data


def summarize(dest):
    source = json.loads((dest/"probe.json").read_bytes())
    original = json.loads((probe.HERE/"probe.json").read_bytes())
    for field in ("period_ps","fast_width_ps","eval_width_ps","fast_lead_ps","words","cell_sha256"):
        if source[field]!=original[field]:
            raise ValueError(f"new probe changes {field}")
    for load, row in original["loads_ff"].items():
        if source["loads_ff"][load]!=row:
            raise ValueError(f"probe control changed at {load} fF")
    table = []
    for r in relays():
        load = float(r["load_ff"])
        key = str(load) if load not in probe.LOADS or not load.is_integer() else str(int(load))
        item = source["loads_ff"][key]
        path = dest/(key+".dat")
        if item != probe.measure(path):
            raise ValueError(f"changed waveform at {load} fF")
        out = {k:r[k] for k in ("pe","stage","relay","load_ff","extrapolated")}
        out.update(sample(load,item))
        out["samples_sha256"] = sha256(path.read_bytes()).hexdigest()
        table.append(out)
    with (dest/"loads.csv").open("w",newline="") as f:
        w = csv.DictWriter(f,fieldnames=table[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(table)
    for key in ("rise","ready","reset","low"):
        errors = [r[key+"_error_ps"] for r in table]
        print(key,"difference (ps)",min(errors),max(errors))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--replay",type=Path)
    args = p.parse_args()
    if args.replay:
        dest = args.replay
    else:
        (LAB/"build").mkdir(exist_ok=True)
        dest = Path(tempfile.mkdtemp(dir=LAB/"build",prefix="dispersion-loads-"))/"probe"
        print(dest,flush=True)
        loads = sorted(set(probe.LOADS).union(float(r["load_ff"]) for r in relays()))
        probe.LOADS = loads
        probe.probe(dest)
    summarize(dest)
