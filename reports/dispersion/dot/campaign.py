"""Run and reduce the dot-product controls in separate directories by stimulus."""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import tempfile

from analyze import archive, table
from bench import CASES, HERE, LAB, Case, execute, shuffled
from measures import build


class Stream(Case):
    @property
    def words(self):
        return tuple(int(w,16) for w in json.loads((HERE/"stimulus.json").read_text())["words"])

    @property
    def tag(self):
        return super().tag+"_stream"


@dataclass(frozen=True)
class Permutation(Case):
    seed: int = 0

    @property
    def tag(self):
        return f"shuffle{self.seed}"

    def active(self, g):
        return g["id"] in shuffled(self.seed)


NOMINAL = CASES + ("cut10", "cut10_logic", "shuffled")
CONTROLS = {
    "nominal": tuple(Case(n) for n in NOMINAL),
    "swap": (Case("swap_a"),Case("swap_b")),
    "swap_fine": (Case("swap_a",2.5),Case("swap_b",2.5)),
    "warm": tuple(Case(n,warm=True) for n in ("full","logic")),
    "shift": tuple(Case(n,shift=s) for n in ("full","logic","fanout2","cut10_logic")
                   for s in (-35,0,35)),
    "fine": tuple(Case(n,step=2.5) for n in ("off","original","full","logic","fanout2",
                                           "cut","cut_logic","cut10","cut10_logic")),
    "stream": tuple(Stream(n) for n in ("full","logic","fanout2","cut_logic","cut10_logic","cut10")),
    "random": tuple(Permutation("shuffled",seed=s) for s in range(8)),
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=["simulate","archive"])
    p.add_argument("groups",nargs="+",choices=CONTROLS)
    p.add_argument("--raw",type=Path)
    p.add_argument("--out",type=Path,help="destination for the reduced tables")
    args = p.parse_args()
    if args.mode=="archive" and not (args.raw and args.out):
        p.error("supply both --raw and --out when archiving")
    if args.mode=="simulate" and args.out:
        p.error("choose a directory for --raw when simulating")
    (LAB/"build").mkdir(exist_ok=True)
    folder = args.raw or Path(tempfile.mkdtemp(dir=LAB/"build",prefix="dispersion-dot-"))
    folder.mkdir(exist_ok=True,parents=True)
    print(folder, flush=True)
    for group in args.groups:
        cases = CONTROLS[group]
        if args.mode == "simulate":
            for case in cases:
                execute(case,folder)
            continue
        dest = args.out if group=="nominal" else args.out/group
        archive(folder,dest,cases)
        for filename, data in build(dest):
            if data:
                (dest/filename).write_bytes(table(data))


if __name__ == "__main__":
    main()
