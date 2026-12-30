"""Replay the compact dot schedules and enumerate complete cuts by logic depth."""

import argparse
from bisect import bisect_left
from collections import defaultdict
import csv
from graphlib import TopologicalSorter
import gzip
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
PHYSICAL = ROOT / "wave-physical"
PIPE = PHYSICAL / "pareto/pipeline"
RTL = ROOT / "wave-array/rtl/dot4compact.sv"
TT = "tt_025C_1v80"
MANUAL = "compact_cut15"
sys.path[:0] = [str(PIPE), str(PHYSICAL / "scripts")]
from tile_map import replicate


def checked(data, digest, label):
    if sha256(data.encode()).hexdigest() != digest:
        raise ValueError(f"changed {label}")
    return json.loads(data)


def inputs(trials=None):
    """The exact JSON text retains the original map hashes and cell order."""
    stages = json.loads((PIPE / "stages.json").read_text())
    archive = HERE / "inputs.json.gz"
    if trials:
        raw = {"kernel": (trials / "compact1/dot4compact_wave/mapped.json").read_text()}
        for name in stages:
            raw[name] = (trials / name / "tiledcompact_pipe/tile_map.json").read_text()
    else:
        raw = json.loads(gzip.decompress(archive.read_bytes()))
    maps = {}
    for name, spec in stages.items():
        data = maps[name] = checked(raw[name], spec["tile_map_sha256"], name)
        if (data["kernel_sha256"] != spec["kernel_sha256"]
                or data["rtl_equivalence"] != spec["proof"]):
            raise ValueError(f"inconsistent map at {name}")
        route = json.loads((PHYSICAL / f"pareto/route/{name}.json").read_text())
        if (route["tile_map_sha256"] != spec["tile_map_sha256"]
                or route["corners"][TT]["window"]["min_period_ps"]
                != spec["corners"][TT]["min_period_ps"]):
            raise ValueError(f"inconsistent route at {name}")
        if name != MANUAL and any(data.get(k, d) != spec[k] for k, d in (
                ("stage_widths", None), ("estimated_stage_ps", None),
                ("extra_ps", 0), ("launch_drive", 1))):
            raise ValueError(f"inconsistent schedule at {name}")
    hashes = stages[MANUAL]["kernel_sha256"]
    if (any(s["kernel_sha256"] != hashes for s in stages.values())
            or sha256(RTL.read_bytes()).hexdigest() != hashes[RTL.name]):
        raise ValueError("inconsistent kernel or RTL")
    design = checked(raw["kernel"], hashes["mapped.json"], "kernel")
    if trials:
        archive.write_bytes(gzip.compress(json.dumps(raw).encode(), mtime=0))
    return design["modules"]["dot4compact_wave"], maps, stages


def words(values):
    return " ".join(map(str, values))


