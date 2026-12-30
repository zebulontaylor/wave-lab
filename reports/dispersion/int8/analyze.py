"""Trace multiplier data paths through the archived fast24 SDF at 3400 ps."""

from collections import defaultdict
import csv
from dataclasses import dataclass
from hashlib import sha256
import io
import json
from math import ceil, floor
from pathlib import Path
import re
import statistics
import tarfile

HERE = Path(__file__).resolve().parent
FAST = HERE.parents[1] / "int8/fast24"
ARCHIVE = FAST / "evidence.tar.xz"
ARCHIVE_SHA256 = "fef9dabd01f35734733e77626527507ab9695c5f74657579870110dcdca3d7f3"
PERIOD = 3400
PE = range(4)
RISE, FALL = 0, 1


def require(ok, context):
    if not ok:
        raise ValueError(context)


def read_inputs():
    """Read only the single-lane evidence at the matched period."""
    require(sha256(ARCHIVE.read_bytes()).hexdigest() == ARCHIVE_SHA256, "changed fast24 archive")
    files = {"kernel/design.json", "kernel/proof.json", "surf/pulses.json"}
    for design in ("pipe", "surf"):
        files.update(f"{design}/{name}" for name in (
            "manifest.json", "timing.json", "power.sdf", "caps.tsv", "paths.tsv", "routed.v"))
    with tarfile.open(ARCHIVE) as archive:
        data = {m.name: archive.extractfile(m).read() for m in archive if m.name in files}
    require(files == data.keys(), "missing archive members")
    digests = {k: sha256(v).hexdigest() for k, v in data.items()}
    require(digests["kernel/design.json"] == json.loads(data["kernel/proof.json"])["sha256"]["design.json"],
            "kernel differs from proved design")
    for design in ("pipe", "surf"):
        manifest = json.loads(data[f"{design}/manifest.json"])
        require(manifest["period_ps"] == PERIOD and manifest["acc_bits"] == 24, design)
        for name in ("power.sdf", "routed.v"):
            require(digests[f"{design}/{name}"] == manifest["sha256"][name], name)
        for name in ("timing.json", "pulses.json"):
            if name in manifest["source_sha256"]:
                require(digests[f"{design}/{name}"] == manifest["source_sha256"][name], name)
        timing = json.loads(data[f"{design}/timing.json"])
        require(digests[f"{design}/paths.tsv"] == timing["sha256"]["paths.tsv"], design)
    return data


def delays(line):
    """SDF times are six decimal places in ns, so integer fs retain every digit."""
    pairs = []
    for first, typ, last in re.findall(r"\((\d+\.\d{6}):(\d+\.\d{6}):(\d+\.\d{6})\)", line):
        low, mid, high = [int(t.replace(".", "")) for t in (first, typ, last)]
        # A faster input slew can increase a cell's output delay.
        pairs.append((min(low, mid, high), max(low, mid, high)))
    if len(pairs) == 1 and line.startswith("(INTERCONNECT "):
        pairs *= 2
    require(len(pairs) == 2, line)
    return pairs


def add(window, delay):
    return (window[0] + delay[0], window[1] + delay[1]) if window else None


def union(windows):
    valid = [w for w in windows if w is not None]
    if valid:
        return min(w[0] for w in valid), max(w[1] for w in valid)


def polarity(kind, condition):
    """Return whether the data arc inverts the incoming transition."""
    if kind.startswith(("xor2_", "xnor2_")):
        require(condition is not None, kind)
        return (kind.startswith("xnor")) != bool(condition)
    require(condition is None, kind)
    if kind.startswith(("nand2_", "nor2_", "inv_", "o22ai_", "a22oi_")):
        return True
    require(kind.startswith(("and2_", "clkbuf_", "clkdlybuf", "dlygate")), kind)
    return False


@dataclass
class Pin:
    stage: int
    point: str
    depth: int
    pin: str
    window: tuple
    load: float
    label: str = ""
    clock: float | None = None


