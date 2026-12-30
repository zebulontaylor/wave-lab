"""Timing bands, local overlap and routed capture limits for a four-product sum."""

from collections import defaultdict
import csv
import gzip
import json
import sys

import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D

from style import (BLUE, GRID, GREY, HERE, INK, ORANGE, PURPLE, RED, SOFT, TEAL,
                   band, caption, field, line, numeric, panel, rows, sheet, tag)

sys.path.insert(0, str(HERE.parents[2]/"wave-array/surfing"))
import graph


def dots(name, folder):
    return [r for r in rows(folder/"levels.csv") if r["case"] == name]


def xor_fig(folder=HERE/"dot"):
    fig = sheet("Bit 8 of the dot product, launch 2", 5.3)
    panels = []
    records = rows(folder/"waveforms.csv")
    for k, (name, title) in enumerate((("original", "Original timing chain"), ("full", "Faster timing chain"))):
        data = [r for r in records if r["case"] == name and r["launch"] == "2"]
        e = next(r for r in rows(folder/"xor.csv") if r["case"] == name and r["launch"] == "2")
        t = field(data, "t_ps")
        ax = panel(fig, [.076+.475*k, .495, .417, .264], "XOR inputs (V)" if k == 0 else "", "")
        bx = panel(fig, [.076+.475*k, .125, .417, .315], "Output (V)" if k == 0 else "", "Time from launch (ps)")
        for a in (ax,bx):
            a.set(xlim=(1150, 1805), xticks=np.arange(1200,1801,100), yticks=[0,.9,1.8], ylim=(-.12,2.10))
            a.axhline(.9, color=GREY, lw=.8, ls=":")
        panels.append((ax,bx))
        ax.tick_params(labelbottom=False)
        ax.set_title(title, fontsize=13, pad=7)
        for pin, c, ls in (("n464", BLUE, "-"), ("n466", ORANGE, "-"), ("f474", GREY, "--")):
            ax.plot(t, field(data, pin), color=c, lw=1.55, ls=ls)
        start = np.interp(.9, field(data,"n466")[:field(data,"n466").argmax()+1], t[:field(data,"n466").argmax()+1])
        stop = start + float(e["overlap_ps"])
        ax.axvspan(start, stop, color=TEAL, alpha=.13, lw=0)
        ax.plot([start, stop], [.9,.9], color=TEAL, lw=2.4, solid_capstyle="butt")
        tx = 1250 if k == 0 else 1640
        ax.annotate(f'{float(e["overlap_ps"]):.1f} ps', ((start+stop)/2, .9), xytext=(tx, 1.25),
                    fontsize=11, color=TEAL, ha="center", va="center",
                    arrowprops=dict(arrowstyle="-", color=TEAL, lw=.9, shrinkB=3))
        bx.plot(t, field(data,"n474"), color=TEAL, lw=1.65)
        bx.plot(t, field(data,"q8"), color=INK, lw=1.4)
        peak = float(e["peak_v"])
        if name == "original":
            tag(bx, (1580, peak), f"{peak:.3f} V peak", TEAL, (0, 14), "center")
            tag(bx, (1775, 1.8), "Stored 505", INK, (0,-12), "right")
        else:
            tag(bx, (1775, .03), "Stored 249", INK, (0,14), "right")
    fig.legend([Line2D([],[],lw=1.7,color=c,ls=ls) for c,ls in ((BLUE,"-"),(ORANGE,"-"),(GREY,"--"),(TEAL,"-"),(INK,"-"))],
               ["XOR 464", "Buffer 466", "FAST", "XOR 474, zero rail", "Stored bit 8"],
               ncol=5, loc="upper center", bbox_to_anchor=(.52,.896), borderaxespad=0)
    return caption(fig, [
        (panels[0][0], "The original timing chain leaves 44.9 ps with both zero rails above half supply. FAST rises after the first rail falls."),
        (panels[1][0], "With faster timing inverters, the two inputs overlap for 96.2 ps. FAST rises during the overlap."),
        (panels[0][1], "The zero rail of XOR 474 peaks below 0.9 V. Bit 8 stays high, so the receiver stores 505."),
        (panels[1][1], "The zero rail drives the receiver low. The stored sum is 249, the expected result."),
    ])


