"""Drive the routed carry-save dot with the same operands and extracted RC for each fork."""

import argparse
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
PHYSICAL = LAB.parent / "wave-physical"
ASSIST = PHYSICAL / "csa_explore/cell/assist.spice"

POWER = {"VPB":"vdd", "VPWR":"vdd", "VGND":"0", "VNB":"0"}
STYLES = ("original", "fixed", "cap20", "boost4c20", "boost4c32", "latch", "delay", "two_delays")
FORK = "_493_:Y"
OTHER = "_492_:X"
SUPPLY = 1.8


@dataclass(frozen=True)
class Run:
    style: str
    step_ps: float = 5
    period_ps: int = 6000
    open_ps: int = 1600
    close_ps: int = 3200

    @property
    def name(self):
        return f"{self.style}_{self.period_ps}_{self.open_ps}_{self.close_ps}_{self.step_ps:g}"

    def launches(self, n):
        return [1500+i*self.period_ps for i in range(n+1)]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def source(name, pin, initial, events, slew=100):
    """Use identical 20–80% linear ramps at the input pins, clock and assist control."""
    level = int(initial)
    lines = [f"V{name} {pin} 0 PWL(0 {level * SUPPLY:g}"]
    end = 0
    for time, value in events:
        if value == level:
            continue
        start, stop = time-slew/1.2, time+slew/1.2
        if start <= end:
            raise ValueError(f"overlapping input ramps at {name}")
        lines.append(f"+ {start:.6f}p {level * SUPPLY:g} {stop:.6f}p {value * SUPPLY:g}")
        level, end = value, stop
    lines[-1] += ")"
    return lines


def instance(name, kind, pins, ports):
    if set(pins) != set(ports[kind]):
        raise ValueError(f"wrong connections on {name}, {pins.keys()} vs {ports[kind]}")
    return " ".join(["X"+name, *(pins[p] for p in ports[kind]), kind])


def inserted(style, pin, out, ports):
    """Keep the long original wire on the inserted output. The new input is local."""
    prefix = "main" if pin == FORK else "aux"
    raw, near = prefix+"_src", prefix+"_d"
    parts = [f"R{prefix}link {raw} {near} 2", f"C{prefix}link {near} 0 0.15f"]
    probes = {pin+"@source":raw, pin+"@in":near}
    if style == "latch":
        parts.append(instance(prefix+"cell", "dlxtn_1", POWER | {"D":near,"GATE_N":"gate_n","Q":out}, ports))
    elif style in ("delay", "two_delays"):
        parts.append(instance(prefix+"cell", "dlygate4sd3_1", POWER | {"A":near,"X":out}, ports))
    else:
        weak = style.startswith("boost")
        parts.extend([f"Xdrive {near} mid vdd invert" + (" wn=0.42 wp=0.64" if weak else ""),
                      f"Xrestore mid {out} vdd invert"])
        if style != "fixed":
            parts.append("Cmid mid 0 " + ("32f" if style=="boost4c32" else "20f"))
        if weak:
            parts.append("Xgate gate_n gate_p vdd invert")
            parts.extend(f"Xfinger{i} {near} gate_n gate_p mid vdd finger" for i in range(4))
            probes["enable"] = "gate_p"
        probes["internal"] = "mid"
    return parts, probes


