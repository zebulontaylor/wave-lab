"""Signal-level register placement and timing in the compact dot product."""

from collections import Counter
import numpy as np
from matplotlib.patches import Rectangle
from matplotlib.lines import Line2D

from style import (BLUE, GREY, INK, ORANGE, PURPLE, SOFT, TEAL, caption, field, line,
                   numeric, panel, rows, sheet, tag)


def kernel():
    return {r["node"]:r for r in rows("compiler/nodes.csv")}


def plan(variant):
    return {r["node"]:r for r in rows("compiler/assignments.csv") if r["variant"]==variant}


def horizontal(depth):
    gates = kernel()
    return {e["source"] for e in rows("compiler/edges.csv")
            if int(gates[e["source"]]["depth"]) <= depth and
            (int(gates[e["target"]]["depth"])>depth or gates[e["target"]]["role"]=="capture")}


def adder_slice(ax, after):
    """Show add6_4. The XNOR and carry share two inputs, independently of the cut."""
    nodes = kernel()
    names = {i:nodes[f"_{i}_"]["signal"] for i in (179,154,183,190,187,189)}
    cut = 9.48 if after else 5.02
    ax.set_xlim(0,11.48)
    ax.set_ylim(-.05,6.13)
    ax.set_axis_off()
    ax.set_title("Compiler placement" if after else "Straight cut after level 7",fontsize=13,pad=5)
    color = BLUE if after else ORANGE

    def wire(*coords):
        ax.plot(*zip(*coords),color=SOFT,lw=1.02,zorder=1)

    def fork(x,y):
        ax.plot(x,y,"o",color=SOFT,ms=3.1,mew=0,zorder=2)

    def block(x,w,edge,top,label):
        ax.add_patch(Rectangle((x,edge),w,top-edge,edgecolor=SOFT,facecolor="white",lw=1.05,zorder=2))
        ax.text(x+w/2,(top+edge)/2,label,ha="center",va="center",fontsize=10.4)

    def ff(y):
        w,h = .49,.64
        ax.add_patch(Rectangle((cut-w/2,y-h/2),w,h,facecolor="white",edgecolor=color,lw=1.35,zorder=4))
        ax.plot([cut-.135,cut,cut+.135],[y-h/2,y-h/2+.14,y-h/2],color=color,lw=1,zorder=5)

    # Crossings only connect at dots. The long branches carry the original inputs.
    for n,y in [(179,5.28),(154,4.45),(183,2.79)]:
        ax.text(1.09,y,names[n],ha="right",va="center",fontsize=11)
        wire((1.2,y),(7.04,y))
    wire((2.08,5.28),(2.08,3.91),(2.51,3.91))
    wire((1.59,4.45),(1.59,3.35),(2.51,3.35))
    fork(2.08,5.28)
    fork(1.59,4.45)
    block(2.51,1.68,3.11,4.15,"XNOR")
    wire((4.19,3.63),(7.04,3.63))
    ax.text(4.47,3.72,"x",ha="center",va="bottom",fontstyle="italic",fontsize=11.2)
    block(7.04,1.73,2.52,5.55,"O22AI")
    block(7.04,1.73,.31,1.76,"XNOR")
    wire((6.31,3.63),(6.31,1.41),(7.04,1.41))
    wire((5.79,2.79),(5.79,.66),(7.04,.66))
    fork(6.31,3.63)
    fork(5.79,2.79)
    for n,y in [(189,4.04),(187,1.035)]:
        wire((8.77,y),(10.09,y))
        ax.text(10.19,y,names[n],ha="left",va="center",fontsize=11)
    for y in ((4.04,1.035) if after else (5.28,4.45,3.63,2.79)):
        ff(y)
    ax.plot([cut,cut],[.33,5.76],color=color,lw=.83,ls=(0,(2,2)),zorder=0)


def compiler_fig():
    gates, schedule = kernel(), plan("pipe2d")
    straight = horizontal(7)
    chosen = {k for k,v in schedule.items() if v["flops"]=="1"}
    if (straight-chosen != {f"_{n}_" for n in (154,163,179,183,190,206)}
            or chosen-straight != {"_187_","_189_"}):
        raise ValueError("the selected adders changed")
    fig = sheet("Register placement in a two-stage dot product", 6.98)
    ax, bx = [fig.add_axes([.065+i*.473,.535,.418,.317]) for i in range(2)]
    adder_slice(ax,False)
    adder_slice(bx,True)
    cx = panel(fig,[.087,.116,.381,.332],"Registers per dot","Depth of the driving gate")
    dx = panel(fig,[.561,.116,.385,.332],"Modeled period (ns)","Registers per dot")
    cx.set_title("Signals crossing the bank",fontsize=12.5)
    dx.set_title("Compiler and 14 straight cuts",fontsize=12.5)
    bins = np.arange(3,9)
    for keys, color, offset, name in ((straight,ORANGE,-.17,"Straight cut"),(chosen,BLUE,.17,"Compiler")):
        counts = Counter(int(gates[n]["depth"]) for n in keys)
        a = [counts[d] for d in bins]
        cx.bar(bins+offset,a,.31,color=color,label=f"{name}   {sum(a)}")
        for x,y in zip(bins+offset,a):
            if y:
                cx.text(x,y+.38,str(y),fontsize=10.2,color=color,ha="center")
    cx.set(xticks=bins,ylim=(0,17.7),yticks=[0,4,8,12,16])
    cx.legend(loc="upper left",handlelength=1.15,borderaxespad=.44)
    options = [r for r in rows("compiler/horizontal.csv") if r["cycles"]=="2"]
    x = field(options,"flops")
    y = field(options,"period_ps")/1000
    dx.scatter(x,y,color=ORANGE,s=26,edgecolors="white",lw=.45,marker="s",zorder=3)
    dx.set(xlim=(6,87),ylim=(2.21,4.42),xticks=[10,25,40,55,70,85],yticks=[2.5,3,3.5,4])
    dx.axhline(2.59,c=GREY,lw=.88,ls=(0,(4,3)))
    dx.plot(21,2.59,"o",color=BLUE,ms=6,mec="white",mew=.45,zorder=4)
    tag(dx,(21,2.59),"21",BLUE,(-5,-10),"right")
    tag(dx,(25,2.59),"25",ORANGE,(6,9))
    tag(dx,(85,2.59),"2.59 ns",SOFT,(-2,10),"right")
    return caption(fig, [
        (ax,"Four flip-flops on the dotted line store the three inputs to adder add6_4 and the shared XNOR result x. Dots mark branches."),
        (bx,"Moving the sum gate alone would cost an extra register. Moving both gates ahead of the bank leaves only s6[4] and c6[4] to store."),
        (cx,"Two level-7 XORs elsewhere move after the bank. Their inputs already cross it, saving two more registers."),
        (dx,"At 2.59 ns in the same delay model, the compiler uses 21 flip-flops per dot. The smallest straight cut that meets this limit needs 25."),
    ])
