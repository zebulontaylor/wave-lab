"""Shared axes and labels for the timing figures."""

import csv
from functools import lru_cache
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.ticker import StrMethodFormatter
import numpy as np


HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[1] / "build/dispersion"
BLUE, TEAL, ORANGE, PURPLE = "#28549B", "#00796B", "#BA561D", "#754595"
GREEN, RED, INK, SOFT = "#50742F", "#AC3248", "#151515", "#333333"
GREY, LIGHT, GRID = "#777777", "#F0F0F0", "#DDDDDD"
DBLUE = "#194171"
matplotlib.rcParams.update({
    "font.family": "STIXGeneral", "mathtext.fontset": "stix", "font.size": 12, "pdf.fonttype": 42,
    "text.color": INK, "axes.labelcolor": SOFT, "axes.edgecolor": "#595959",
    "axes.linewidth": .8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.spines.left": True, "axes.titleweight": "normal", "axes.labelpad": 7,
    "ytick.color": SOFT, "xtick.color": SOFT, "ytick.labelsize": 11, "xtick.labelsize": 11,
    "xtick.major.size": 3, "ytick.major.size": 3, "xtick.major.pad": 5, "ytick.major.pad": 6,
    "legend.frameon": False, "legend.fontsize": 11, "legend.handlelength": 2.1,
    "lines.solid_capstyle": "round", "lines.solid_joinstyle": "round",
    "figure.facecolor": "white", "savefig.facecolor": "white",
    "axes.unicode_minus": True, "axes.axisbelow": True,
})


@lru_cache(None)
def rows(table):
    with (HERE / table).open(newline="") as f:
        return list(csv.DictReader(f))


def field(records, name):
    return np.array([float(r[name]) for r in records])


def sheet(title, height=4.35):
    fig = plt.figure(figsize=(11.4, height))
    fig.suptitle(title, y=.959, fontsize=15)
    return fig


def panel(fig, rect, unit, axis="Gate depth"):
    ax = fig.add_axes(rect)
    ax.grid(axis="y", color=GRID, lw=.55)
    ax.set_xlabel(axis)
    ax.set_ylabel(unit)
    return ax


def line(ax, x, y, color, marker="o", skip=4, style="-", **kwargs):
    return ax.plot(x, y, lw=1.65, color=color, marker=marker, ms=4.7,
                   markevery=skip, mec="white", mew=.65, ls=style, **kwargs)[0]


def band(ax, x, lo, hi, color, opacity=.18, weight=1.35):
    ax.fill_between(x, lo, hi, color=color, alpha=opacity, lw=0)
    ax.plot(x, lo, color=color, lw=weight)
    ax.plot(x, hi, color=color, lw=weight)


def tag(ax, xy, label, color, offset=(5, 0), align="left", size=11):
    ax.annotate(label, xy, xytext=offset, textcoords="offset points",
                ha=align, va="center", color=color, fontsize=size,
                annotation_clip=False)


def numeric(ax):
    ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))




def caption(fig, items):
    """Place panel letters above the axes and matching captions below the figure."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextToPath

    width, height = fig.get_size_inches()
    prop = FontProperties(family="STIXGeneral", size=11.5)
    measure = TextToPath().get_text_width_height_descent
    labels = "abcdef"
    stacked = len({ax.get_position().x0 for ax,_ in items}) == 1
    lines = []
    for label, (ax, description) in zip(labels, items):
        box = ax.get_position()
        fig.text(box.x0-(.054 if stacked else .027), box.y1+.009, label+")", fontsize=12.5, style="italic", va="bottom")
        words = description.split()
        head = 0
        for end in range(1,len(words)+1):
            if measure(" ".join(words[head:end]), prop, False)[0] > width*.877*72:
                lines.append((label if not head else "", " ".join(words[head:end-1])))
                head = end-1
        lines.append((label if not head else "", " ".join(words[head:])))
    extra = (.11 + .208*len(lines))
    scale = height/(height+extra)
    legends = [(lg,lg.get_bbox_to_anchor().transformed(fig.transFigure.inverted()))
               for lg in fig.legends]
    fig.set_size_inches(width, height+extra)
    for ax in fig.axes:
        rect = ax.get_position()
        ax.set_position([rect.x0, 1-(1-rect.y0)*scale, rect.width, rect.height*scale])
    for text in fig.texts:
        x,y = text.get_position()
        text.set_position((x,1-(1-y)*scale))
    for lg, pos in legends:
        lg.set_bbox_to_anchor((pos.x0,1-(1-pos.y0)*scale,pos.width,pos.height*scale))
    for n,(letter,body) in enumerate(lines):
        y = (extra-.009-n*.208)/(height+extra)
        if letter:
            fig.text(.052,y,letter+")",fontsize=11.5,style="italic",va="top")
        fig.text(.074,y,body,va="top",fontproperties=prop)
    return fig
