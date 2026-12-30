"""Compare extracted path bounds and final transitions on identical dot products."""

from matplotlib.lines import Line2D
from matplotlib.ticker import StrMethodFormatter
import numpy as np

from carry import legend, pin_ranges, row_axis
from style import (BLUE, GREY, GRID, ORANGE, PURPLE, SOFT, TEAL, caption, field, line,
                   numeric, panel, rows, sheet, tag)


def spread_fig():
    fig = sheet("Arrival spread before output alignment", 5.5)
    a = panel(fig, [.182,.134,.353,.633], "", "Latest − earliest (ps)")
    b = panel(fig, [.63,.134,.339,.633], "Arrival at D (ns)", "Result bit")
    names = ["control", "sym", "group_sym", "group", "mux", "csa1", "group_mux",
             "fork1", "fork2", "compact1"]
    labels = ["Serial control", "Symmetric", "Grouped symmetric", "Grouped serial",
              "Mux", "Original CSA", "Grouped mux", "One fork delay",
              "Two fork delays", "Compact"]
    routes = {r["trial"].removeprefix("csax_"): r for r in rows("../csa_explore/routes.csv")}
    row_axis(a, labels, (2400,4350), range(2500,4250,250))
    a.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    for i, name in enumerate(reversed(names)):
        x, y = (int(routes[name][f"tt_{key}_ps"]) for key in ("widest","bank"))
        a.hlines(i, x, y, color=GREY, lw=1.4)
        for pos, color, marker, offset, side in [(x, TEAL, "D", -6,"right"), (y, ORANGE, "s", 6,"left")]:
            a.plot(pos, i, marker, color=color, ms=5.2, mew=.45, mec="white")
            tag(a, (pos,i), f"{pos:,}", color, (offset,0), side, 10.3)
    fig.legend(handles=[Line2D([], [], marker=m, color=c, ls="", ms=5.2, label=s)
                        for s,c,m in (("Widest pin",TEAL,"D"),("All ten pins",ORANGE,"s"))],
               loc="center", bbox_to_anchor=(.348,.832), ncol=2, handlelength=1)
    variants = [("csa1","Original CSA",SOFT,"o"), ("fork2","Two delays",BLUE,"s"),
                ("compact1","Compact",TEAL,"D")]
    legend(fig, variants, .832, .793)
    bits = [dict(r,early_ps=r["raw_early_ps"],late_ps=r["raw_late_ps"])
            for r in rows("compressors/bits.csv") if r["corner"]=="tt"]
    bits += [r for r in rows("tree_sta/bits.csv") if r["design"]=="compact1"]
    pin_ranges(b, bits, variants, "design", spacing=.244)
    b.set(ylim=(.85,4.79), yticks=np.arange(1,4.51,.5))
    return caption(fig, [
        (a, "At the typical corner, the grouped mux narrows the widest pin by 167 ps relative to the original carry-save layout. The ten-pin span grows by 182 ps. The compact adder has the smallest span on both measures."),
        (b, "Bars bound early and late arrivals from the launch edge. Two fork delays raise the earliest arrivals on bits 8 and 9. Bit 0 still starts near 1.23 ns, so the extra delays do little to align it with the high bits."),
    ])


LAYOUTS = [
    ("cut", "Registered cut", SOFT, "o"),
    ("compact_mix2", "Compact wave", ORANGE, "^"),
    ("csa5", "Original wave", GREY, "o"),
    ("csax_group_mux_mix", "Grouped mux", GREY, "o"),
    ("csax_low3", "Flops on 0–2", GREY, "o"),
    ("csax_low", "Flops on 0–3", GREY, "o"),
    ("csax_fallpad", "Falling flops", BLUE, "s"),
    ("csax_latchpad", "Latches, 97 delays", PURPLE, "v"),
    ("csax_latchleanfix", "Latches, 15 delays", TEAL, "D"),
]
SELECTED = [LAYOUTS[i] for i in (0,1,6,8)]


def matched(table):
    return [r for r in rows(f"matched/{table}.csv")
            if r["corner"]=="tt" and r["period_ps"]=="3444"]