class SDF:
    def __init__(self, data, design):
        self.design = design
        self.cells, self.wires = {}, {}
        self.arcs = defaultdict(list)
        self.loads = {pin: float(cap) * 1e15 for pin, cap in
                      (line.split() for line in data[f"{design}/caps.tsv"].decode().splitlines())}
        text = data[f"{design}/power.sdf"].decode()
        require("(TIMESCALE 1ns)" in text, design)
        condition = None
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("(CELLTYPE"):
                kind = line.split('"')[1].removeprefix("sky130_fd_sc_hd__")
            elif line.startswith("(INSTANCE "):
                inst = line.split()[1].rstrip(")")
                self.cells[inst] = kind
            elif line.startswith("(INTERCONNECT "):
                _, src, dst, *_ = line.split()
                require(dst not in self.wires, dst)
                self.wires[dst] = src, delays(line)
            elif line.startswith("(COND "):
                condition = int(line[-1])
            elif line.startswith("(IOPATH "):
                src, dst = line.replace("(posedge CLK)", "CLK").split()[1:3]
                self.arcs[f"{inst}/{dst}"].append((f"{inst}/{src}", delays(line), condition))
                condition = None
        self.roots = {}
        self.memo = {}

    def wire(self, pin):
        src, delay = self.wires[pin]
        return tuple(add(w, d) for w, d in zip(self.trace(src), delay))

    def trace(self, pin):
        if pin in self.roots:
            return self.roots[pin]
        if pin in self.memo:
            return self.memo[pin]
        require(pin in self.arcs, pin)
        kind = self.cells[pin.split("/")[0]]
        results = [[], []]
        for src, delay, condition in self.arcs[pin]:
            times = self.wire(src)
            for edge in (RISE, FALL):
                if kind == "dfxtp_1":
                    incoming = RISE
                elif kind == "pulse_relay":
                    incoming = RISE if src.endswith("/E") else FALL
                    if edge != incoming:
                        continue
                else:
                    incoming = edge ^ polarity(kind, condition)
                results[edge].append(add(times[incoming], delay[edge]))
        self.memo[pin] = tuple(union(w) for w in results)
        return self.memo[pin]

    def register(self, pin, cycle):
        """Place the DFF clock edge at its actual cycle, leaving the clock tree intact."""
        inst = pin.split("/")[0]
        require(self.cells[inst] == "dfxtp_1" and pin.endswith("/Q"), pin)
        clock = self.wire(inst + "/CLK")[RISE]
        times = tuple(add(w, (cycle * PERIOD * 1000,) * 2) for w in self.trace(pin))
        self.roots[pin] = times
        return clock, union(times)


