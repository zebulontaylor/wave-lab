"""Draw the latency envelopes and the full-width, phase and jitter comparisons."""

import argparse
from collections import defaultdict
from contextlib import ExitStack
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np

import schedule
from variation.surfing import Pulse, SOURCE

from trees import (adder_fig, capture_fig, cuts_fig, dot_fig, placement_fig, route_fig, skew_fig, xor_fig)
from multiplier import array_fig, multiplier_fig, selected_fig, wire_fig
from branches import banks_fig, bitspread_fig, frontiers_fig
from choices import compiler_fig
from comparison import activity_fig, designs_fig, matched_fig, spread_fig
from clock_effects import clock_fig, glitch_fig
from experiments import launch_fig
from tile import flight_fig, layout_fig, overlap_fig, pairs_fig
from propagation import repair_fig, saturation_fig, transistor_fig
from carry import (cell_fig, cell_pulse_fig, compressor_fig, fork_fig,
                   low_fig, race_fig, storage_fig)
from style import (BLUE, BUILD, GREY, ORANGE, PURPLE, RED, SOFT, TEAL, band,
                   caption, field, line, numeric, panel, rows, sheet, tag)


def chain_data(run, key="latency_ps", folder="chain"):
    levels = defaultdict(dict)
    for row in rows(f"{folder}/events.csv"):
        if row["role"] == "trial" and row["run"] == run:
            levels[int(row["depth"])][float(row["offset_ps"])] = float(row[key])
    if sorted(levels) != list(range(25)):
        raise ValueError(f"missing stage in {run}")
    return np.array([[levels[j][k] for k in sorted(levels[0])] for j in range(25)])


def chain_fig():
    fig = sheet("AND chain, nine launch offsets from −80 to +80 ps")
    ax = panel(fig, [.083, .163, .385, .675], "Arrival from nominal launch (ps)")
    bx = panel(fig, [.56, .163, .389, .675], "Latest − earliest (ps)")
    x = np.arange(25)
    for a in (ax, bx):
        a.set(xlim=(0, 24.4), xticks=x[::4])
    ax.set(ylim=(-110, 1910), yticks=[0, 400, 800, 1200, 1600])
    numeric(ax)
    bx.set(ylim=(-4, 176), yticks=np.arange(0, 161, 40))
    ax.axhline(960, color=GREY, lw=1, dashes=(4, 3))
    ax.text(.65, 1003, "Next launch", fontsize=11, color=SOFT)
    for run, name, col, marker, label_y in (
            ("tt_ground", "FAST off", BLUE, "o", 160),
            ("tt_every4", "Every 4th", ORANGE, "s", 56),
            ("tt_every2", "Every 2nd", PURPLE, "^", 22),
            ("tt_every", "Every gate", TEAL, "D", 5)):
        vals = chain_data(run)
        span = np.ptp(vals, axis=1)
        if run in ("tt_ground", "tt_every"):
            band(ax, x, vals.min(1), vals.max(1), col, .23)
            ax.plot(x, vals[:, 4], color=col, lw=1.1, ls=(0, (2, 2)))
        line(bx, x, span, col, marker)
        value = f"{span[-1]:.1f}" if span[-1] >= .1 else "<0.1"
        bx.plot([24.2, 25.45], [span[-1], label_y], color=col, lw=.95)
        bx.annotate(f"{name}   {value}", (24, span[-1]), xytext=(25.85, label_y),
                    ha="left", va="center", color=col, fontsize=10.7,
                    annotation_clip=False)
    bx.set_xlim(0, 35)
    bx.spines.bottom.set_bounds(0, 24)
    ax.text(15.5, 1575, "FAST off", color=BLUE)
    ax.text(16.8, 710, "FAST at\nevery gate", color=TEAL)
    return caption(fig, [
        (ax,"Bands span the earliest and latest rising edges. The dashed trace in each band uses the nominal launch time."),
        (bx,"Each step down occurs at an assisted gate. The FAST steps are 57, 66 and 69 ps for strides of one, two and four gates."),
    ])


