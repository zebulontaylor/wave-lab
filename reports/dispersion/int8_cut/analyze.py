"""Recover the signed multiplier's register inputs and compare complete gate cuts."""

from collections import defaultdict
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sys

from recover import saved

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from int8.analyze import read_inputs, require


def words(values):
    return " ".join(map(str, values))


def assignments():
    raw = (HERE / "assignments.json").read_bytes()
    require(sha256(raw).hexdigest() == "2c6e030bba5b5c583a974112f2d56b0f82d033ba1613c7555f93377a7a4345d4",
            "changed cut assignments")
    return json.loads(raw)


def search(kernel, proof, records):
    report = saved("search.json")
    rows = report["explored"]
    require(report["options"]["weights"] == [2, 1, 1], "changed cost function")
    seeds = {}
    for idx, row in enumerate(rows):
        est = row["estimate"]
        require(row["feasible"] and est["wires"] == "estimated" and not est["opensta"], idx)
        period = (est["static_period_ps"] + est["sampled_period_ps"] + 1) // 2
        require(period == est["period_ps"] and
                period**2 * est["area_um2"] * est["energy_pj"] == row["score"], idx)
        key = row["cut_sha256"]
        if key == row["cells_sha256"]:
            seeds[key] = row
        require(row["steps"][:3] == seeds[key]["steps"] and row["banks"] == seeds[key]["banks"], idx)
    indices = {row["cells_sha256"]: i for i, row in enumerate(rows)}
    require(len(indices) == len(rows), "duplicate design")
    ranked = sorted(rows, key=lambda r: (r["score"], r["cells_sha256"]))
    require([r["cells_sha256"] for r in ranked[:3]] ==
            [r["cells_sha256"] for r in report["shortlist"]], "shortlist differs from ranking")
    chosen = ranked[0]
    cells = json.dumps(kernel["cells"], sort_keys=True).encode()
    require(sha256(cells).hexdigest() == chosen["cells_sha256"], "different kernel")
    physical = report["physical"]
    route, = physical["variants"]
    require(physical["routes_used"] == 1 and not physical["feedback"]
            and route["edit"] is None and Path(route["source"]).name == "candidate_0"
            and route["mapped_sha256"] == proof["sha256"]["mapped.v"]
            and report["winner"] is None and not report["qualification"], "unexpected route")
    cuts = []
    for key, seed in seeds.items():
        family = [r for r in ranked if r["cut_sha256"] == key]
        mode, first, second = seed["steps"][2].removesuffix("ps").split("_")
        a, b = seed["banks"]
        est = seed["estimate"]
        cuts.append(dict(cut=seed["steps"][2], mode=mode, budget0_ps=int(first),
                         budget1_ps=int(second), depth0=a["depth"], depth1=b["depth"],
                         width=a["relays"], period_ps=est["period_ps"], area_um2=est["area_um2"],
                         energy_pj=est["energy_pj"], score=seed["score"], variants=len(family),
                         best_score=family[0]["score"], selected=int(key == chosen["cut_sha256"])))
    trials = []
    for rank, row in enumerate(ranked, 1):
        est = row["estimate"]
        trials.append(dict(rank=rank, trial=indices[row["cells_sha256"]], cut=row["steps"][2],
                           edits=words(row["steps"][3:]), static_ps=est["static_period_ps"],
                           sampled_ps=est["sampled_period_ps"], period_ps=est["period_ps"],
                           area_um2=est["area_um2"], energy_pj=est["energy_pj"], score=row["score"]))
    require([a["cut_sha256"] for a in records] == list(seeds), "wrong initial cuts")
    return cuts, trials