def matched_fig():
    fig = sheet("Output arrivals on the same 10,000 dot products", 8.42)
    a = panel(fig, [.088,.579,.386,.26], "Last transition at D (ns)", "Result bit")
    b = panel(fig, [.574,.579,.39,.26], "Median word spread (ns)", "Bits changing on one launch")
    c = panel(fig, [.177,.091,.34,.324], "", "Arrival spread (ns)")
    d = panel(fig, [.576,.091,.33,.324], "", "Word spread (ns)")
    legend(fig, SELECTED, .895)
    data = matched("bits")
    pin_ranges(a,data,SELECTED,"design",spacing=.199)
    a.set(ylim=(3.91,6.77),yticks=np.arange(4,6.6,.5))
    a.axvline(3.5, color=GREY, lw=.85, ls=(0,(3,3)))
    b.set(xlim=(1.8,9.2),xticks=range(2,10),ylim=(-.042,1.88),yticks=np.arange(0,1.81,.3))
    for j,(name,_,color,marker) in enumerate(SELECTED):
        subset = [r for r in data if r["design"] == name]
        a.plot(field(subset,"bit")+(j-1.5)*.199,field(subset,"p50_ps")/1000,marker,
               ms=4.6,mew=.45,mec="white",color=color,ls="none")
        subset = [r for r in matched("counts") if r["design"]==name and 2<=int(r["changed_bits"])<=9]
        line(b, field(subset,"changed_bits"), field(subset,"word_p50_ps")/1000, color, marker, 1)
    labels = [v[1] for v in LAYOUTS]
    for ax in (c,d):
        row_axis(ax, labels if ax==c else [""]*len(labels), (-.05,2.47), np.arange(0,2.41,.4))
        ax.set_ylim(-.55,9.6)
        for j in (2.5,4.5,6.5):
            ax.axhline(j,color=GRID,lw=.58)
    cases = {r["design"]:r for r in matched("cases")}
    for j,(name,_,color,_) in enumerate(reversed(LAYOUTS)):
        row = cases[name]
        lo,hi = [float(row[k])/1000 for k in ("max_pin_span_ps","span_ps")]
        c.hlines(j,lo,hi,color=GREY,lw=1.4)
        c.plot(hi,j,"s",ms=6.4,color=ORANGE)
        c.plot(lo,j,"D",ms=5.1,color=TEAL,mec="white",mew=.6)
        low,mid,high,worst = [float(row[k])/1000 for k in
                               ("word_p05_ps","word_p50_ps","word_p95_ps","worst_word_ps")]
        d.hlines(j,low,high,color=color,lw=2.3)
        d.plot(mid,j,"o",ms=6.6,color=color,mec="white",mew=.65)
        d.plot(worst,j,"|",ms=9,mew=1.2,color=color)
        d.text(2.87,j,f"{mid*1000:,.0f}",ha="right",va="center",color=SOFT,fontsize=10.6)
    for x,marker,color,s in ((.015,"D",TEAL,"Widest pin"),(1.163,"s",ORANGE,"All pins")):
        c.plot(x,9.06,marker,ms=5.4,color=color)
        tag(c,(x,9.06),s,color,(8,0))
    d.hlines(9.06,-.005,.205,color=SOFT,lw=1.9)
    d.plot(.1,9.06,"o",ms=5.3,color=SOFT)
    tag(d,(.214,9.06),"5th–95th percentile",SOFT,(5,0),size=10.5)
    d.plot(1.54,9.06,"|",ms=9,color=SOFT,mew=1.25)
    tag(d,(1.54,9.06),"Max.",SOFT,(6,0),size=10.5)
    d.text(2.87,9.06,"Median (ps)",ha="right",va="center",color=SOFT,fontsize=10.5)
    return caption(fig,[
        (a,"At 3.444 ns and the typical corner, each line spans the final transitions of one changed bit. Symbols mark medians. Falling flops put bits 4–9 about half a cycle behind bits 0–3. The latches can pass data as soon as they open."),
        (b,"Word spread measures the time between the first and last changing bits of one result. Only 24 launches change nine bits. None changes all ten."),
        (c,"Across 44,392 bit changes, the widest pin in the falling-flop layout spans just 59 ps. Pooling all ten pins gives 1,773 ps."),
        (d,"Dots mark medians over 9,719 launches with at least two changes. The 15-delay latch layout beats the compact wave on 8,783 of them. Its largest spread is 1,013 ps, compared with 1,469 ps for the compact wave."),
    ])