def routed_fig():
    fig = sheet("64-bit parity tree, 1,012 ps period")
    ax = panel(fig, [.083, .163, .385, .675], "Arrival from launch clock (ps)", "XOR or XNOR level")
    bx = panel(fig, [.56, .163, .411, .675], "Latest − earliest (ps)", "XOR or XNOR level")
    for a in (ax, bx):
        a.set(xlim=(-.12, 6.18), xticks=np.arange(7), xticklabels=["Q", "1", "2", "3", "4", "5", "6"])
        a.axvline(3, color=GREY, lw=1, ls=(0, (3, 3)))
    ax.set(ylim=(610, 2570), yticks=[800, 1200, 1600, 2000, 2400])
    numeric(ax)
    bx.set(ylim=(0, 490), yticks=[0, 100, 200, 300, 400])
    for name, col, marker in (("parity_wave", BLUE, "o"), ("parity_pipe", PURPLE, "s")):
        records = {r["point"]: r for r in rows("routed/envelopes.csv")
                   if r["design"] == name and r["corner"].startswith("tt") and r["period_ps"] == "1012"}
        groups = [["launch_Q", "L1", "L2", "cut_D"], ["cut_Q", "L4", "L5", "output_D"]]
        if name == "parity_wave":
            groups = [["launch_Q", "L1", "L2", "L3", "L4", "L5", "output_D"]]
        for group in groups:
            points = [records[key] for key in group]
            x = field(points, "depth")
            lo, hi = field(points, "early_ps"), field(points, "late_ps")
            band(ax, x, lo, hi, col, .20)
            ax.plot(x, lo, marker, color=col, ms=3.5)
            ax.plot(x, hi, marker, color=col, ms=3.5)
            line(bx, x, hi-lo, col, marker, 1)
    for a, y1, y2 in ((ax, 1364, 1795), (bx, 269, 31)):
        a.annotate("", (3, y2), xytext=(3, y1),
                   arrowprops=dict(arrowstyle="-|>", lw=1.6, color=PURPLE, shrinkA=4, shrinkB=5))
    tag(ax, (3, 1580), "Clocked cut", PURPLE, (-10, 0), "right")
    tag(ax, (6, 2415), "Registered", PURPLE, (-2, 10), "right")
    tag(ax, (6, 1469), "Wave", BLUE, (-2, -12), "right")
    tag(bx, (3, 269), "269 at D", PURPLE, (-5, 15), "right")
    tag(bx, (3, 31), "31 at Q", PURPLE, (7, 1))
    tag(bx, (6, 447), "Wave   447", BLUE, (-6, 9), "right")
    tag(bx, (6, 281), "Registered   281", PURPLE, (-3, 12), "right")
    return caption(fig, [
        (ax,"Bands span the routed arrival bounds at each level. The register at level 3 holds the data until the next clock edge."),
        (bx,"The cut narrows the spread from 269 ps at D to 31 ps at Q. Both designs capture the result on the second edge."),
    ])