def ordered_levels(g):
    """Reduce crossings while keeping every gate in its physical logic level."""
    levels = [list(g["inputs"])] + [[n["id"] for n in g["nodes"] if n["level"] == j]
                                    for j in range(1, g["depth"]+1)]
    sources = {n["id"]:n["args"] for n in g["nodes"]}
    loads = defaultdict(list)
    for n, args in sources.items():
        for pin in args:
            loads[pin].append(n)
    levels[-1] = list(g["outputs"])
    for _ in range(12):
        for indices, neighbors, step in ((range(len(levels)-2,-1,-1), loads, 1),
                                          (range(1,len(levels)-1), sources,-1)):
            for j in indices:
                order = {n:k for k,n in enumerate(levels[j+step])}
                levels[j].sort(key=lambda n:sum(order[k] for k in neighbors[n])/len(neighbors[n]))
    return levels


def connections(ax, case, folder):
    g = graph.build("dot4")
    levels = ordered_levels(g)
    nodes = {n["id"]:n for n in g["nodes"]}
    positions = {n:(j, y) for j, group in enumerate(levels)
                 for n, y in zip(group, np.linspace(0,1,len(group)),strict=True)}
    wires = [[positions[pin],positions[n["id"]]] for n in g["nodes"] for pin in n["args"]]
    ax.add_collection(LineCollection(wires, color="#92999D", alpha=.64, lw=.46))
    ax.scatter(*zip(*positions.values()), s=4.3, c="#596166", linewidths=0, zorder=3)
    with gzip.open(folder/"pulses.csv.gz","rt") as f:
        data = {int(r["gate"]):(float(r["arrival_ps"]), int(r["bit"])) for r in csv.DictReader(f)
                if r["case"] == case and r["launch"] == "2" and r["status"] == "pass"}
    for i, color, symbol in ((464,BLUE,"o"),(466,ORANGE,"s")):
        path = [474,i]
        while i in nodes:
            n = nodes[i]
            if n["op"] == "smaj":
                i = sorted((a for a in n["args"] if data[a][1]==data[i][1]), key=lambda a:data[a][0])[1]
            else:
                i = max(n["args"],key=lambda a:data[a][0])
            path.append(i)
        ax.plot(*zip(*(positions[j] for j in path)), color=color, lw=1.55, marker=symbol,
                ms=4.4, mew=.4, mec="white", zorder=4)
    tag(ax,positions[464],"XOR 464", BLUE, (-2,10), "right", 10.5)
    tag(ax, (15, .74), "Buffer 466", ORANGE, (8,0), "left", 10.5)
    ax.plot([14,15],[positions[466][1],.74],color=ORANGE, lw=.85, ls=":")
    ax.scatter(*positions[474],color=INK,marker="D",s=25, zorder=5)
    tag(ax,positions[474],"Bit 8", INK,(8,0))
    for j,i in enumerate(g["outputs"]):
        if j in (0,9):
            tag(ax,positions[i],f"Bit {j}",SOFT,(8,0),size=10)
    ax.set(ylim=(-.05,1.05), yticks=[])
    ax.spines.left.set_visible(False)
    ax.spines.bottom.set_visible(False)