def activity_fig():
    fig = sheet("Changed bits, glitches and quiet time at capture", 7.98)
    a = panel(fig, [.081,.588,.385,.274], "Last transition at D (ns)", "Result bit")
    b = panel(fig, [.575,.588,.388,.274], "", "Time from launch (ns)")
    c = panel(fig, [.176,.098,.34,.318], "", "Median spread (ns)")
    d = panel(fig, [.579,.098,.375,.318], "", "Time from local capture (ns)")
    examples = {(r["design"],r["launch"]):r for r in rows("settling/examples.csv")}
    a.set_title("Launch 129, sum 232 to 279",fontsize=12.6)
    a.set(xlim=(-.46,8.46),xticks=range(9),ylim=(4.04,6.29),yticks=np.arange(4.2,6.2,.3))
    for i,(name,label,col,mark) in enumerate(SELECTED[1:]):
        row = examples[name,"129"]
        t = np.array([float(row[f"bit{j}_ps"]) for j in range(9)])/1000
        a.plot(np.arange(9)+(i-1)*.181, t, mark, color=col, ms=5.55, mew=.45, mec="white")
    a.text(1.34,5.894,"Falling flops",color=BLUE,fontsize=11,ha="center")
    a.text(5.53,5.498,"Compact wave",color=ORANGE,fontsize=11,ha="center")
    a.text(3.45,4.45,"15 delays and latches",color=TEAL,fontsize=11,ha="center")

    b.set_title("Launch 4,047, sum 265 to 266",fontsize=12.6)
    b.set(xlim=(4.046,5.34),xticks=np.arange(4.2,5.3,.2),ylim=(-.4,4.45),
          yticks=np.arange(4)+.3,yticklabels=["Bit 8","Bit 5","Bit 1","Bit 0"])
    b.grid(visible=False)
    b.spines.left.set_visible(False)
    b.tick_params(axis="y",length=0)
    row = examples["csax_latchpad","4047"]
    for i,bit in enumerate((8,5,1,0)):
        t = [float(x)/1000 for x in row[f"bit{bit}_ps"].split()]
        start = (int(row["previous_sum"])>>bit)&1
        ticks = [4.046,*t,5.34]
        levels = [(start+j)%2 for j in range(1+len(t))]
        y = np.array(levels+[levels[-1]])*.57+i
        b.step(ticks,y,where="post",color=PURPLE if len(t)>1 else SOFT,lw=1.6)
        if bit in (0,1):
            b.text(4.28,i+.31,f"{t[0]:.3f} ns",va="center",color=SOFT,fontsize=10.7)
    low, high = (float(row[k])/1000 for k in ("first_ps","last_ps"))
    b.hlines(4.04,low,high,color=SOFT,lw=1.1)
    b.plot([low,high],[4.04,4.04],"|",color=SOFT,ms=8)
    b.text((low+high)/2,4.04,"997 ps",ha="center",va="center",fontsize=10.8,
           bbox=dict(facecolor="white",pad=2,lw=0))

    stats = {r["design"]:r for r in rows("settling/summary.csv") if r["subset"]=="all"}
    quiet = {r["design"]:r for r in rows("settling/quiet.csv")}
    row_axis(c,[r[1] for r in LAYOUTS],(-.034,1.89),np.arange(0,1.81,.3))
    row_axis(d,[""]*len(LAYOUTS),(-2.5,.83),np.arange(-2.5,.8,.5))
    for ax in (c,d):
        ax.set_ylim(-.62,9.6)
        for j in (2.5,4.5,6.5):
            ax.axhline(j,color=GRID,lw=.58)
    for i,(name,_,color,_) in enumerate(reversed(LAYOUTS)):
        lo,hi = [float(stats[name][f"{k}_p50_ps"])/1000 for k in ("changed","activity")]
        c.hlines(i,lo,hi,color=GREY,lw=1.3)
        c.plot(hi,i,"s",ms=6.1,color=ORANGE)
        c.plot(lo,i,"D",ms=4.9,color=TEAL,mec="white",mew=.63)
        pre,post = [float(quiet[name][f"common_{k}_ps"])/1000 for k in ("pre","post")]
        d.hlines(i,-pre,post,color=color,lw=2)
        d.plot([-pre,post],[i,i],"|",color=color,ms=9,mew=1.1)
        tag(d,(-pre,i),f"{pre+post:.3f}",color,(-6,0),"right",10.3)
    d.axvline(0,ymax=.895,color=SOFT,lw=.8,ls=(0,(3,3)))
    d.text(-.835,9.064,"Shortest quiet interval (ns)",ha="center",va="center",fontsize=11)
    for x,m,col,t in ((.025,"D",TEAL,"Changed bits"),(.975,"s",ORANGE,"All transitions")):
        c.plot(x,9.06,m,ms=5.22,color=col)
        tag(c,(x,9.06),t,col,(8,0))
    return caption(fig,[
        (a,"At 3.444 ns, nine bits change together. Their last transitions span 392 ps with 15 delays and latches, 808 ps in the compact wave and 1,773 ps with falling flops."),
        (b,"With 97 delays and latches, bits 0 and 1 settle 11 ps apart. Two more bits pulse and return to their old values. The last pulse ends 997 ps after the first transition."),
        (c,"On the same 9,719 launches, counting from the first to the last transition on any bit raises the 15-delay median from 138 to 267 ps. With falling flops, no pin switches twice between captures."),
        (d,"Each line shows the shortest observed interval with all ten inputs quiet around their local clock edges. The two ends can come from different pins. These intervals exclude setup and hold allowances."),
    ])