def stage_pins(sdf, kernel, plan, pe):
    """Walk the proved gate list, checking its physical drivers against SDF wires."""
    prefix = f"pe{pe}_"
    surf = sdf.design == "surf"
    pins, sources, depths, drivers = [], {}, {}, {}
    rows = {}
    if surf:
        rows = {r["name"]: r for bank in plan["stages"] for r in bank["relays"] if r["pe"] == pe}
    for cell in kernel["cells"]:
        inst = prefix + cell["name"]
        kind = cell["type"]
        if kind == "clkbuf_4" or (not surf and cell["name"].startswith("gdelay_")):
            continue
        stage = cell["stage"]
        if kind == "pulse_relay":
            if not surf and stage == 1:
                continue
            out = "X" if surf else "Q"
        else:
            require(sdf.cells[inst] == kind, inst)
            out, = set(cell["pins"]) & {"X", "Y"}
        label = cell["pins"]["X" if out == "Q" else out]
        drivers[label] = f"{inst}/{out}"
        if kind != "pulse_relay":
            sources[inst] = {p: n for p, n in cell["pins"].items() if p != out}
        else:
            sources[inst] = {"D": cell["pins"]["D"]}
    if not surf:
        # The pipeline wires the final logic and seven bypasses directly to D.
        for c in kernel["cells"]:
            if c["name"].startswith("gdelay_"):
                drivers[c["pins"]["X"]] = drivers[c["pins"]["A"]]
    for inst, inputs in sources.items():
        for port, label in inputs.items():
            src = sdf.wires[f"{inst}/{port}"][0]
            if label in kernel["inputs"]:
                if label not in drivers:
                    drivers[label] = src
                    clock, times = sdf.register(src, 0)
                    pins.append(Pin(0, "launch_Q", 0, src, times, sdf.loads[src], label, clock[0] / 1000))
                    depths[src] = 0
                    if surf:
                        saved = plan["launches"][src]
                        require(saved["pe"] == pe and (floor(times[0]/1000), ceil(times[1]/1000)) ==
                                (saved["q_early_ps"], saved["q_late_ps"]), src)
            require(drivers[label] == src, f"{inst}/{port} differs from kernel {label}")
    require(len(pins) == 16, f"missing launch Qs in PE {pe}")
    for stage in (0, 1):
        cells = [c for c in kernel["cells"] if c["stage"] == stage]
        for cell in cells:
            if not cell["name"].startswith("g") or (not surf and cell["name"].startswith("gdelay_")):
                continue
            inst = prefix + cell["name"]
            out, = set(cell["pins"]) & {"X", "Y"}
            pin = f"{inst}/{out}"
            point = "delay" if cell["name"].startswith("gdelay_") else "logic"
            inputs = [sdf.wires[f"{inst}/{port}"][0] for port in sources[inst]]
            depths[pin] = max(depths[src] for src in inputs) + int(point == "logic")
            pins.append(Pin(stage, point, depths[pin], pin, union(sdf.trace(pin)), sdf.loads[pin]))
        for cell in cells:
            if cell["type"] != "pulse_relay" or (stage and not surf):
                continue
            inst = prefix + cell["name"]
            d = inst + "/D"
            src = sdf.wires[d][0]
            label = cell["pins"]["X"]
            point = ("internal" if stage == 0 else "output") if surf else "cut"
            pins.append(Pin(stage, point + "_D", depths[src], d, union(sdf.wire(d)), sdf.loads[src], label))
            if surf:
                row = rows[inst]
                eval_pin, fast_pin = inst + "/E", inst + "/FAST"
                e = sdf.wire(eval_pin)[RISE]
                f = sdf.wire(fast_pin)[FALL]
                require((floor(e[0]/1000), ceil(e[1]/1000)) ==
                        (plan["eval_ps"][stage] + row["eval_early_ps"],
                         plan["eval_ps"][stage] + row["eval_late_ps"]), eval_pin)
                reset = plan["phases_ps"][stage] + plan["widths_ps"][stage]
                require((floor(f[0]/1000), ceil(f[1]/1000)) ==
                        (reset + row["fall_early_ps"], reset + row["fall_late_ps"]), fast_pin)
                require(abs(sdf.loads[inst + "/X"] - row["x_load_ff"]) < 0.0001, inst)
                x = inst + "/X"
                high, low = sdf.trace(x)
                sdf.roots[x] = high, None
                pins.append(Pin(stage, point + "_E", 0, eval_pin, e, row["eval_load_ff"], label))
                pins.append(Pin(stage, point + "_X", 0, x, high, sdf.loads[x], label))
                pins.append(Pin(stage, point + "_reset", 0, x, low, sdf.loads[x], label))
                depths[x] = 0
            else:
                q = inst + "/Q"
                clock, times = sdf.register(q, 1)
                pins.append(Pin(1, "cut_Q", 0, q, times, sdf.loads[q], label, PERIOD + clock[0] / 1000))
                depths[q] = 0
    outputs = {sdf.wires[d][0]: d for d in sdf.wires if d.endswith("/D") and d.startswith("u")}
    for cell in kernel["cells"]:
        if cell["type"] != "pulse_relay" or cell["stage"] != 1:
            continue
        label = cell["pins"]["X"]
        src = drivers[label] if surf else drivers[cell["pins"]["D"]]
        d = outputs[src]
        q = d[:-1] + "Q"
        clock, times = sdf.register(q, 2)
        if surf:
            capture = rows[prefix + cell["name"]]["capture"]
            require(d == capture["pin"] and (floor(clock[0]/1000), ceil(clock[1]/1000)) ==
                    (capture["clock_early_ps"], capture["clock_late_ps"]), d)
        pins.append(Pin(1, "capture_D", depths[src], d, union(sdf.wire(d)), sdf.loads[src], label))
        pins.append(Pin(2, "capture_Q", 0, q, times, sdf.loads[q], label, 2 * PERIOD + clock[0] / 1000))
    return pins