def dot_fig(folder=HERE/"dot"):
    fig = sheet("Four-term dot product, eight launches at 1 ns intervals", 7.65)
    ax = panel(fig, [.088, .615, .818, .266], "Arrival from launch (ps)", "")
    bx = panel(fig, [.088, .345, .818, .238], "Latest − earliest (ps)", "")
    cx = panel(fig, [.088, .099, .818, .203], "", "Logic level")
    for a in (ax,bx,cx):
        a.set(xlim=(-.05,15.05), xticks=np.arange(16))
        a.grid(axis="x", lw=.5, ls=(0,(2,3)), color=GRID)
    for a in (ax,bx):
        a.tick_params(labelbottom=False)
    cx.set_xticks(range(16),["TX",*map(str,range(1,16))])
    ax.set(ylim=(0,2630), yticks=np.arange(0,2501,500))
    numeric(ax)
    bx.set(ylim=(-5,150), yticks=np.arange(0,141,35))
    styles = [("off", "FAST off", "#505565", "^"),("original","Original timing chain", RED,"s"),
              ("full","Faster timing chain",TEAL,"o"),("cut","Faster chain with registers",PURPLE,"D")]
    for name, label, c, marker in styles:
        data = [r for r in dots(name, folder) if r["complete"] == "True"]
        if not data:
            continue
        groups = [data]
        if name == "cut":
            pos = next(i for i,r in enumerate(data) if r["kind"]=="relaunch")
            groups = [data[:pos],data[pos:]]
        for n, group in enumerate(groups):
            x = field(group,"level")
            band(ax,x,field(group,"early_ps"),field(group,"late_ps"),c,.22,1.25)
            line(bx,x,field(group,"span_ps"),c,marker,1,"--" if name=="cut" and not n else "-")
        if name == "cut":
            for a, y, target in ((ax,"late_ps","early_ps"),(bx,"span_ps","span_ps")):
                origin = float(data[pos-1][y])
                final = float(data[pos][target])
                a.annotate("", (8,final),xytext=(8,origin),
                           arrowprops=dict(arrowstyle="-|>",lw=1.25,color=c,shrinkA=4,shrinkB=4))
            tag(ax, (8, 1490),"21 registers",c,(-10,0),"right")
        elif name in ("off","original"):
            end = int(data[-1]["level"])
            tag(bx,(end,float(data[-1]["span_ps"])), "First runt at level 6" if name=="off" else "Bit 8 missing at level 15",
                c,(-4,14) if name=="off" else (-5,13),"right")
    fig.legend([Line2D([],[],marker=m,color=c,lw=1.45,ms=4) for _,_,c,m in styles],
               [label for _,label,_,_ in styles], loc="upper center", ncol=4, bbox_to_anchor=(.51,.921),
               columnspacing=1.85, borderaxespad=0)
    for name,c,dy in (("full",TEAL,5),("cut",PURPLE,-5)):
        valid = [r for r in dots(name, folder) if r["level"]=="15" and r["complete"]=="True"]
        if valid:
            span = float(valid[0]["span_ps"])
            tag(bx, (15,span), f"{span:.1f}", c, (7,dy))
    connections(cx, "full", folder)
    return caption(fig, [
        (ax, "Each band spans the first and last rising rails at a level across eight words. The register bank adds a cycle to the read time."),
        (bx, "The cut narrows the spread from 50.8 to 10.2 ps at relaunch. Each line stops before the first missing or undersized pulse."),
        (cx, "The paths in blue and orange follow the enabling inputs to bit 8 on launch 2. Gray lines show the other connections."),
    ])