class Graph:
    """Fold delay cells and the two relay banks into the edges of the logic graph."""

    def __init__(self, kernel):
        self.kind = dict.fromkeys(kernel["inputs"], "input")
        self.stage = dict.fromkeys(kernel["inputs"], 0)
        self.bank, self.driver, self.alias = {}, {}, {}
        self.edges = []
        self.loads = defaultdict(list)
        self.depth = dict.fromkeys(kernel["inputs"], 0)
        for cell in kernel["cells"]:
            name, kind, pins = cell["name"], cell["type"], cell["pins"]
            if kind == "clkbuf_4":
                continue
            out, = pins.keys() & {"X", "Y"}
            net = pins[out]
            if name.startswith("gdelay_"):
                self.alias[net] = pins["A"]
                continue
            if kind == "pulse_relay" and cell["stage"] == 0:
                source = self.origin(pins["D"])
                require(name == "l0_" + source[1:] and source not in self.bank, name)
                self.bank[source] = cell
                self.alias[net] = pins["D"]
                continue
            sink = kind == "pulse_relay"
            self.kind[net] = "output" if sink else kind
            self.stage[net] = cell["stage"]
            self.driver[net] = name
            depth = 0
            for pin, raw in pins.items():
                if pin == out or pin in {"E", "FAST"}:
                    continue
                src = self.origin(raw)
                crossed = self.stage[net] - self.stage[src]
                require(crossed in (0, 1), f"back edge {src} to {net}")
                # A producer can have both registered and unregistered consumers.
                wire = raw
                while wire.startswith("gdelay_"):
                    wire = self.alias[wire]
                require(bool(crossed) == wire.startswith("q0_"), f"bad bypass {name}/{pin}")
                self.edges.append(dict(source=src, target=net, pin=pin, crossing=crossed))
                self.loads[src].append(net)
                depth = max(depth, self.depth[src])
            self.depth[net] = depth + int(not sink)
        require(self.crossings(self.stage) == self.bank.keys(), "incomplete bank")
        self.tail, self.outputs = {}, {}
        for net in reversed(self.kind):
            if self.kind[net] == "output":
                self.tail[net], self.outputs[net] = 0, {int(net[1:])}
            else:
                self.tail[net], self.outputs[net] = self.fanout(self.loads[net])

    def origin(self, net):
        while net in self.alias:
            net = self.alias[net]
        return net

    def fanout(self, loads):
        return (max(self.tail[n] + (self.kind[n] != "output") for n in loads),
                set().union(*(self.outputs[n] for n in loads)))

    def crossings(self, stage):
        return {n for n, consumers in self.loads.items() if any(stage[n] < stage[c] for c in consumers)}

    def measure(self, stage):
        """Count gates from stage inputs, resetting depth on every crossing edge."""
        local = dict.fromkeys(self.kind, 0)
        for e in self.edges:
            src, dst = e["source"], e["target"]
            require(stage[src] <= stage[dst], f"back edge {src} to {dst}")
            start = local[src] if stage[src] == stage[dst] else 0
            local[dst] = max(local[dst], start + int(self.kind[dst] != "output"))
        a, b = (max(local[n] for n in local if stage[n] == i) for i in (0, 1))
        return dict(depth0=a, depth1=b, width=len(self.crossings(stage)))

    def straight(self, level):
        return {n: int(k == "output" or self.depth[n] > level) for n, k in self.kind.items()}

    def alternatives(self, cuts, records):
        """Follow every branch that changes stages in each initial assignment."""
        rows, pairs = [], []
        stages, banks = {}, {}
        for cut, record in zip(cuts, records, strict=True):
            name = cut["cut"]
            later = {f"n{i}" for i in record["stage1"]}
            require(record["cut"] == name and later <= self.kind.keys(), name)
            stage = {n: int(k == "output" or n in later) for n, k in self.kind.items()}
            require(all(cut[k] == v for k, v in self.measure(stage).items()), name)
            if cut["selected"]:
                require(stage == self.stage, "selected cut moved during edits")
            stages[name] = stage
            banks[name] = self.crossings(stage)

        for area, spread in zip(cuts[::2], cuts[1::2], strict=True):
            a, b = area["cut"], spread["cut"]
            require(area["mode"] == "area" and spread["mode"] == "spread" and
                    all(area[k] == spread[k] for k in ("budget0_ps", "budget1_ps", "width")), a)
            common = banks[a] & banks[b]
            moved = [n for n in self.kind if stages[a][n] != stages[b][n]]
            require(all(stages[a][n] == 1 for n in moved), "expected earlier gates for spread")
            pairs.append(dict(budget0_ps=area["budget0_ps"], budget1_ps=area["budget1_ps"],
                              width=area["width"], shared=len(common), replaced=len(banks[a] - common),
                              area_only=words(sorted(banks[a] - common)),
                              spread_only=words(sorted(banks[b] - common)),
                              moved_before=words(sorted(self.driver[n] for n in moved))))
            for name in (a, b):
                for n in sorted(banks[name], key=lambda n: (self.depth[n], int(n[1:]))):
                    loads = [t for t in self.loads[n] if stages[name][t] == 1]
                    tail, outputs = self.fanout(loads)
                    rows.append(dict(cut=name, net=n, depth=self.depth[n], remaining=tail,
                                     consumers=words(loads), outputs=words(sorted(outputs)),
                                     selected=int(n in self.bank), in_pair=int(n in common)))
        return {"assignments.csv": rows, "pairs.csv": pairs}

    def tables(self):
        sweep = [dict(level=i, **self.measure(self.straight(i)))
                 for i in range(1, max(self.depth.values()))]
        best = min(sweep, key=lambda r: (max(r["depth0"], r["depth1"]), r["width"], r["level"]))
        straight = self.straight(best["level"])
        horizontal = self.crossings(straight)
        nodes, selected = [], []
        for n, kind in self.kind.items():
            remaining, outputs = self.tail[n], self.outputs[n]
            if n in self.bank:
                bank = self.bank[n]
                consumers = [dst for dst in self.loads[n] if self.stage[dst] == 1]
                remaining, outputs = self.fanout(consumers)
                selected.append(dict(net=n, depth=self.depth[n], remaining=remaining,
                                     driver=self.driver[n], bank=bank["name"], relay_d=bank["pins"]["D"],
                                     consumers=words(consumers), outputs=words(sorted(outputs)),
                                     bypass=int(remaining == 0), straight=int(n in horizontal)))
            nodes.append(dict(net=n, kind=kind, stage=self.stage[n], depth=self.depth[n],
                              remaining=remaining, selected=int(n in self.bank), straight=int(n in horizontal),
                              outputs=words(sorted(outputs))))
        edges = [dict(e, straight=straight[e["target"]] - straight[e["source"]]) for e in self.edges]
        selected.sort(key=lambda r: (r["depth"], int(r["net"][1:])))
        return {"nodes.csv": nodes, "edges.csv": edges, "selected.csv": selected, "horizontal.csv": sweep}


