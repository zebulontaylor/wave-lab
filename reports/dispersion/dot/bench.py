"""Run matched SKY130 dot products on the eight directed words."""

import argparse
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache, partial
from hashlib import sha256
from pathlib import Path
from random import Random
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
PHYS = LAB.parent / "wave-physical"
sys.path.insert(0, str(PHYS))

from surfing import sweep
from surfing.pulses.sizing import tapered
from surfing.reference import hd
from surfing.tile import run, witness
from surfing.tile.trace import read_raw
from surfing.tree.tree import distribute

WORDS = tuple(w for _, _, group in witness.WINDOWS["dot4"] for w in group)
JOIN_WORDS = (0, 0xffffffff, 0xdbfaffbd, 0x4e4c2e36, 0, 0xffffffff, 0xf7ff02e7, 0xb7ce99ff)
GRAPH = run.graph.build("dot4")
FANOUT = Counter(i for g in GRAPH["nodes"] for i in g["args"])
CUT = 8
PERIOD, RISE, CAPTURE, LEAD = 1000, 200, 1500, 170
CASES = ("original", "full", "off", "logic", "fanout2", "cut", "cut_off", "cut_logic")
EXTRA = ("shuffled", "swap_a", "swap_b", "cut10", "cut10_logic")
UNASSISTED = {
    "swap_a": {432,433,440,442,443,444,445,453,464,466,474},
    "swap_b": {430,432,440,442,443,444,445,453,464,466,474},
}


@lru_cache(None)
def shuffled(seed=471):
    rng = Random(seed)
    mask = set()
    for j in range(1, GRAPH["depth"]+1):
        cells = [g for g in GRAPH["nodes"] if g["level"] == j]
        count = sum(g["op"] != "sbuf" for g in cells)
        mask.update(rng.sample([n["id"] for n in cells], count))
    return frozenset(mask)


SHUFFLED = shuffled()


@dataclass(frozen=True)
class Case:
    name: str
    step: float = 5
    shift: int | None = None
    warm: bool = False

    @property
    def words(self):
        burst = JOIN_WORDS if self.name in UNASSISTED else WORDS
        return burst[-2:]+burst+burst[:1] if self.warm else burst

    @property
    def tag(self):
        label = self.name if self.shift is None else f"{self.name}_tx{self.shift:+d}"
        if self.warm:
            label += "_warm"
        return label if self.step == 5 else f"{label}_{self.step:g}ps"

    @property
    def cut(self):
        return self.name.startswith("cut")

    @property
    def cut_level(self):
        return 10 if self.name.startswith("cut10") else CUT

    @property
    def bank(self):
        return [g["id"] for g in GRAPH["nodes"] if g["level"] == self.cut_level]

    @property
    def read(self):
        return 2*CAPTURE if self.cut else 2*PERIOD

    @property
    def roots(self):
        return [RISE + PERIOD*i for i in range(len(self.words))]

    def active(self, g):
        mask = self.name.removeprefix("cut_").removeprefix("cut10_")
        if mask == "logic":
            return g["op"] != "sbuf"
        if mask == "fanout2":
            return FANOUT[g["id"]] == 2
        if mask == "shuffled":
            return g["id"] in SHUFFLED
        if mask in UNASSISTED:
            return g["id"] not in UNASSISTED[mask]
        return mask != "off"


def split(depth, prefix, short, wn, case):
    """Give the second region its own pulse shapers, indexed from the new TX."""
    upstream = tapered(case.cut_level+1, prefix=prefix, short=short, wn=wn)
    downstream = tapered(depth-case.cut_level, root="restart", prefix="ret_", short=short, wn=wn)
    downstream = re.sub(r"\bret_(\d+)\b", lambda m: f"{prefix}{case.cut_level+int(m[1])}" if int(m[1]) else m[0],
                        downstream)
    tree, _ = distribute("ret_0", "rtx_", [f"cmd{i}" for i in case.bank], 64, tx=True)
    return upstream + downstream + tree


def registers(case):
    clocks = [r+CAPTURE for r in case.roots]
    second = [t+LEAD for t in clocks]
    lines = ['.include "hd.spice"', sweep.source("mid", "mid 0", clocks, PERIOD/2),
             sweep.source("restart", "restart 0", second, PERIOD/2),
             ".save v(mid) v(restart) v(ret_0) v(clear)"]
    for i in case.bank:
        lines.extend([f"Xread{i} t{i} n{i} clear md{i} vdd surf_rx",
                      f"Cmd{i} md{i} 0 6f",
                      f"Xff{i} mid md{i} 0 0 vdd vdd mq{i} dfxtp_1",
                      f"Cmq{i} mq{i} 0 1f",
                      f"Xput{i} mq{i} cmd{i} rt{i} rn{i} vdd surf_tx",
                      f"Crt{i} rt{i} 0 1f", f"Crn{i} rn{i} 0 1f",
                      f".save v(md{i}) v(mq{i}) v(cmd{i}) v(rt{i}) v(rn{i})"])
    return lines


