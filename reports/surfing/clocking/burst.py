"""Isolated gate drive test with the synchronous tile's input load."""

from bisect import bisect_left
from hashlib import sha256
import json
from urllib.request import urlopen

from surfing.reference import hd, check_cells
from surfing.tile import run
from surfing.tile.trace import edges, payload_sha256, read_raw, widths

CELLS = {
    "dlclkp_4": "bb8d1367bb855ca7d736aae3e81902c6e2c35daa2b816363f3854687388fc66a",
    "a21oi_1": "e49310a65aeb75094a2b49bad84b107b05f647b7aea5001c2323709380685451",
    "inv_1": "1099e3641c46d241852db47974540b3ad161e20e01b74f2fd5cc152627011909",
}


GATE_LINES = (
    "Xstop launch_enable 0 0 vdd vdd idle inv_1",
    "Xmask idle drained 0 0 0 vdd vdd permit a21oi_1",
    "Xgate raw permit 0 0 vdd vdd clk dlclkp_4",
    "Cidle idle 0 1f", "Cpermit permit 0 1f",
)


def stage(work):
    """Use the same junction estimates and 360 nm pass-gate model as the HD DFFs."""
    parts = []
    for name, digest in CELLS.items():
        family = name.split("_")[0]
        with urlopen(f"{hd.HD}/cells/{family}/{hd.PREFIX}{name}.spice", timeout=30) as f:
            source = f.read()
        if sha256(source).hexdigest() != digest:
            raise ValueError(f"unexpected SKY130 {name} source")
        body = source.decode().split(".subckt ")[1].split(".ends")[0].splitlines()
        parts.append(".subckt " + body[0].removeprefix(hd.PREFIX))
        for line in body[1:]:
            x, d, g, s, b, model, w, length = line.split()
            width = float(w[2:-1]) / 1e6
            if model == hd.PR + "special_nfet_01v8" and width == .36:
                model = hd.PR + "nfet_01v8"
            if length != "l=150000u" or model not in (hd.PR+"nfet_01v8", hd.PR+"pfet_01v8_hvt"):
                raise ValueError(line)
            area, perimeter = .29*width, 2*(width+.29)
            parts.append(f"M{x[1:]} {d} {g} {s} {b} {model}__model w={width} l=.15"
                         f" ad={area:g} as={area:g} pd={perimeter:g} ps={perimeter:g}"
                         " nrd=0 nrs=0 sa=0 sb=0 sd=0 nf=1")
        parts.append(".ends")
    (work / "gate.spice").write_text("\n".join(parts)+"\n")