def circuit_deck(run, words, ports, wiring):
    instances, names, wires = wiring
    if not words or words[0] != 0 or run.style not in STYLES:
        raise ValueError("start with a zero word and a known fork style")
    if not (0 < run.open_ps < run.close_ps <= run.period_ps and run.step_ps > 0):
        raise ValueError(run)
    roots = run.launches(len(words))
    period = run.period_ps
    stop = roots[-1]+period
    parts = ["Extracted carry-save dot at 1.8 V and 25 C", ".option scale=1u klu", ".temp 25",
             ".param sky130_fd_pr__nfet_01v8__dlc_rotweak=0 sky130_fd_pr__pfet_01v8__dlc_rotweak=0",
             '.include "models.spice"', '.include "and.spice"', '.include "hd.spice"',
             '.include "assist.spice"', f"Vdd vdd 0 {SUPPLY}"]
    clocks = [(t+offset,level) for t in roots for offset,level in ((0,1),(period/2,0))]
    parts.extend(source("clk",names["clk"],0,clocks))
    for i in range(32):
        pin = f"{'ab'[i//16]}[{i%16}]"
        transitions = [(t-period/2,(word>>i)&1) for word,t in zip(words[1:],roots[1:-1],strict=True)]
        parts.extend(source(f"input{i}",names[pin],0,transitions))
    for i in range(10):
        parts.append(f"Cout{i} {names[f'sum[{i}]']} 0 6f")

    rewired = {}
    probes = {"clk":names["clk"]}
    if run.style in ("latch", "boost4c20", "boost4c32"):
        edges = [(t+offset,level) for t in roots[:-1] for offset,level in ((run.open_ps,0),(run.close_ps,1))]
        parts.extend(source("gate","gate_n",1,edges))
        probes["gate_n"] = "gate_n"
    if run.style != "original":
        pins = [FORK,OTHER] if run.style == "two_delays" else [FORK]
        for pin in pins:
            added, extra = inserted(run.style, pin, names[pin], ports)
            parts.extend(added)
            probes.update(extra)
            rewired[pin] = extra[pin+"@source"]

    for name, (kind, mapping) in sorted(instances.items()):
        connections = {}
        for port in ports[kind]:
            key = f"{name}:{port}"
            if port in POWER:
                connections[port] = POWER[port]
            else:
                connections[port] = rewired.get(key, names[key])
                if (port in ("X","Y","Q") and port in mapping) or kind=="dfxtp_1":
                    probes[key] = names[key]
                if name in ("_491_", "_492_", "_493_", "_494_", "_495_", "_496_", "_497_", "_498_", "_501_"):
                    probes[key] = names[key]
        if not set(mapping) <= connections.keys():
            raise ValueError(f"{name}: unmodeled pins")
        parts.append(instance(name, kind, connections, ports))
    parts.extend(wires)
    signals = sorted(set(probes.values()))
    for i in range(0,len(signals),18):
        parts.append(".save " + " ".join(f"v({node})" for node in signals[i:i+18]))
    parts.extend([".control","set num_threads=1",f"tran {run.step_ps:g}p {stop}p 0 {run.step_ps:g}p",
                  "write trace.raw all","rusage all","quit",".endc",".end",""])
    meta = dict(parameters=asdict(run), inputs=list(words), roots_ps=roots,
                stop_ps=stop, probes=probes, vdd=SUPPLY)
    return "\n".join(parts), meta


def stage(run, root, n=None):
    import cells
    import vectors
    import wiring

    dest = root / run.name
    dest.mkdir(parents=True, exist_ok=False)
    ports = cells.stage(dest)
    shutil.copyfile(ASSIST, dest/"assist.spice")
    text, meta = circuit_deck(run, vectors.words()[:n], ports, wiring.circuit())
    (dest/"run.sp").write_text(text)
    meta["sha256"] = {p.name:digest(p) for p in sorted(dest.glob("*.spice"))+[dest/"run.sp"]}
    (dest/"inputs.json").write_text(json.dumps(meta,indent=2)+"\n")
    return dest


def execute(dest):
    print("Running",dest,flush=True)
    with (dest/"run.log").open("xb") as log:
        subprocess.run(["ngspice","-b","-n","run.sp"],cwd=dest,stdout=log,
                       stderr=subprocess.STDOUT,check=True)
    log = (dest/"run.log").read_text()
    if "Error:" in log or "aborted" in log.lower() or not (dest/"trace.raw").exists():
        raise RuntimeError(f"check {dest}/run.log")
    return digest(dest/"trace.raw")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("style", choices=STYLES, nargs="+")
    p.add_argument("--step", type=float, default=5)
    p.add_argument("--period", type=int, default=6000)
    p.add_argument("--open", type=int, default=1600)
    p.add_argument("--close", type=int, default=3200)
    p.add_argument("--words", type=int)
    p.add_argument("--out", type=Path)
    p.add_argument("--stage", action="store_true")
    args = p.parse_args()
    (LAB/"build").mkdir(exist_ok=True)
    root = args.out or Path(tempfile.mkdtemp(prefix="dispersion-fork-",dir=LAB/"build"))
    for style in args.style:
        run = Run(style,args.step,args.period,args.open,args.close)
        folder = stage(run,root,args.words)
        print(folder,flush=True)
        if not args.stage:
            print(execute(folder),flush=True)


if __name__ == "__main__":
    main()