def shift_launch(case, d):
    """Drive the TX tree from an independent copy of the launch pulse shaper."""
    deck = d["deck"]
    loads = []
    for i in (0,1):
        key = f"Xp0_0_b{i} b0_0 "
        if deck.count(key) != 1:
            raise ValueError("unexpected input distributor")
        deck = deck.replace(key, key.replace(" b0_0 ", " launch_0 "))
        # Each original branch drove four 9 fF leaf inputs and four 25 µm lines.
        loads.extend([f"Xdummy{i} b0_0 du{i} vdd inv wn=2.3", f"Cdu{i} du{i} 0 50.8128f"])
    clock = sweep.source("inputclk", "inputclk 0", [t+case.shift for t in case.roots], PERIOD/2)
    replica = tapered(3, root="inputclk", prefix="launch_", short=True, wn=1.15)
    extra = [clock, replica, *loads, "Caux1 launch_1 0 17f", "Caux2 launch_2 0 17f",
             ".save v(inputclk) v(launch_0)"]
    d["deck"] = deck.replace(".control", "\n".join(extra + [".control"]))


def design(case):
    if case.name not in CASES+EXTRA:
        raise ValueError(case.name)
    step = int(case.step) if case.step == int(case.step) else case.step
    options = dict(words=list(case.words), step=step, period=PERIOD, rise=RISE)
    if case.cut:
        d = run.design("dot4", **options, spine_builder=partial(split,case=case), wn=1.15,
                       stop=case.roots[-1]+case.read+400)
    else:
        version = "v1" if case.name == "original" else "repair"
        d = run.variant("dot4", version, **options, assist=case.name != "off")
    if case.shift is not None:
        shift_launch(case, d)
    if case.name in ("original", "full", "off"):
        return d
    nodes = {f'Xg{g["id"]}':g for g in GRAPH["nodes"]}
    lines = []
    for line in d["deck"].splitlines():
        key = line.partition(" ")[0]
        if key in nodes:
            g = nodes.pop(key)
            i = g["id"]
            tokens = line.split()
            if tokens[-5] != f"f{i}":
                raise ValueError(f"unexpected FAST pin on {key}")
            if not case.active(g):
                tokens[-5] = "0"
                lines.append(f"Cpadf{i} f{i} 0 3f")
            if case.cut and g["level"] == case.cut_level+1:
                for k, token in enumerate(tokens[1:-5], start=1):
                    if int(token[1:]) not in case.bank:
                        raise ValueError(f"bypass across cut at {key}")
                    tokens[k] = "r" + token
            line = " ".join(tokens)
        if case.cut and key.startswith("Cwire") and re.fullmatch(r"Cwire[tn]\d+", key):
            if int(key[6:]) in case.bank:
                line = line.removesuffix("1f") + "3f"
        if case.cut and line == ".control":
            lines.extend(registers(case))
        lines.append(line)
    if nodes:
        raise ValueError("missing gates")
    d["deck"] = "\n".join(lines)+"\n"
    return d


def stage(case, d, dest):
    run.stage_deck(d, dest)
    if case.cut:
        ports = hd.stage(dest, "tt")
        if ports["dfxtp_1"] != "CLK D VGND VNB VPB VPWR Q".split():
            raise ValueError("unexpected flip-flop pin order")


def inputs(path):
    return {p.name:sha256(p.read_bytes()).hexdigest()
            for p in sorted(path.glob("*.spice")) + [path/"run.sp"]}


def execute(case, out):
    dest = out / case.tag
    d = design(case)
    if dest.exists():
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            stage(case, d, Path(tmp))
            if inputs(dest) != inputs(Path(tmp)):
                raise ValueError(f"different inputs under {dest}")
        if (dest/"trace.raw").exists() and (dest/"run.log").read_text().strip().endswith(" done"):
            read_raw(dest/"trace.raw", d["source"]["stop_ps"])
            print(f"Reusing {dest}", flush=True)
            return
    else:
        stage(case, d, dest)
    print(f"Running {dest}", flush=True)
    run.simulate(dest)
    read_raw(dest/"trace.raw", d["source"]["stop_ps"])
    print(f"Finished {dest}", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cases", choices=CASES+EXTRA, nargs="+")
    p.add_argument("--out", type=Path)
    p.add_argument("--step", type=float, default=5)
    p.add_argument("--shift", type=int, choices=(-35,0,35), nargs="+")
    p.add_argument("--warm", action="store_true", help="prepend the last two words and append the first")
    args = p.parse_args()
    (LAB/"build").mkdir(exist_ok=True)
    folder = args.out or Path(tempfile.mkdtemp(dir=LAB/"build", prefix="dispersion-dot-"))
    if args.step <= 0:
        p.error("time step must be positive")
    for name in args.cases:
        for shift in args.shift or [None]:
            execute(Case(name, args.step, shift, args.warm), folder)