def route_fig():
    fig = sheet("Routed dot products at a 3.444 ns period", 6.45)
    panels = []
    levels = rows("tree_sta/levels.csv")
    designs = (("original","Original wave",BLUE), ("csa5","Carry-save wave, 185 delay cells",TEAL),
               ("cut","22 registers after the low sum",PURPLE))
    for k,(name,label,col) in enumerate(designs):
        left = .073+.31*k
        ax = panel(fig,[left,.557,.272,.286],"Arrival from launch (ns)" if not k else "","Logic level")
        bx = panel(fig,[left,.123,.272,.286],"Arrival at result D (ns)" if not k else "","Result bit")
        panels.append(ax)
        ax.set_title(label, fontsize=12.3, pad=8)
        for a in (ax,bx):
            a.set(ylim=(.4,7.4),yticks=[1,2,3,4,5,6,7])
        groups = [r for r in levels if r["design"] == name and r["point"]!="output_Q"]
        at = 0
        ticks, labels = [],[]
        for stage in sorted(set(r["stage"] for r in groups)):
            group = [r for r in groups if r["stage"]==stage]
            x = at+np.arange(len(group))
            lo,hi = field(group,"early_ps")/1000, field(group,"late_ps")/1000
            band(ax, x[:-1],lo[:-1],hi[:-1],col,.18,1.3)
            for bound in (lo,hi):
                ax.plot(x[-2:],bound[-2:],color=col,ls=":",lw=1)
                ax.plot(x[:-1],bound[:-1],color=col,marker="o",ms=2.75,lw=0)
            ax.vlines(x[-1],lo[-1],hi[-1],color=col,lw=2.0)
            ax.plot([x[-1],x[-1]],[lo[-1],hi[-1]],color=col,marker="_",ls="none",ms=8,mew=1.5)
            if at:
                ax.annotate("",(at,lo[0]),xytext=(at-1,prev_high),
                            arrowprops=dict(arrowstyle="-|>",color=col,lw=1.3,shrinkB=1))
                tag(ax,(at,hi[0]),"90 ps",col,(-7,9),"right")
            if group[-1]["point"]=="cut_D":
                tag(ax,(x[-1],lo[-1]),"2,789 ps",col,(-9,19),"right")
                prev_high = hi[-1]
            every = 3 if name != "cut" else 4
            for i in range(0,len(group)-1,every):
                ticks.append(x[i])
                labels.append("Q" if not i else str(i))
            ticks.append(x[-1])
            labels.append("D")
            at = x[-1]+1
        ax.set(xlim=(-.4,x[-1]+.65), xticks=ticks, xticklabels=labels)
        bits = [r for r in rows("tree_sta/bits.csv") if r["design"]==name]
        x = field(bits,"bit")
        lo,hi = field(bits,"early_ps")/1000,field(bits,"late_ps")/1000
        bx.set(xlim=(-.53,9.53),xticks=x)
        for i,v,w in zip(x,lo,hi,strict=True):
            bx.vlines(i,v,w,color=col,lw=1.7)
            bx.plot([i,i],[v,w],marker="_",ls="none",color=col,ms=9,mew=1.6)
        tag(bx,(9,hi[-1]),f'Bit 9 spans {(hi[-1]-lo[-1])*1000:,.0f} ps',col,(1,14),"right")
    return caption(fig, list(zip(panels, [
        "Bands span the pins at each logic level. The original wave reaches bit 0 well before the high bits. Bars below show each bit’s range.",
        "Adding delay to short branches groups the result arrivals. The last two bits still span more than 2 ns each.",
        "The spread across the 22 registers falls from 2,789 ps at D to 90 ps at Q. The high-bit reduction widens it to 2,592 ps at result D.",
    ], strict=True)))