def waveform(work, tag, period, sta, bias, flops):
    """Exercise one five-word burst and three trailing clocks, bracketed by idle."""
    vdd = run.CORNERS[tag][0]
    hd.stage(work, tag)
    text = check_cells.preamble(tag) + ['.include "../gate.spice"']
    text.append(f"Vraw raw 0 pulse(0 {vdd} {period-15}p 30p 30p {period//2+bias-30}p {period}p)")
    # The bridge raises the launch permit ahead of the first useful edge.
    # Raising drained after the last tail clock blocks the next raw pulse.
    for net, start, on, off in (("launch_enable", 0, 3, 8), ("drained", vdd, 4, 11)):
        delay = sta[net]["arrival_ps"]
        ramp = sta[net]["slew_ps"] / 1.2
        a, b = on*period + delay, off*period + delay
        text.append(f"V{net} {net} 0 pwl(0 {start} {a-ramp}p {start} {a+ramp}p {vdd-start}"
                    f" {b-ramp}p {vdd-start} {b+ramp}p {start})")
    tree = json.loads((hd.HERE.parent / "sync/clock.json").read_text())
    if flops:
        from surfing.sync.probe import probe
        # Keep the same DFFs, Q loads and one-tap spines as the direct-drive
        # probe. Move its common one-cycle data pulse to the second gated edge.
        d = probe(tag, period)
        for lib in d["libs"]:
            path = run.SURF / lib
            (work / path.name).write_bytes(path.read_bytes())
            text.append(f'.include "{path.name}"')
        text.extend(['.include "and.spice"', '.save v(din)',
                     run.sweep.source("din", "din 0", [4.8*period], period, [vdd])])
        source = d["deck"]
        text.append(source[source.index("Xb0_delay "):source.index(".control")])
        step = d["step_ps"]
    else:
        ff, delay = {"tt": (1.794, 2.208), "ff": (1.858, 2.247), "ss": (1.463, 1.878)}[tag]
        for i, pin in enumerate(tree["leaves"]):
            load = ff*(tree["launch"]+tree["capture"]).count(pin) + delay*tree["drivers"].count(pin)
            text.extend([f"Cload{i} {pin} 0 {load:g}f", f".save v({pin})"])
        step = {"tt": 4, "ff": 3, "ss": 8}[tag]
    stop = 14*period
    text.extend([*GATE_LINES, *tree["cells_and_wires"],
                 ".save v(raw) v(permit) v(clk)", ".control", "set num_threads=1",
                 f"tran {step}p {stop}p 0 {step}p", "write trace.raw all", "quit", ".endc", ".end", ""])
    (work / "run.sp").write_text("\n".join(text))
    run.simulate(work)
    return measurements(work, tag, period, flops)


def measurements(work, tag, period, flops):
    tree = json.loads((hd.HERE.parent / "sync/clock.json").read_text())
    vdd = run.CORNERS[tag][0]
    time, signals = read_raw(work / "trace.raw", 14*period)

    def span(values):
        items = list(values)
        return [round(min(items), 2), round(max(items), 2)]

    def measure(pin):
        traces = [edges(time, signals[pin], x*vdd) for x in (.1, .2, .5, .8, .9)]
        for sample in traces:
            lengths = widths(sample)
            if len(lengths) != 8 or min(lengths) <= 0:
                raise ValueError(f"{pin}: missing or extra pulse")
        nominal = traces[2]
        delay = [t-i*period for i,t in enumerate(nominal["rise_ps"], 4)]
        if not 0 < min(delay) <= max(delay) < period:
            raise ValueError(f"{pin}: rising edge outside source slot")
        slew = [abs(b-a) for k in ("rise_ps", "fall_ps")
                for a,b in zip(traces[1][k], traces[3][k], strict=True)]
        low = [r-f for r,f in zip(nominal["rise_ps"][1:], nominal["fall_ps"][:-1], strict=True)]
        return dict(delay_ps=delay, high_ps=widths(nominal), low_ps=low, slew_ps=slew)

    root = measure("clk")
    leaves = [measure(p) for p in tree["leaves"]]
    result = dict(pulses=8, **{key:span(rows) for key,rows in root.items()},
                  leaves={key:span(t for leaf in leaves for t in leaf[key]) for key in root},
                  deck_sha256=hd.digest(work / "run.sp"),
                  samples_sha256=payload_sha256(work / "trace.raw"))
    if flops:
        # A common D pulse spans the second edge. Check every loaded flop
        # at the next raw rise before it sees that rise on its own leaf.
        reads = [bisect_left(time, i*period) for i in range(5, 13)]
        for bit in range(104):
            q = signals[f"q{bit}"]
            for i, k in enumerate(reads):
                # Both samples bracketing the read must be in the expected band.
                if (min(q[k-1:k+1]) < .9*vdd if i == 1 else max(q[k-1:k+1]) > .1*vdd):
                    raise ValueError(f"incorrect Q sample at flop {bit}, cycle {i}")
        result["checked_q_samples"] = 104*len(reads)
        drivers = [measure(f"b{i}_src") for i in range(4)]
        result["spine_input_delay_ps"] = span(t for p in drivers for t in p["delay_ps"])
    return result