def schedule(sdf, plan):
    """Each source is the external edge for this PE's own transaction."""
    sdf.roots["clk"] = (0, 0), (0, 0)
    if sdf.design == "surf":
        for pe in PE:
            for stage in (0, 1):
                evaluate = plan["eval_ps"][stage] * 1000
                reset = (plan["phases_ps"][stage] + plan["widths_ps"][stage]) * 1000
                sdf.roots[f"eval{stage}[{pe}]"] = (evaluate, evaluate), None
                sdf.roots[f"fast{stage}[{pe}]"] = None, (reset, reset)


def percentile(values, q):
    ordered = sorted(values)
    index = (len(ordered) - 1) * q
    return round(ordered[floor(index)] * (1 - index % 1) + ordered[ceil(index)] * (index % 1), 3)


def levels(design, pe, pins):
    groups = defaultdict(list)
    for p in pins:
        rank = p.depth if p.point in ("logic", "delay") else 0
        groups[p.stage, p.point, rank].append(p)
    for (stage, point, _), members in groups.items():
        early, late = union(p.window for p in members)
        centers = [sum(p.window) / 2000 for p in members]
        widths = [(p.window[1] - p.window[0]) / 1000 for p in members]
        loads = [p.load for p in members]
        yield dict(design=design, pe=pe, stage=stage, point=point,
                   depth=max(p.depth for p in members), pins=len(members),
                   early_ps=early / 1000, late_ps=late / 1000, span_ps=(late - early) / 1000,
                   max_pin_span_ps=max(widths), median_pin_span_ps=round(statistics.median(widths), 3),
                   middle_median_ps=percentile(centers, .5), middle_p10_ps=percentile(centers, .1),
                   middle_p90_ps=percentile(centers, .9), load_min_ff=round(min(loads), 6),
                   load_max_ff=round(max(loads), 6))


def boundaries(design, pe, pins):
    for p in pins:
        if p.point not in ("logic", "delay"):
            yield dict(design=design, pe=pe, stage=p.stage, point=p.point, label=p.label,
                       pin=p.pin, depth=p.depth, early_ps=p.window[0] / 1000,
                       late_ps=p.window[1] / 1000, span_ps=(p.window[1] - p.window[0]) / 1000,
                       load_ff=round(p.load, 6), clock_ps=round(p.clock, 3) if p.clock else None)


def relays(plan, pins):
    """Keep the scheduler's edge-to-rail bounds separate from digital SDF events."""
    by_pin = {(p.pin, p.point): p for p in pins}
    for stage, bank in enumerate(plan["stages"]):
        point = ("internal", "output")[stage]
        root = plan["eval_ps"][stage]
        launch = plan["eval_ps"][0] if stage else 0
        reset = plan["phases_ps"][stage] + plan["widths_ps"][stage]
        for row in bank["relays"]:
            name = row["name"]
            d = by_pin[name + "/D", point + "_D"]
            x = by_pin[name + "/X", point + "_X"]
            e = by_pin[name + "/E", point + "_E"]
            first = launch + row["first_ps"]
            settled = launch + row["settled_ps"]
            require(first <= d.window[0] / 1000 <= d.window[1] / 1000 <= settled, name)
            ready = root + row["x_late_ps"]
            require(x.window[1] / 1000 <= ready, name)
            require(abs(d.load - row["d_load_ff"]) < .0001, name)
            cap = row.get("capture", {})
            if cap:
                actual = by_pin[cap["pin"], "capture_D"]
                require(root + cap["first_ps"] <= actual.window[0] / 1000 <=
                        actual.window[1] / 1000 <= root + cap["settled_ps"], name)
            yield dict(pe=row["pe"], stage=stage, relay=name, label=x.label,
                       d_first_ps=first, d_settled_ps=settled,
                       e_open_ps=root + row["eval_opening_ps"], e_rise_ps=e.window[0] / 1000,
                       x_rise_ps=x.window[0] / 1000, x_ready_ps=ready,
                       x_delay_ps=(x.window[0] - e.window[0]) / 1000,
                       x_clear_ps=reset + row["reset_late_ps"],
                       capture_d_settled_ps=root + cap["settled_ps"] if cap else None,
                       capture_clock_ps=2 * PERIOD + cap["clock_early_ps"] if cap else None,
                       capture_setup_slack_ps=row["slack_ps"].get("capture_setup"),
                       capture_hold_slack_ps=row["slack_ps"].get("capture_hold"),
                       load_ff=row["x_load_ff"], extrapolated=not 5 <= row["x_load_ff"] <= 15)