def capture_fig():
    fig = sheet("Dot-product capture windows, second edge at 6.888 ns", 4.65)
    panels = []
    for k,(name,header,col) in enumerate((("original","Original wave",BLUE),
                                           ("csa4","Carry-save, 141 delay cells",ORANGE),
                                           ("csa5","Carry-save, 185 delay cells",TEAL))):
        ax = panel(fig, [.064+.315*k,.167,.271,.638], "Result bit" if not k else "", "Capture time from launch (ns)")
        data = [r for r in rows("tree_sta/bits.csv") if r["design"]==name]
        panels.append(ax)
        ax.set_title(header, fontsize=12.3, pad=12)
        ax.grid(axis="y", visible=False)
        ax.grid(axis="x", color=GRID, lw=.55)
        ax.set(yticks=range(10), xlim=(1.3,7.9) if not k else (4.1,7.9),
               xticks=[2,3,4,5,6,7] if not k else np.arange(4.5,7.95,.5), ylim=(-.6,10))
        ax.axvline(6.888, color=INK, lw=1, ls=(0,(4,2)))
        starts, ends = field(data,"earliest_capture_ps")/1000,field(data,"latest_capture_ps")/1000
        if starts.max() < ends.min():
            ax.axvspan(starts.max(), ends.min(), color=col,alpha=.1, lw=0)
        else:
            ax.axvspan(ends.min(),starts.max(),color=RED,alpha=.105, lw=0)
        for bit,(lo,hi) in enumerate(zip(starts,ends,strict=True)):
            if lo <= hi:
                ax.hlines(bit,lo,hi,color=col,lw=2.3)
                ax.plot([lo,hi],[bit,bit],ls="none",marker="|",mew=1.45,ms=8,color=col)
            else:
                ax.plot([hi,lo],[bit,bit],ls=":",lw=1,color=RED)
                ax.plot((hi+lo)/2,bit,marker="x",color=RED,ms=6,mew=1.2)
        if name=="original":
            tag(ax,(4.39,9.67),"717 ps gap",RED,(0,0),"center")
        else:
            offset = int(round((ends.min()-6.888)*1000))
            tag(ax,(6.78,9.7),f"Hold {offset:+d} ps".replace("-", "−"), RED if offset<0 else TEAL,(0,0),"right")
    return caption(fig, list(zip(panels, [
        "Bars run from setup to next-word hold. The red gap separates incompatible limits. Crosses mark bits with no valid time.",
        "Orange shading marks the shared window. The second edge (dashed) is 15 ps too late for bit 8.",
        "All ten windows include the second edge. Bit 7 limits the hold margin to 208 ps.",
    ],strict=True)))


def skew_fig():
    fig = sheet("Input overlap and timing at the last XOR", 4.65)
    data = [r for r in rows("xor/events.csv") if r["step_ps"]=="1.25" and
            (r["case"] == "original_original" or r["case"].startswith("shift_"))]
    axes = []
    for k, j in enumerate((2,6)):
        ax = panel(fig,[.08+.477*k,.16,.41,.57],"Zero-rail peak (V)" if not k else "",
                   "Later input rise − FAST rise (ps)")
        axes.append(ax)
        sel = [r for r in data if int(r["launch"]) == j]
        ax.set(yticks=[.3,.6,.9,1.2,1.5,1.8], ylim=(.24,2.025), xlim=(-102,40), xticks=range(-100,41,25))
        ax.axhline(1.62, color=INK, lw=.9, dashes=(5,3))
        ax.axhline(.9, color=GREY, lw=.9, ls=":")
        first = next(r for r in sel if r["case"]=="original_original")
        ax.set_title(f'Launch {j}, original overlap {float(first["overlap_ps"]):.1f} ps',fontsize=12.5,pad=6)
        for inc, c, m in ((0,BLUE,"o"),(10,ORANGE,"s"),(20,TEAL,"D")):
            samples = sorted([r for r in sel if int(r["advance_466_ps"])==inc], key=lambda r:-float(r["phase_ps"]))
            line(ax,-field(samples,"phase_ps"),field(samples,"peak_v"),c,m,1)
            wrong = [r for r in samples if r["q_read"] != r["expected"]]
            ax.scatter(-field(wrong,"phase_ps"),field(wrong,"peak_v"),color=RED,marker="x",s=42,lw=1.4,zorder=5)
    handles = [Line2D([],[],color=c,ls=ls,marker=m,ms=5,lw=1.5)
               for c,ls,m in ((BLUE,"-","o"),(ORANGE,"-","s"),(TEAL,"-","D"),(RED,"none","x"),(INK,"--",""))]
    fig.legend(handles,["Original overlap","10 ps more","20 ps more","Wrong stored bit","90% of supply"],
               loc="upper center",ncol=5,bbox_to_anchor=(.52,.876),borderaxespad=0)
    return caption(fig, [
        (axes[0],"The isolated XOR sees the recorded inputs. Moving FAST alone can change the stored bit while the output still falls short of 1.62 V."),
        (axes[1],"At 39.9 ps of overlap, all six FAST settings leave the old bit in place. Adding 20 ps of overlap passes both launches at all six settings."),
    ])