def pulse_fig():
    fig = sheet("AND delay and propagation near the unstable crossing")
    gate = Pulse.from_sweep(json.loads(SOURCE.read_bytes()), "tt")
    stable, edge = gate.crossings(gate.hop)
    ax = panel(fig, [.083, .322, .385, .516], "Gate delay (ps)", "")
    bx = panel(fig, [.57, .163, .401, .675], "Phase from intended FAST edge (ps)")
    x = np.array(gate.phase[1:-1])
    y = np.array(gate.delay[1:-1])
    mask = (x >= -140) & (x <= 370)
    x, y = x[mask], y[mask]
    ax.axhspan(gate.hop*.98, gate.hop*1.02, color=ORANGE, alpha=.18, lw=0)
    ax.axhline(gate.hop, color=ORANGE, lw=1, ls="--")
    ax.fill_between(x, .98*y, 1.02*y, color=BLUE, alpha=.19, lw=0)
    ax.plot(x, y, lw=1.8, color=BLUE, marker="o", ms=2.4)
    ax.set(xlim=(-140, 370), xticks=[-100, 0, 100, 200, 300], ylim=(41, 70),
           yticks=[45, 50, 55, 60, 65, 70])
    ax.tick_params(axis="x", labelbottom=False, size=0)
    for point, color, word, shift in [(stable, TEAL, "Stable\n−27.4 ps", (-9, -34)),
                                      (edge, RED, "Unstable\n218.7 ps", (11, -34))]:
        ax.axvline(point, color=color, ls=":", lw=1)
        ax.scatter([point], [gate.hop], c=color, s=38, zorder=4, edgecolors="white", linewidths=.75)
        tag(ax, (point, gate.hop), word, color, shift, "right" if color == TEAL else "left", 10.6)
    ax.text(97, 56.7, "FAST step 53.84 ps", color=ORANGE, ha="center", fontsize=11)
    pulse = fig.add_axes([.083, .163, .385, .102], sharex=ax)
    pulse.plot([-140, -15, 15, 235, 265, 370], [0, 0, 1, 1, 0, 0], lw=1.7, color=SOFT)
    pulse.set(ylim=(-.25, 1.3), yticks=[0, 1], yticklabels=["Low", "High"])
    pulse.set_xlabel("Input phase (ps)")
    pulse.text(125, .28, "FAST", color=SOFT, fontsize=10.5, ha="center")
    for dx, col, symbol in [(-1, TEAL, "o"), (1, RED, "^")]:
        vals = [edge+dx]
        for _ in range(120):
            vals.append(vals[-1] + gate.delay_at(vals[-1]) - gate.hop)
        limit = gate.late_launch(dx)["first_recovery_hazard_stage"]
        n = limit if limit else len(vals)-1
        line(bx, range(n+1), vals[:n+1], col, symbol, 10)
        if limit:
            bx.plot(range(n, 121), vals[n:], color=RED, lw=1.7, dashes=(4, 3))
            bx.scatter(n, vals[n], s=45, color=RED, marker="x", lw=1.8)
            bx.annotate(f"Recovery risk\nat gate {n}", xy=(n, vals[n]), xytext=(8, 1010),
                        ha="left", color=RED, fontsize=11,
                        arrowprops=dict(arrowstyle="-", lw=.9, color=RED, shrinkB=6))
    bx.set(xticks=np.arange(0, 121, 20), xlim=(-1, 122), ylim=(-100, 1420),
           yticks=[0, 300, 600, 900, 1200])
    numeric(bx)
    tag(bx, (119, stable+gate.period), "Next pulse", RED, (0, 12), "right")
    tag(bx, (119, stable), "Intended pulse", TEAL, (0, 13), "right")
    tag(bx, (27, 452), "+1 ps", RED, (-13, 9), "right")
    tag(bx, (25, 39), "−1 ps", TEAL, (14, 17))
    return caption(fig, [
        (ax,"The data delay equals the FAST step at two phases. Only the falling crossing attracts nearby arrivals. Shading shows ±2% variation."),
        (bx,"Launches 1 ps to either side of the late crossing separate. Dashes continue the single-event model beyond the first recovery risk."),
    ])