def uncertainty(plan):
    """Bound static phase errors that repeat every period and preserve pulse widths."""
    # A row is a constraint on target time minus source time. Shared shifts
    # cancel. Independent bounded shifts can close an interval at both ends.
    checks = []
    for stage, bank in enumerate(plan["stages"]):
        # The source FAST rise must follow launch and precede E by at least 50 ps.
        for pe in PE:
            fast = (pe, stage, "FAST")
            pulse = (pe, stage, "E")
            start = plan["phases_ps"][stage]
            checks.append((start, f"fast{stage}[{pe}]", "source_start", "clk", fast))
            checks.append((plan["eval_ps"][stage] - start - 50, f"eval{stage}[{pe}]",
                           "source_lead", fast, pulse))
        for row in bank["relays"]:
            pe = row["pe"]
            pulse = (pe, stage, "E")
            fast = (pe, stage, "FAST")
            sources = {"lead": (fast, pulse), "tail": (pulse, fast)}
            if stage == 0:
                sources.update(setup=("clk", pulse), hold=(pulse, "clk"))
            else:
                e0, f0 = (pe, 0, "E"), (pe, 0, "FAST")
                sources.update(setup=(e0, pulse), hold=(pulse, f0), clear=(f0, pulse),
                               next_eval=(pulse, e0), capture_setup=(pulse, "clk"),
                               capture_hold=("clk", fast), capture_clear=(fast, "clk"),
                               capture_next=("clk", pulse))
            for check, (source, target) in sources.items():
                checks.append((row["slack_ps"][check], row["name"], check, source, target))
    require(not plan["require_q_hold"], "unexpected extra launch hold check")
    for mode in ("shared", "per_pe", "per_bank", "per_pe_bank", "per_root"):
        def group(root):
            if root == "clk":
                return None
            pe, bank, signal = root
            return {"shared": 0, "per_pe": pe, "per_bank": bank,
                    "per_pe_bank": (pe, bank), "per_root": root}[mode]

        limits = []
        for slack, pin, check, source, target in checks:
            a, b = group(source), group(target)
            if a != b:
                slope = int(a is not None) + int(b is not None)
                limits.append((slack / slope, pin, check, slack, slope))
        radius, pin, check, slack, slope = min(limits)
        yield dict(mode=mode, radius_ps=radius, limiting_pin=pin, check=check,
                   slack_ps=slack, slope=slope)


def build():
    data = read_inputs()
    kernel = json.loads(data["kernel/design.json"])
    plan = json.loads(data["surf/pulses.json"])
    require(plan["period_ps"] == PERIOD and plan["passed"], "expected the accepted 3400 ps schedule")
    curves, endpoints = [], []
    for design in ("pipe", "surf"):
        sdf = SDF(data, design)
        schedule(sdf, plan)
        total = []
        for pe in PE:
            pins = stage_pins(sdf, kernel, plan, pe)
            require(sum(p.point == "logic" for p in pins) == 475, f"{design} PE {pe} gate count")
            require(sum(p.point == "delay" for p in pins) == (24 if design == "surf" else 0),
                    f"{design} PE {pe} delay count")
            require({p.label for p in pins if p.point == "capture_Q"} == set(kernel["outputs"]),
                    f"{design} PE {pe} product coverage")
            curves.extend(levels(design, pe, pins))
            endpoints.extend(boundaries(design, pe, pins))
            total.extend(pins)
        curves.extend(levels(design, "all", total))
        if design == "pipe":
            d = {p.pin for p in total if p.point in ("cut_D", "capture_D")}
            rows = [r.split() for r in data["pipe/paths.tsv"].decode().splitlines()]
            checks = [r for r in rows if r[4] in d and r[0] == "ff"]
            require(len(checks) == len(d) * 4 and all(float(r[-1]) >= (6600 if r[1] == "max" else 0)
                    for r in checks), "registered timing")
    return {"levels.csv": curves, "pins.csv": endpoints, "relays.csv": list(relays(plan, total)),
            "uncertainty.csv": list(uncertainty(plan))}


def exports():
    for name, rows in build().items():
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        yield name, stream.getvalue()


if __name__ == "__main__":
    for name, content in exports():
        (HERE / name).write_text(content)
        print(name, content.count("\n") - 1, "rows")