def adder_fig():
    fig = sheet("Arrival spread in two 2-bit adders",4.65)
    ax = panel(fig,[.071,.162,.258,.62],"Time (ps)","Logic level")
    bx = panel(fig,[.39,.162,.26,.62],"Latest − earliest (ps)","Logic level")
    cx = panel(fig,[.724,.162,.244,.62],"Carry delay (ps)","Second agreeing input (ps)")
    ax.set_title("Extracted wiring, 3 + 1",fontsize=12.5)
    bx.set_title("All 16 input pairs",fontsize=12.5)
    cx.set_title("Level 9 majority gate",fontsize=12.5)
    data = rows("arithmetic/macro.csv")
    for fast,c,symbol in (("on",TEAL,"o"),("off",BLUE,"s")):
        p = [[r for r in data if r["fast"]==fast and int(r["level"])==j] for j in range(6)]
        shifts = [max(abs(field(t,"shift_ps"))) for t in p]
        widths = [max(field(t,"late_ps"))-min(field(t,"early_ps")) for t in p]
        line(ax,range(6),widths,c,symbol,1)
        line(ax,range(6),shifts,c,symbol,1,"--")
        if fast == "off":
            tag(ax,(5,widths[-1]),"FAST off",c,(0,11),"right")
        else:
            tag(ax,(2,widths[2]),"FAST on",c,(2,-13),"center")
    ax.set(xlim=(-.05,5.08),xticks=range(6),ylim=(0,96))
    data = [r for r in rows("arithmetic/levels.csv") if r["corner"]=="tt"]
    line(bx, field(data,"level"),field(data,"root_span_ps"),TEAL,"o",1)
    bx.set(xlim=(.9,10.1),xticks=range(1,11),ylim=(0,27))
    tag(bx,(9,23.584),"23.58",TEAL,(-5,10),"right")
    tag(bx,(5,4.18),"4.18",TEAL,(0,14),"center")
    for count,c,m,label in (("3",BLUE,"o","3 agree"), ("2",ORANGE,"s","2 agree")):
        votes = [r for r in rows("arithmetic/votes.csv") if r["corner"]=="tt" and r["votes"]==count]
        cx.scatter(field(votes,"ready_ps"),field(votes,"delay_ps"),color=c,marker=m,s=32,
                   linewidth=.55,edgecolor="white",zorder=4)
        tag(cx,(569.4,65 if count=="3" else 71),label,c,(0,0),"center")
    cx.set(xlim=(566.25,571),xticks=range(567,572),ylim=(54,81))
    return caption(fig, [
        (ax,"Solid lines give the span across pins, words and two transmitter settings. Dashes give the largest shift of the same pin on the same word."),
        (bx,"In a separate ten-level circuit, the spread across operand pairs shrinks through level 5, then peaks at the carry gate."),
        (cx,"The second agreeing input arrives within 4 ps across the 16 pairs. The carry rises sooner when all three inputs agree."),
    ])