def bounds_fig():
    fig = sheet("AND chain with ±2% variation in gate delay and FAST step")
    ax = panel(fig, [.083, .163, .385, .675], "Arrival from first FAST edge (ps)")
    bx = panel(fig, [.56, .163, .411, .675], "Latest − earliest (ps)")
    for a in (ax, bx):
        a.set(xlim=(0, 36.6), xticks=np.arange(0, 37, 6))
    ax.set(ylim=(-105, 2525), yticks=[0, 500, 1000, 1500, 2000, 2500])
    numeric(ax)
    bx.set(ylim=(0, 166), yticks=np.arange(0, 161, 40))
    for model, color in (("flat_s", BLUE), ("surf", TEAL)):
        data = [r for r in rows("bounds/series.csv")
                if (r["model"], r["corner"], r["error_pct"]) == (model, "tt", "2")]
        x = field(data, "stage")
        band(ax, x, field(data, "arrival_lo_ps"), field(data, "arrival_hi_ps"), color, .27)
        w = field(data, "arrival_span_ps")
        line(bx, x, w, color, "o" if model=="flat_s" else "D", 6)
        if model == "surf":
            phase = field(data, "phase_span_ps")
            line(bx, x, phase, ORANGE, "s", 6, "--")
            j = int(w.argmin())
            bx.scatter(j, w[j], s=46, facecolor="white", edgecolor=TEAL, lw=1.8, zorder=4)
            bx.annotate("13.54 ps minimum\nafter five gates", (j, w[j]), xytext=(6.6, 50),
                        color=TEAL, fontsize=11,
                        arrowprops=dict(arrowstyle="-", color=TEAL, shrinkB=5))
    tag(ax, (33, 2205), "FAST off", BLUE, (-15, 16), "right")
    tag(ax, (35.9, 1855), "Surfing", TEAL, (0, -22), "right")
    tag(bx, (36, 147.1), "FAST off   147.09", BLUE, (0, 13), "right")
    tag(bx, (36, 77.53), "Surfing, absolute   77.53", TEAL, (1, 13), "right")
    tag(bx, (36, 8.57), "Surfing, local   8.57", ORANGE, (1, 13), "right")
    return caption(fig, [
        (ax,"Bands bound absolute arrivals for a repeated gate with a 53.84 ps launch span. The pulse and data delays vary independently."),
        (bx,"After five gates the absolute spread grows again as the pulse timing drifts. The local spread stays below 9 ps at gate 36."),
    ])


CARRY = {"matched": matched_fig, "activity": activity_fig, "clock": clock_fig, "glitch": glitch_fig, "designs": designs_fig,
         "spread": spread_fig, "compressors": compressor_fig,
         "fork": fork_fig, "saturation": saturation_fig, "cell": cell_fig, "pulse_width": cell_pulse_fig,
         "low_bits": low_fig, "storage": storage_fig,
         "latch": race_fig, "latch_spice": transistor_fig, "repair": repair_fig}

FOUR = {"four_flight": flight_fig, "four_layouts": layout_fig,
        "four_overlap": overlap_fig, "four_pairs": pairs_fig}

PAGES = {**FOUR, "launch": launch_fig, "dot": dot_fig, **CARRY, "compiler": compiler_fig, "signals": selected_fig, "banks": banks_fig, "pins": bitspread_fig,
         "xor": xor_fig, "skew": skew_fig,
         "placement": placement_fig, "cuts": cuts_fig,
         "routes": route_fig, "live": frontiers_fig, "capture": capture_fig,
         "int8": multiplier_fig, "array": array_fig, "wires": wire_fig,
         "adder": adder_fig, "routed": routed_fig, "chain": chain_fig,
         "pulse": pulse_fig, "bounds": bounds_fig}


def render(dest, names):
    dest.mkdir(exist_ok=True, parents=True)
    meta = {"Title": "Timing dispersion in wave, surfing and registered pipelines",
            "Author": "WavePipe", "CreationDate": None, "ModDate": None}
    with ExitStack() as stack:
        pdf = stack.enter_context(PdfPages(dest / "timing-dispersion.pdf", metadata=meta))
        carry = None
        if set(CARRY) <= set(names):
            carry = stack.enter_context(PdfPages(dest / "carry-save.pdf", metadata={
                **meta,"Title":"Arrival spread in a carry-save dot product"}))
        four = None
        if set(FOUR) <= set(names):
            four = stack.enter_context(PdfPages(dest / "four-wave.pdf", metadata={
                **meta,"Title":"Timing through a four-cycle dot-product tile"}))
        for name in names:
            fig = PAGES[name]()
            pdf.savefig(fig)
            if carry and name in CARRY:
                carry.savefig(fig)
            if four and name in FOUR:
                four.savefig(fig)
            fig.savefig(dest / f"{name}.png", dpi=165)
            plt.close(fig)
    (dest / "pages.json").write_text(json.dumps({name:i for i,name in enumerate(names,1)},indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=BUILD)
    parser.add_argument("pages", nargs="*", help="select specific figures")
    args = parser.parse_args()
    render(args.out, args.pages or PAGES)
