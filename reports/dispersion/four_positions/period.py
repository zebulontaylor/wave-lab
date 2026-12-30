"""Test the two edges of the observed four-cycle direct receiver window."""

import argparse
import csv
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import mkdtemp

from repeat import LAB, PHYS, HERE, digest, directory, generate, pairs, read, replicate, require

CORNER = "tt"
BASE = 1500
TEST = (1502, 1508, 1516, 1518)


def predict():
    """With fixed data times, each extra ps grants 4 ps of setup and costs 3 ps of hold."""
    with (HERE/"margins.csv").open() as f:
        selected = [r for r in csv.DictReader(f) if r["style"]=="direct" and r["source"]=="10"
                    and r["stream"]=="standard"]
    first = {side:min((r for r in selected if r["side"]==side),key=lambda r:int(r["slack_fs"]))
             for side in ("setup","hold")}
    return {str(period):{side:int(first[side]["slack_fs"])+1000*(period-BASE)*rate
                         for side,rate in [("setup",4),("hold",-3)]} for period in (BASE,*TEST)}


def run():
    root=Path(mkdtemp(dir=LAB/"build",prefix="dispersion-four-clocks-"))
    print(root,flush=True)
    name="position_clocks_"+root.name.rsplit("-",1)[1]
    words = replicate(pairs.load()["standard"]["inputs"],2)
    prefix=root/"dot10.hex"
    prefix.write_text("".join(f"{w:016x}\n" for w in words[16:]))
    generate("fw4_direct",name,[f"tt:{t}" for t in TEST],4,prefix=prefix)
    predictions=predict()
    (root/"predictions.json").write_text(json.dumps(predictions,indent=2)+"\n")
    log=root/"cae.log"
    with log.open("x") as f:
        task=subprocess.run([str(LAB/"scripts/cae.sh"),"wave-pareto",name],cwd=LAB,stdout=f,
                            stderr=subprocess.STDOUT)
    found=re.search(r"^Local results in (.+)$",log.read_text(),re.M)
    item=dict(bench=name,run=Path(found[1]).name if found else None,status=task.returncode)
    (root/"run.json").write_text(json.dumps(item,indent=2)+"\n")
    print(item)
    return task.returncode


if __name__=="__main__":
    sys.exit(run())
