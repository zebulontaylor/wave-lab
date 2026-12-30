"""Balance each side of a routed compact tile cut for two overlapping waves."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

LAB = Path(__file__).resolve().parents[2]
PHYS = LAB.parent / "wave-physical"
TRIALS = PHYS / "build/trials"
TOP = "tiledcompact_pipe"
sys.path[:0] = [str(LAB.parent / "wave-eda"), str(PHYS / "scripts"), str(PHYS)]
import screen
import trial
from balance import physical
from balance.pareto import optimize, local
from balance.mixed import pulse_bound
from timing.window import solve

TT = screen.CORNERS[0]
LIBS = {c: Path(os.environ["SKY130HD"]) / f"{screen.PREFIX}{c}.lib" for c in screen.CORNERS}
RTL = LAB.parent / "wave-array/rtl"
SOURCES = [RTL / "tiledcompact.sv", RTL / "dot4compact.sv"]


def graph(name, out, corner=TT):
    """Treat every midpoint D as a receiver and its Q as an independent launch."""
    root = TRIALS / name
    route = root / "route" / TOP
    mapping = root / TOP
    layout = trial.read(route / "trial.json")
    for f in (mapping / "mapped.json", mapping / "mapped.v", route / "routed.spef",
              route / "routed.v", LIBS[corner], route / "timing.json"):
        if screen.digest(f) != layout["sha256"][f.name]:
            raise ValueError(f"changed physical input {f}")
    cells = trial.read(mapping / "mapped.json")["modules"][TOP]["cells"]
    drivers, loads = {}, {}
    logic = set()
    for inst, cell in cells.items():
        ff = cell["type"].startswith(screen.PREFIX + "dfxtp_")
        for pin, (net,) in cell["connections"].items():
            if pin == "CLK":
                continue
            path = inst + "/" + pin
            if cell["port_directions"][pin] == "output":
                drivers[net] = path
                if not ff:
                    logic.add(path)
            else:
                loads[path] = net
    wires = {p: drivers[n] for p, n in loads.items() if n in drivers}
    launches = {v for v in wires.values() if v.endswith("/Q")}
    captures = {k for k in wires if k.endswith("/D")}
    n, m, mid = layout["bits"]
    if (len(launches), len(captures)) != (n + mid, m + mid):
        raise ValueError("bank counts differ from the route")
    work = out / corner
    work.mkdir(parents=True, exist_ok=True)
    screen.run(["sta", "-no_init", "-exit", str(PHYS / "scripts/measure.tcl")], work, "sta.log",
               TOP=TOP, NETLIST=str(route / "routed.v"), LIB=str(LIBS[corner]),
               PARASITICS=str(route / "routed.spef"), INTERNAL="1")
    physical.check_annotation(work / "parasitics.rpt")
    if screen.digest(work / "paths.tsv") != screen.digest(route / corner / "paths.tsv"):
        raise ValueError("path report changed")
    data = next(c for c in trial.read(route / "timing.json")["corners"] if c["name"] == corner)
    data["internal"] = screen.internals(work / "internal.tsv", logic, 20)
    arcs = physical.arcs(route, TOP, LIBS[corner])
    return physical.graph(out, data, 20, (launches, captures, logic, wires), arcs)


def plan(name, out, period, margin):
    g = graph(name, out / "sta")
    cfg = {"seed": name, "target_ps": period, "margin_ps": margin}
    # No negative library margin may extend a digital capture window.
    g.endpoints = {k: (lat, max(0, s), max(0, h)) for k, (lat, s, h) in g.endpoints.items()}
    cfg["continuous_ps"] = optimize.continuous(g, 2)[0]
    best, _ = optimize.continuous(g, 2, period, stage=200, maximize_margin=True)
    cfg["max_reserve_ps"] = best
    print(cfg, flush=True)
    reserve = min(margin, int(best) - 1)
    _, delays = optimize.continuous(g, 2, period, margin=reserve, pulse_margin=reserve, stage=200)
    changes = optimize.quantize(g, delays, period, reserve, calibrated=True)
    p = dict(top=TOP, mapped_sha256=screen.digest(TRIALS / name / TOP / "mapped.v"), edits=changes)
    cfg.update(delay_cells=sum(e["count"] for e in changes), checks=local.recheck(g, p, 2))
    print(cfg)
    screen.dump(out / "plan.json", p)
    screen.dump(out / "estimate.json", cfg)


def route(name, dest, out):
    base = TRIALS / name / TOP
    common = trial.read(base / "tile_map.json")
    build = TRIALS / dest
    folder = build / TOP
    counts = tuple(trial.read(build.parent / name / "route" / TOP / "trial.json")["bits"])
    width = common.get("midpoint_bits") or 4 * common["width_per_dot"]
    proof = common["rtl_equivalence"]
    if (counts != (64, 40, width) or proof["registers"] != sum(counts)
            or common.get("pipeline_cycles", 2) != 2 or not proof["equivalent"]
            or proof["mapped_sha256"] != screen.digest(base / "mapped.v")):
        raise ValueError("expected a proved two-stage mapping")
    folder.mkdir(parents=True, exist_ok=False)
    for file in ("mapped.json", "mapped.v", "tile_map.json"):
        shutil.copyfile(base / file, folder / file)
    trial.balance(folder, TOP, out / "plan.json", LIBS[TT])
    args = SimpleNamespace(guard_ps=20, uncertainty_ps=20, launch_clock_stages=0, routed=False)
    for routed in (False, True):
        if routed:
            subprocess.run([PHYS / "route/run.sh", "--top", TOP], check=True,
                           env=dict(os.environ, WAVE_BUILD_DIR=str(build), WAVE_CORE_UM="260",
                                    WAVE_CLOCK_PORT="clk", WAVE_LAUNCH_STAGES="0"))
        args.routed = routed
        screen.screen(args, "tiledcompact", "pipe", LIBS, build=build, source=SOURCES[0],
                      expected_counts=counts, remap=False, extra_rtl=SOURCES[1:])
    # The standard manifest checks each registered section in a single cycle.
    # Compute the two-wave bounds independently in measure().
    trial.finalize(build, TOP, SOURCES, LIBS, 260, counts, pipeline_cycles=2)


def measure(name, out):
    data = {}
    layout = trial.read(TRIALS / name / "route" / TOP / "trial.json")
    for corner in screen.CORNERS:
        g = graph(name, out / "extracted", corner)
        g.endpoints = {k: (lat, max(0, s), max(0, h)) for k, (lat, s, h) in g.endpoints.items()}
        window = solve(dict(uncertainty_ps=20, corners=[g.estimate([])]), 2)
        pulse = pulse_bound(g)
        clock = layout["windows"][corner]["pulse_floor_ps"]
        lo = max(window["min_period_ps"], clock, pulse["min_period_ps"])
        hi = window["max_period_ps"]
        data[corner] = dict(lo=lo, hi=hi, clock=clock, pulse=pulse, window=window)
        print(corner, lo, hi, "clock", clock, "pulse", pulse["min_period_ps"], flush=True)
    screen.dump(out / "bounds.json", data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "route", "measure"))
    parser.add_argument("source", choices=("pipe2d", "compact_cut15"))
    parser.add_argument("dest")
    parser.add_argument("--period", type=int, default=1500)
    parser.add_argument("--margin", type=int, default=220)
    args = parser.parse_args()
    out = LAB / "build/four_wave" / args.dest
    if args.action == "plan":
        out.mkdir(parents=True, exist_ok=True)
        plan(args.source, out, args.period, args.margin)
    elif args.action == "route":
        route(args.source, args.dest, out)
    else:
        measure(args.dest, out)
