"""Add ideal branch ammeters to the directed dot bench at TT."""

import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "dot"))

import bench

CASES = ("logic", "cut10_logic", "full", "fanout2", "cut10")
WARM = 4


class Burst(bench.Case):
    @property
    def words(self):
        return bench.WORDS[-WARM:] + bench.WORDS + bench.WORDS[:1]


def group(key):
    for prefix, rail in (("Xg", "gates"), ("Xtx", "tx"), ("Xrx", "rx"),
                         ("Xb0_", "spine"), ("Xret_", "restart"),
                         ("Xp0_0_", "launch_tree"), ("Xp0_", "fast"),
                         ("Xread", "mid_rx"), ("Xput", "mid_tx"),
                         ("Xff", "flops"), ("Xrtx_", "mid_tree")):
        if key.startswith(prefix):
            return rail
    raise ValueError(f"unmetered instance {key}")


def design(case):
    d = bench.design(case)
    rails = set()
    lines = []
    probes = []
    for line in d["deck"].splitlines():
        if line.startswith("X"):
            key = line.split()[0]
            rail = group(key)
            rails.add(rail)
            if line.count(" vdd ") < 1:
                raise ValueError(f"missing supply on {key}")
            line = line.replace("vdd", f"dd_{rail}")
        elif line.startswith("V"):
            name, pin, ground, *_ = line.split()
            if (name != "Vdd" and name.lower() != "v"+pin) or ground != "0":
                raise ValueError(f"unexpected source {line}")
            probes.extend([f"i({name.lower()})", f"v({pin})"])
        elif "vdd" in line:
            raise ValueError(f"unexpected supply connection {line}")
        if line == ".control":
            for rail in sorted(rails):
                lines.append(f"Vs_{rail} vdd dd_{rail} 0")
                probes.append(f"i(vs_{rail})")
            for i in range(0, len(probes), 12):
                lines.append(".save " + " ".join(probes[i:i+12]))
        lines.append(line)
    d["deck"] = "\n".join(lines)+"\n"
    return d


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("cases", nargs="+", choices=CASES)
    parser.add_argument("--run", action="store_true", help="simulate each new deck after staging")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for name in args.cases:
        dest = args.out / name
        if dest.exists():
            parser.error(f"choose a new directory, {dest} exists")
        case = Burst(name)
        bench.stage(case, design(case), dest)
        print(f"Staged {dest}", flush=True)
        if args.run:
            bench.run.simulate(dest)
            print(f"Finished {dest}", flush=True)


if __name__ == "__main__":
    main()