def check_abc(graph):
    """Compare raw logic, ignoring pads and relays but keeping every gate input pin."""
    abc = saved("logic.json")["modules"]["int8_mul"]
    ports = abc["ports"]
    inputs = ports["a"]["bits"] + ports["b"]["bits"]
    aliases = {n: f"i{i}" for i, n in enumerate(inputs)}
    kinds, edges = {}, set()
    for cell in abc["cells"].values():
        pins = {p: bit for p, (bit,) in cell["connections"].items()}
        out, = pins.keys() & {"X", "Y"}
        net = f"n{pins.pop(out)}"
        kinds[net] = cell["type"].removeprefix("sky130_fd_sc_hd__")
        edges.update((aliases.get(bit, f"n{bit}"), net, p) for p, bit in pins.items())
    edges.update((f"n{bit}", f"o{i}", "D") for i, bit in enumerate(ports["product"]["bits"]))
    require({(e["source"], e["target"], e["pin"]) for e in graph.edges} == edges,
            "gate dependencies changed after mapping")
    changes = {n: (k, graph.kind[n]) for n, k in kinds.items() if k != graph.kind[n]}
    require(changes == {"n373": ("xnor2_1", "xnor2_2")}, "unexpected drive change")


def routed(data, graph):
    """Verify the D connections of the same named 23 signals in every physical PE."""
    rows = []
    for design in ("pipe", "surf"):
        surf = design == "surf"
        names = re.findall(r"(?:sky130_fd_sc_hd__)?(\w+) (pe\d+_\w+) \((.*?)\);",
                           data[f"{design}/routed.v"].decode(), re.S)
        cells = {name: (kind, dict(re.findall(r"\.(\w+)\(([^()]+)\)", fields)))
                 for kind, name, fields in names}
        for pe in range(4):
            prefix = f"pe{pe}_"
            expected = {prefix + c["name"] for c in graph.bank.values()}
            require({n for n in cells if n.startswith(prefix + "l0_")} == expected, prefix)
            for n, bank in graph.bank.items():
                inst = prefix + bank["name"]
                kind, pins = cells[inst]
                require(kind == ("pulse_relay" if surf else "dfxtp_1"), inst)
                driver = prefix + graph.driver[n]
                logic_out, = cells[driver][1].keys() & {"Y", "X"}
                wire = cells[driver][1][logic_out]
                if surf and bank["pins"]["D"] != n:
                    pad = prefix + bank["pins"]["D"].removesuffix("_x")
                    require(cells[pad][1]["A"] == wire, pad)
                    wire = cells[pad][1]["X"]
                require(pins["D"] == wire, inst)
                rows.append(dict(design=design, pe=pe, net=n, instance=inst, kind=kind,
                                 d=wire, q_or_x=pins["X" if surf else "Q"]))
    return rows


def exports():
    data = read_inputs()
    kernel = json.loads(data["kernel/design.json"])
    records = assignments()
    cuts, trials = search(kernel, json.loads(data["kernel/proof.json"]), records)
    graph = Graph(kernel)
    check_abc(graph)
    tables = graph.tables()
    tables.update(graph.alternatives(cuts, records))
    tables.update({"routed.csv": routed(data, graph), "cuts.csv": cuts, "trials.csv": trials})
    for name, rows in tables.items():
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        yield name, stream.getvalue()


if __name__ == "__main__":
    for name, content in exports():
        (HERE / name).write_text(content)