def placement_fig():
    fig = sheet("FAST placement in the dot product, 10,240 modeled words", 4.75)
    ax = panel(fig, [.074,.16,.384,.603], "Nominal spread (ps)", "Logic level")
    bx = panel(fig, [.557,.16,.39,.603], "Largest matched shift (ps)", "Logic level")
    data = rows("tree_replay/levels.csv")
    shapes = (("full","All 452 gates",TEAL,"o"),("arithmetic","238 arithmetic gates",ORANGE,"s"),
              ("fanout2","238 gates driving two loads",BLUE,"^"))
    for design,_,c,m in shapes:
        group = [r for r in data if (r["split"],r["design"],r["offset_ps"])==("holdout",design,"0")]
        if len(group)!=16 or any(int(r["invalid_words"]) for r in group):
            raise ValueError("expected all levels to pass")
        for a,key,limit in ((ax,"span_ps",90),(bx,"shift_abs_max_ps",80)):
            x, y = field(group,"level"), field(group,key)
            line(a,x,y,c,m,1)
            a.set(xticks=range(0,16,3), xlim=(-.1,15.1), ylim=(-2,limit))
            tag(a,(15,y[-1]),f"{y[-1]:.1f}",c,(6,0))
    fig.legend([Line2D([],[],color=c,marker=m,ms=4.6,lw=1.55) for _,_,c,m in shapes],
               [s[1] for s in shapes], loc="upper center", ncol=3, bbox_to_anchor=(.51,.875), borderaxespad=0)
    return caption(fig, [
        (ax,"With fixed launch timing, assisting the arithmetic gates gives the smallest modeled span across all ten output bits and words."),
        (bx,"Moving the same inputs from 35 ps early to 35 ps late changes an output by up to 8.3 ps with full assistance and 28.4 ps with arithmetic only."),
    ])


def cuts_fig():
    fig = sheet("Register placement in the dot product, 10,240 modeled words",4.95)
    data = rows("tree_replay/cuts.csv")
    ax = panel(fig, [.076,.155,.396,.588], "Output spread (ps)", "Last level before registers")
    bx = panel(fig, [.572,.155,.396,.588], "Smallest timing margin (ps)", "Last level before registers")
    ax.set(ylim=(0,55),yticks=range(0,51,10))
    bx.set(ylim=(-235,292),yticks=range(-200,251,100))
    for a in (ax,bx):
        a.set(xlim=(5.8,14.2),xticks=range(6,15))
        a.axvspan(11.5,14.2,color=RED,alpha=.065,lw=0)
    bx.axhline(0,lw=1,color=GREY)
    shapes = (("full","All gates",TEAL,"o"),("arithmetic","Arithmetic gates",ORANGE,"s"))
    for design,_,c,m in shapes:
        group = [r for r in data if (r["split"],r["design"],r["offset_ps"],r["estimated_only"])==
                 ("holdout",design,"0","0")]
        valid = [r for r in group if float(r["guarded_slack_ps"])>=0 and not int(r["invalid_words"])]
        x = field(valid,"cut")
        line(ax,x,field(valid,"output_span_ps"),c,m,1)
        line(bx,x,field(valid,"guarded_slack_ps"),c,m,1)
        invalid = [r for r in group if int(r["cut"])>=x[-1]]
        line(bx,field(invalid,"cut"),field(invalid,"guarded_slack_ps"),c,m,1,"--")
    for level, label in ((8,"21 bits"), (10,"15 bits")):
        at = next(r for r in data if (r["split"],r["design"],r["offset_ps"],r["cut"])==
                  ("holdout","arithmetic","0",str(level)))
        tag(ax,(level,float(at["output_span_ps"])),label,ORANGE,(-1,-16),"center")
    tag(ax,(12.9,29),"Setup\nviolation",RED,(0,0),"center")
    tag(bx,(10,88.07),"+88 ps",ORANGE,(-14,-7),"right")
    fig.legend([Line2D([],[],color=c,marker=m,lw=1.6,ms=4.6) for _,_,c,m in shapes],
               [s[1] for s in shapes], loc="upper center", ncol=2, bbox_to_anchor=(.52,.877),borderaxespad=0)
    return caption(fig, [
        (ax,"Each point moves the whole bank. With arithmetic assistance, moving from level 8 to 10 saves six registers and narrows the final spread."),
        (bx,"The bank captures at 1.5 ns and the output is read at 3 ns. After level 11, data arrives too late for the register setup budget."),
    ])
