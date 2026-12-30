"""Build a four-cycle tile test with the same two-wave age on both sides of the cut."""
import argparse
from pathlib import Path
import sys

PHYS = Path(__file__).resolve().parents[3] / "wave-physical"
sys.path.insert(0, str(PHYS / "pareto/gate"))
from prepare_depth import bench, directory, generate, read, require
from screen import digest, dump


def prepare(layout, name, periods, directed, corner="tt", offset=0):
    source = directory(layout)
    info = read(source / "manifest.json")
    require(info["top"] == "tiledcompact_pipe" and info["middles"], "expected a midpoint bank")
    # A D-to-Q transition resets the age. Every output path must cross the bank once.
    from gate.trial import inventory
    cells = inventory((source / "routed.v").read_text())
    drivers = {con[p]: n for n, (_, con) in cells.items() for p in ("X", "Y", "Q") if p in con}
    stages = {n: 0 for n in info["launches"]}
    stages.update({n: 2 for n in info["middles"]})

    def age(net):
        driver = drivers[net]
        if driver not in stages:
            ages = {age(w) for p, w in cells[driver][1].items() if p not in ("X", "Y")}
            require(len(ages) == 1, f"mixed ages at {driver}")
            stages[driver], = ages
        return stages[driver]

    for bank, expected in [("middles", 0), ("captures", 2)]:
        for n in info[bank]:
            require(age(cells[n][1]["D"]) == expected, f"unexpected input age at {n}")
    generate(layout, name, [f"{corner}:{t}" for t in periods], 4, prefix=directed,
             phase_ps=offset, midpoint_phase=True)
    out = directory(name)
    data = read(out / "manifest.json")
    depth = data["depth"]
    require(depth["nominal"] == 2 and set(depth["middle_stages"]) == {1}, "expected two sections")
    width = len(info["middles"])
    depth.update(middle_stages=[2] * width, section_cycles=[2, 2], stage_widths=[64, 0, width, 0, 40])
    path = out / "gate_tb.sv"
    path.write_text(bench(name, data, read(out / "timing.json"), out))
    data["sha256"][path.name] = digest(path)
    dump(out / "manifest.json", data)
    print("K=4 bank widths by edge", depth["stage_widths"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("layout")
    cli.add_argument("name")
    cli.add_argument("periods", type=int, nargs="+")
    cli.add_argument("--directed", type=Path)
    cli.add_argument("--corner", choices=("tt", "ff", "ss"), default="tt")
    cli.add_argument("--offset", type=int, default=0, help="ideal midpoint clock shift in ps")
    args = cli.parse_args()
    prepare(args.layout, args.name, args.periods, args.directed, args.corner, args.offset)