def designs_fig():
    fig = sheet("Routed area and two-cycle clock limits", 5.78)
    a,b,c,d = [panel(fig,[x,.137,w,.68],"",label) for x,w,label in [
        (.179,.158,"Area (µm²)"), (.382,.178,"Period (ns)"),
        (.598,.154,"Period (ns)"), (.796,.174,"Period (ns)")]]
    order = [("cut","Registered cut",SOFT), ("compact_mix2","Compact wave",TEAL),
             ("csa5","Original wave",SOFT), ("csax_mux_tt","Mux",ORANGE),
             ("csax_group_sym_tt","Grouped symmetric",ORANGE),
             ("csax_group_mux_tt","Grouped mux",ORANGE),
             ("csax_group_mux_mix","Grouped mux, mixed",PURPLE),
             ("csax_low3","Flops on 0–2",SOFT), ("csax_low","Flops on 0–3",SOFT),
             ("csax_fallpad","Falling flops",BLUE), ("csax_latchpad","Latches, 97 delays",PURPLE),
             ("csax_latchleanfix","Latches, 15 delays",TEAL)]
    labels = [r[1] for r in order]
    for ax,title,limits,ticks in [
            (a,"Cell area",(3140,5620),[3500,4250,5000]),
            (b,"Typical",(2.604,4.274),[2.7,3.2,3.7,4.2]),
            (c,"Fast",(1.684,2.669),[1.75,2,2.25,2.5]),
            (d,"Slow",(10.69,16.68),[11,12.5,14,15.5])]:
        row_axis(ax,labels if ax==a else [""]*len(labels),limits,ticks)
        ax.set_title(title,fontsize=12.6)
        for j in (2.5,4.5,8.5):
            ax.axhline(j,color=GRID,lw=.67)
    a.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    bounds = {r["trial"]:r for r in rows("../csa_explore/routes.csv")}
    tests = {}
    for r in rows("tree_sta/gates.csv")+rows("matched/cases.csv"):
        if r["design"] in ("cut","compact_mix2","csa5") and r["passed"]=="True":
            tests.setdefault((r["design"],r["corner"]), []).append(int(r["period_ps"]))
    for i,(name,label,col) in enumerate(reversed(order)):
        r=bounds[name]
        area=int(r["area_um2"])
        a.plot(area,i,"o",ms=5.55,color=col)
        tag(a,(area,i),f"{area:,}",col,(6,0),size=10.4)
        for ax,tagname in zip((b,c,d),("tt","ff","ss")):
            lo=int(r[f"{tagname}_min_ps" if name=="cut" else f"{tagname}_digital_min_ps"])
            hi=None if name=="cut" else int(r[f"{tagname}_digital_max_ps"])
            points=tests.get((name,tagname),[])
            if r[f"{tagname}_gate_ps"]:
                points.append(int(r[f"{tagname}_gate_ps"]))
            if hi is None:
                ax.annotate("",(ax.get_xlim()[1],i),(lo/1000,i),
                            arrowprops=dict(arrowstyle="->",lw=1.5,color=col,shrinkA=0))
            elif hi>=lo:
                ax.hlines(i,lo/1000,hi/1000,color=col,lw=2)
                ax.plot([lo/1000,hi/1000],[i,i],"|",mew=1.1,ms=8,color=col)
            else:
                if points:
                    raise ValueError(f"{name} has a test in an empty interval")
                ax.text(.47,i,f"{lo-hi:,} ps gap",transform=ax.get_yaxis_transform(),
                        ha="center",va="center",fontsize=10.45,color="#AC3248")
            if points:
                choice=min(points)
                if choice<lo or (hi and choice>hi):
                    raise ValueError(f"{name} {choice} ps outside limits")
                ax.plot(choice/1000,i,"o",color=col,ms=5.7,mew=.7,mec="white")
    return caption(fig, [
        (a,"Area includes clock cells and excludes fillers. Replacing long delay chains with four rising flops and six latches reduces the carry-save layout from 5,087 to 3,578 µm². The compact wave uses a different adder."),
        (b,"At 50% duty, the bars use digital limits with negative checks set to zero. The arrows give the registered cut’s static lower bounds. Dots show passing tests. The compact wave passes at 3.10 ns and the mux at 2.90 ns."),
        (c,"Each layout also admits a fast-corner period. The grouped mux with 55 delays spans just 1.859–1.868 ns. Mixing two types of delay cell opens a wider interval."),
        (d,"Gaps give the amount by which the lower bound exceeds the upper bound. The 15-delay latch layout works at 14.70 ns here. Only the registered cut admits a common period across all three corners."),
    ])