class Graph:
    """One node per driver. Depth counts logic gates from a launch Q."""

    def __init__(self, module):
        self.module = module
        cells = module["cells"]
        self.bit = {}
        self.pred = {n: [] for n in cells}
        self.succ = {n: [] for n in cells}
        self.edges = []
        for n, c in cells.items():
            self.bit[n], = [b for pin, (b,) in c["connections"].items()
                            if c["port_directions"][pin] == "output"]
        source = {b: n for n, b in self.bit.items()}
        for n, c in cells.items():
            for pin, (b,) in c["connections"].items():
                if b in source and c["port_directions"][pin] == "input":
                    u = source[b]
                    self.edges.append(dict(source=u, target=n, pin=pin))
                    self.pred[n].append(u)
                    self.succ[u].append(n)
        self.order = list(TopologicalSorter(self.pred).static_order())
        self.kind = {n: c["type"].removeprefix("sky130_fd_sc_hd__") for n, c in cells.items()}
        self.role = {n: "launch" if not self.pred[n] else "capture" if not self.succ[n]
                     else "logic" for n in cells}
        self.depth = {}
        for n in self.order:
            self.depth[n] = max((self.depth[u] for u in self.pred[n]), default=0)
            self.depth[n] += self.role[n] == "logic"
        self.levels = max(self.depth.values())
        self.outputs = {}
        for n in reversed(self.order):
            if self.succ[n]:
                self.outputs[n] = set().union(*(self.outputs[v] for v in self.succ[n]))
            else:
                self.outputs[n] = {module["ports"]["sum"]["bits"].index(self.bit[n])}
        tile = replicate(module)
        self.net_order = sorted((n for n in cells if self.role[n] == "logic"),
                                key=lambda n: tile["netnames"][f"d00_n{self.bit[n]}"]["bits"][0])
        self.names = self.rtl_names()
        # Same TT estimates as cuts.py. A first-level NAND drives a partial product.
        logic = dict(and2_1=250, nand2_1=180, nor2_1=200, xor2_1=250,
                     xnor2_1=230, a22oi_1=205, o22ai_1=205, dfxtp_1=0)
        self.delay = {n: 100 if k == "nand2_1" and self.depth[n] > 1 else logic[k]
                      for n, k in self.kind.items()}

    def rtl_names(self):
        # Several wires survive mapping only under an alias on a consumer's pin.
        outputs = {}
        for adder, pins in re.findall(r"\b(add\d+_\d+) \(([^;]+)\);", RTL.read_text()):
            *_, s, carry = pins.split(", ")
            outputs[adder] = dict(parity=s, high=carry, pair_xor=f"{adder}.full_add.x")
        names = {}
        for n in self.order:
            c = self.module["cells"][n]
            if self.role[n] == "capture":
                names[n] = f"sum[{min(self.outputs[n])}]"
            elif self.role[n] == "launch":
                d, = c["connections"]["D"]
                port, i = next((p, bits["bits"].index(d)) for p, bits in self.module["ports"].items()
                               if d in bits["bits"])
                names[n] = f"{port}_q[{i}]"
            elif self.depth[n] == 1:
                a, b = sorted(names[u] for u in self.pred[n])
                i, j = (int(x[4:-1]) for x in (a, b))
                if i // 4 != j // 4:
                    raise ValueError("mixed product lanes")
                names[n] = f"pp[{i%4}][{j%4}][{i//4}]"
            else:
                adder, gate = c["attributes"]["hdlname"].split()
                names[n] = outputs[adder][gate.split(".")[-1]]
        return names

    def nodes(self):
        return [dict(node=n, signal=self.names[n], kind=self.kind[n], role=self.role[n],
                     depth=self.depth[n], outputs=words(sorted(self.outputs[n])),
                     delay_ps=self.delay[n], bit=self.bit[n]) for n in self.order]

    def schedule(self, name, mapping):
        if name != MANUAL:
            return {n: v + 1 for n, v in mapping["logic_stage"].items()}
        second = mapping["second_stage_adders"]
        return {n: 2 if self.role[n] == "capture" or
                c["attributes"].get("hdlname", "").partition(" ")[0] in second else 1
                for n, c in self.module["cells"].items()}

    def horizontal(self, cuts):
        return {n: 1 + (len(cuts) if self.role[n] == "capture"
                        else bisect_left(cuts, self.depth[n])) for n in self.order}

    def sweep(self, cycles):
        """A horizontal bank's width depends only on its depth, and the
        delay of the slice (lo, hi] depends only on those two depths.
        """
        widths, costs = {}, {}
        for lo, hi in combinations(range(self.levels + 1), 2):
            cuts = tuple(d for d in (lo, hi) if 0 < d < self.levels)
            banks, periods, _, _ = self.measure(self.horizontal(cuts))
            widths.update(zip(cuts, banks))
            costs[lo, hi] = periods[int(lo > 0)]
        for count in sorted(cycles):
            for cuts in combinations(range(1, self.levels), count - 1):
                bounds = (0, *cuts, self.levels)
                periods = [costs[a, b] for a, b in zip(bounds, bounds[1:])]
                banks = [widths[d] for d in cuts]
                yield dict(cycles=count, cuts=words(cuts), banks=words(banks),
                           flops=sum(banks), stage_ps=words(periods), period_ps=max(periods))

    def measure(self, stage):
        """Keep the most expensive path to each gate since the last register."""
        count = max(stage.values())
        banks = [0] * (count - 1)
        periods = [410 + 120] * count
        last, arrivals = {}, {}
        for n in self.order:
            s = stage[n]
            if (any(stage[u] > s for u in self.pred[n])
                    or self.role[n] == "capture" and s != count
                    or self.depth[n] <= 1 and s != 1):
                raise ValueError(f"illegal stage at {n}")
            last[n] = max((stage[v] for v in self.succ[n]), default=s)
            for bank in range(s - 1, last[n] - 1):
                banks[bank] += 1
            start = max((arrivals[u] if stage[u] == s else 410 for u in self.pred[n]),
                        default=720)
            arrivals[n] = start + self.delay[n]
            periods[s - 1] = max(periods[s - 1], arrivals[n] + 120)
        return banks, periods, last, arrivals

    def assignments(self, name, stage, last, arrivals):
        # insert() visits tile wires in allocation order, starting with dot 00.
        registers = defaultdict(list)
        for bank in range(1, max(stage.values())):
            crossing = (n for n in self.net_order if stage[n] <= bank < last[n])
            for index, n in enumerate(crossing):
                reg = f"mid_{index + 1}" if name == MANUAL else f"m{bank}_{index}"
                registers[n].append(reg)
        return [dict(variant=name, node=n, stage=stage[n], last_stage=last[n],
                     flops=last[n] - stage[n], registers=words(registers[n]),
                     arrival_ps=arrivals[n]) for n in self.order]

    def critical(self, name, stage):
        """Choose one maximizing path per stage, including its launch net."""
        _, periods, _, arrival = self.measure(stage)
        for i, ps in enumerate(periods, 1):
            n = next(n for n in self.order if stage[n] == i and arrival[n] + 120 == ps)
            path = [n]
            while self.role[n] == "logic":
                n = max(self.pred[n], key=lambda p: arrival[p] if stage[p] == i else 410)
                path.append(n)
                if stage[n] < i:
                    break
            launch = 720 if i == 1 else 410
            logic = sum(self.delay[v] for v in path[:-1])
            if launch + logic + 120 != ps:
                raise ValueError(f"bad critical path at {name} stage {i}")
            yield dict(variant=name, stage=i, period_ps=ps, launch_ps=launch, logic_ps=logic,
                       setup_ps=120, nodes=words(reversed(path)),
                       signals=words(self.names[v] for v in reversed(path)))

    def moves(self, flat, chosen):
        """Evaluate every subset of the gates that distinguish two cuts."""
        diff = [n for n in self.order if flat[n] != chosen[n]]
        for count in range(len(diff) + 1):
            for moved in combinations(diff, count):
                stage = flat | {n: chosen[n] for n in moved}
                banks, periods, _, _ = self.measure(stage)
                yield dict(moved=words(moved), signals=words(self.names[n] for n in moved),
                           flops=sum(banks), stage_ps=words(periods), period_ps=max(periods))


def write(folder, table, rows):
    with (folder / f"{table}.csv").open("w", newline="") as stream:
        out = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


def analyze(folder, trials=None):
    kernel, maps, specs = inputs(trials)
    graph = Graph(kernel)
    write(folder, "nodes", graph.nodes())
    write(folder, "edges", graph.edges)
    assignments, summary, paths = [], [], []
    for name, data in maps.items():
        spec = specs[name]
        stage = graph.schedule(name, data)
        banks, periods, last, arrivals = graph.measure(stage)
        if ([64, *(4 * b for b in banks), 40] != spec["stage_widths"]
                or name != MANUAL and periods != spec["estimated_stage_ps"]):
            raise ValueError(f"inconsistent widths or timing at {name}")
        assignments.extend(graph.assignments(name, stage, last, arrivals))
        paths.extend(graph.critical(name, stage))
        method = "manual" if name == MANUAL else "scheduler"
        summary.append(dict(variant=name, cycles=len(periods), method=method, cuts="",
                            banks=words(banks), flops=sum(banks), stage_ps=words(periods),
                            period_ps=max(periods), extra_ps=spec["extra_ps"],
                            tt_ps=spec["corners"][TT]["min_period_ps"]))
    horizontal = list(graph.sweep({s["cycles"] for s in specs.values()}))
    for count in sorted({s["cycles"] for s in specs.values()}):
        group = [row for row in horizontal if row["cycles"] == count]
        best = min(group, key=lambda row: (row["period_ps"], row["flops"]))
        summary.append(dict(variant=f"depth{count}", method="horizontal", **best))
        for name, spec in specs.items():
            if spec["cycles"] == count and spec["extra_ps"]:
                budget = max(spec["estimated_stage_ps"])
                eligible = (row for row in group if row["period_ps"] <= budget)
                fewest = min(eligible, key=lambda row: (row["flops"], row["period_ps"]))
                summary.append(dict(variant=name.replace("pipe", "depth"),
                                    method="horizontal", **fewest))
    for row in summary:
        if row["method"] == "horizontal":
            flat = graph.horizontal(tuple(map(int, row["cuts"].split())))
            paths.extend(graph.critical(row["variant"], flat))
            if row["variant"] == "depth2d":
                chosen = graph.schedule("pipe2d", maps["pipe2d"])
                write(folder, "moves", list(graph.moves(flat, chosen)))
    write(folder, "assignments", assignments)
    write(folder, "critical", paths)
    write(folder, "horizontal", [row for row in horizontal if row["cycles"] <= 3])
    write(folder, "summary", summary)


def search():
    """Rerun the original linear programs without mapping or routing."""
    import cuts

    kernel, maps, specs = inputs()
    for name, data in maps.items():
        if name == MANUAL:
            continue
        spec = specs[name]
        cycles, extra = spec["cycles"], spec["extra_ps"]
        stage, periods, width = cuts.schedule(kernel, cycles, extra)
        if (stage != data["logic_stage"] or periods != data["estimated_stage_ps"]
                or width * 4 != data["midpoint_bits"]):
            raise ValueError(f"scheduler did not reproduce {name}")
        print(f"{name} matches at {max(periods)} ps with {width} internal flops per dot")
        if extra:
            _, fast, bits = cuts.schedule(kernel, cycles)
            if max(fast) + extra != max(periods):
                raise ValueError(f"unexpected modeled allowance for {name}")
            print(f"  zero extra budget gives {max(fast)} ps with {bits} flops per dot")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--trials", type=Path, help="refresh inputs from the physical trials directory")
    cli.add_argument("--search", action="store_true", help="also rerun cuts.schedule with SciPy")
    args = cli.parse_args()
    analyze(HERE, args.trials)
    if args.search:
        search()
