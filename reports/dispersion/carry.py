"""Timing changes at the carry forks and the output pins they drive."""

import numpy as np
from matplotlib.lines import Line2D
from matplotlib.ticker import StrMethodFormatter

from style import (BLUE, GREY, INK, ORANGE, PURPLE, RED, SOFT, TEAL, caption, field, line,
                   numeric, panel, rows, sheet, tag)


CELLS = (("fixed","Fixed pair",SOFT,"o"), ("boost4c20","20 fF",BLUE,"s"),
         ("boost4c32","32 fF",TEAL,"D"), ("dlxtn_1","Latch",ORANGE,"^"))


def cell_fig():
    fig=sheet("Timed drive and a transparent latch at carry gate 493",7.45)
    a,b = [panel(fig,[.103+.465*i,.545,.386,.275],"Cell delay (ps)" if i==0 else "",
                 "Input crossing (ns)") for i in range(2)]
    c=panel(fig,[.125,.102,.365,.278],"","Output crossing (ns)")
    d=panel(fig,[.568,.102,.386,.278],"Voltage (V)","Time from launch (ns)")
    phase=rows("fork/phases.csv")
    stream=rows("fork/stream.csv")
    late=rows("fork/late.csv")
    for ax,edge,name in ((a,"rise","Rising input"),(b,"fall","Falling input")):
        ax.set_title(name,fontsize=12.5)
        ax.set(xlim=(1.19,2.83),xticks=[1.2,1.6,2,2.4,2.8],ylim=(45,810),yticks=[100,300,500,700])
        ax.axvline(1.6,color=GREY,ls="--",lw=1)
        tag(ax,(1.6,738),"Enable",GREY,(6,0))
        for cell,label,color,marker in CELLS:
            part = [r for r in phase if r["cell"]==cell and r["kind"]=="phase" and r["edge"]==edge]
            x,y = field(part,"input_ps"),field(part,"output_ps")
            line(ax,x/1000,y-x,color,marker,1)
            for r,xi,yi in zip(part,x,y-x):
                if float(r["settle_ps"])>3200:
                    ax.plot(xi/1000,yi,marker,ms=5.2,color=color,mfc="white",mew=1.05)
    fig.legend(handles=[Line2D([],[],color=col,lw=1.5,marker=mark,ms=4.6,label=label if k in ("fixed","dlxtn_1")
                                else "4 assist fingers, "+label) for k,label,col,mark in CELLS],
               loc="center",bbox_to_anchor=(.52,.89),ncol=4,columnspacing=2.1)
    c.set_title("Ten alternating edges",fontsize=12.5)
    c.set(xlim=(1.15,3.76),xticks=[1.2,1.6,2,2.4,2.8,3.2],ylim=(-.55,3.87),
          yticks=range(4),yticklabels=[r[1] for r in CELLS[::-1]])
    c.spines.bottom.set_bounds(1.15,3.2)
    c.spines.left.set_visible(False)
    c.tick_params(axis="y",length=0)
    c.grid(axis="y",visible=False)
    c.text(3.51,3.56,"Span (ps)",ha="center",fontsize=10.7)
    for n,(cell,label,color,marker) in enumerate(CELLS[::-1]):
        times=field([r for r in stream if r["cell"]==cell],"output_ps")/1000
        lo,hi=times.min(),times.max()
        c.hlines(n,lo,hi,color=color,lw=1.5)
        c.plot([lo,hi],[n,n],marker="|",lw=0,color=color,ms=11,mew=1.5)
        c.plot(times,[n]*len(times),marker,ms=4.4,mew=.4,mec="white",color=color)
        c.text(3.51,n,f"{(hi-lo)*1000:,.0f}",va="center",ha="center",color=color,fontsize=11.8)
    d.set_title("Late rise at 2.793 ns",fontsize=12.5)
    d.set(xlim=(2.635,3.36),xticks=[2.7,2.8,2.9,3,3.1,3.2,3.3],yticks=[0,.45,.9,1.35,1.8],
          ylim=(-.07,2.02))
    d.axvline(3.2,color=GREY,ls="--",lw=1)
    d.axhline(1.62,color=GREY,ls=":",lw=1)
    d.text(2.65,1.65,"90%",color=GREY,ha="left",va="bottom",fontsize=10.8)
    d.text(2.688,.29,"Input",color=GREY,ha="center",fontsize=10.9)
    t=field(late,"t_ps")/1000
    d.plot(t,field(late,"data"),color=GREY,lw=1.2,ls=(0,(3,2)))
    for k,label,col,m in CELLS:
        d.plot(t,field(late,k),color=col,lw=1.6)
    d.scatter(3.207128,1.62,color=ORANGE,s=32,zorder=5,linewidth=.6,edgecolors="white")
    tag(d,(3.2,.52),"Next\nclock",GREY,(6,0))
    return caption(fig,[
        (a,"The assist strengthens a weak inverter at 1.6 ns. Early rises wait longer than late rises. The fixed pair has nearly constant delay."),
        (b,"Fall delay also depends on arrival time. The 20 and 32 fF capacitors sit between the weak inverter and the output inverter."),
        (c,"The 32 fF circuit narrows the span of half-supply crossings by 336 ps versus the fixed pair. All cells drive the same 9.514 fF load."),
        (d,"The open triangle in a) marks the late rise. The latch reaches 90% at 3.207 ns, 7 ps after the next clock and before the next input."),
    ])


def pin_ranges(ax, data, variants, key, spacing=.22, prefix=""):
    for n,(name,label,color,marker) in enumerate(variants):
        part = [r for r in data if r[key] == name]
        x = field(part,"bit")+(n-(len(variants)-1)/2)*spacing
        l,h = (field(part,prefix+s)/1000 for s in ["early_ps","late_ps"])
        ax.vlines(x,l,h,color=color,lw=1.75)
        for y in (l,h):
            ax.plot(x,y,marker,ms=3.7,color=color,mew=0,ls="none")
    ax.set(xlim=(-.55,9.55),xticks=range(10))


def row_axis(ax, labels, limits, ticks):
    ax.set(ylim=(-.55,len(labels)-.45),yticks=range(len(labels)),yticklabels=labels[::-1],
           xlim=limits,xticks=ticks)
    ax.spines.left.set_visible(False)
    ax.tick_params(axis="y",length=0)
    ax.grid(axis="y",visible=False)
    ax.grid(axis="x",visible=True,color="#DEDEDE",lw=.55)


def interval(ax, y, row, color, shift=.0):
    lo,hi = [int(row[k])/1000 for k in ("min_period_ps","max_period_ps")]
    if lo>hi:
        ax.plot([hi,lo],[y,y],color=RED,lw=1.3,ls=(0,(2,2)))
        ax.plot(hi,y,"<",ms=6,color=RED)
        ax.plot(lo,y,">",ms=6,color=RED)
    else:
        ax.hlines(y,lo,hi,color=color,lw=2.25)
        ax.plot([lo,hi],[y,y],"|",ms=11,mew=1.5,color=color)
    if shift:
        ax.text((lo+hi)/2,y+shift,
                f"{lo:.3f}–{hi:.3f}" if lo<=hi else f"{(lo-hi)*1000:.0f} ps gap",
                ha="center",va="center",color=color if lo<=hi else RED,fontsize=10.7,
                bbox=dict(boxstyle="square,pad=.01",linewidth=0,facecolor="white"))


def legend(fig, variants, y, x=.515):
    fig.legend(handles=[Line2D([],[],color=color,marker=marker,lw=1.55,ms=4.3,label=label)
                        for name,label,color,marker in variants],
               loc="center",bbox_to_anchor=(x,y),ncol=len(variants),columnspacing=2.7)


def low_fig():
    variants = [("csa5","No intermediate registers",SOFT,"o"),
                ("csax_low3","Register bits 0–2",TEAL,"D"),
                ("csax_low","Register bits 0–3",ORANGE,"s")]
    fig = sheet("Registering the low bits of a carry-save dot product",5.28)
    a = panel(fig,[.074,.142,.433,.62],"Arrival at output D (ns)","Result bit")
    b,c = [panel(fig,[.625,y,.33,.212],"",t) for y,t in ((.55,""),(.142,"Clock period (ns)"))]
    legend(fig,variants,.859)
    a.set_title("Typical corner, 3.2 ns period",fontsize=12.5)
    a.set(ylim=(3.76,6.65),yticks=np.arange(4,6.51,.5))
    pin_ranges(a,[r for r in rows("low_bits/paths.csv") if r["stage"]=="output"],variants,"variant")
    windows=rows("low_bits/windows.csv")
    for ax,corner,name,limits,ticks,period in (
            (b,"tt","Typical corner",(2.94,3.72),[3,3.2,3.4,3.6],3.2),
            (c,"ss","Slow corner",(12,13.56),[12,12.4,12.8,13.2],12.8)):
        ax.set_title(name,fontsize=12.5)
        row_axis(ax,["None","Bits 0–2","Bits 0–3"],limits,ticks)
        ax.axvline(period,color=GREY,lw=1,ls=(0,(4,2)))
        for i,(key,label,color,m) in enumerate(variants[::-1]):
            data=next(r for r in windows if r["variant"]==key and r["corner"]==corner)
            interval(ax,i-.125,data,color,.325)
    return caption(fig,[
        (a,"Each bar spans the routed early and late arrivals at one pin, measured from the first launch. Registering bit 3 reduces its span from 1,821 to 11 ps. Bit 7 still spans 2,282 ps."),
        (b,"All three layouts admit 3.2 ns and passed 10,000 launches at that period. Three registers remove 37 of 185 delay cells. Four remove 49."),
        (c,"With four registers, bit 3 needs at least 13.338 ns for setup. Bit 7 allows at most 12.977 ns for hold. Three registers keep the 12.8 ns test period inside the window."),
    ])


def compressor_fig():
    fig = sheet("Partial-product grouping and compressor choice",5.9)
    a = panel(fig,[.091,.125,.389,.61],"D arrival from launch (ns)","Result bit")
    b = panel(fig,[.657,.575,.308,.255],"","Widest pin before padding (ns)")
    c = panel(fig,[.657,.125,.308,.272],"","Clock period after padding (ns)")
    windows = {r["design"]:r for r in rows("compressors/windows.csv") if r["corner"]=="tt"}
    variants = [("csa1","Original",SOFT,"o"), ("control","Serial control",ORANGE,"s"),
                ("group_mux","Grouped mux",TEAL,"D")]
    bits = [r for r in rows("compressors/bits.csv") if r["corner"]=="tt"]
    pin_ranges(a,bits,variants,"design",prefix="raw_")
    legend(fig,variants,.825,.274)
    a.set(ylim=(.84,5.63),yticks=np.arange(1,5.51,.5))
    row_axis(b,["Serial","Symmetric","Mux"],(2.81,4.02),[3,3.3,3.6,3.9])
    b.set_ylim(-.55,3.36)
    for i,base in enumerate(("mux","sym","control")):
        x,y = [int(windows[s]["raw_max_pin_span_ps"])/1000 for s in
               (base, "group" if base=="control" else "group_"+base)]
        b.plot([x,y],[i,i],lw=1.2,color=GREY)
        for pos,mark,col,offset,side in ((x,"s",ORANGE,6,"left"),(y,"D",TEAL,-6,"right")):
            b.plot(pos,i,mark,ms=5.7,color=col,mec="white",mew=.4)
            tag(b,(pos,i),f"{pos:.3f}",col,(offset,0),side,10.7)
    b.plot(2.849,2.949,"D",ms=4.7,color=TEAL)
    tag(b,(2.849,2.949),"By bit",TEAL,(7,0))
    b.plot(3.462,2.949,"s",ms=4.7,color=ORANGE)
    tag(b,(3.462,2.949),"By lane pair",ORANGE,(7,0))
    labels = ["Original","Grouped serial","Symmetric","Grouped symmetric","Mux","Grouped mux"]
    row_axis(c,labels,(2.823,3.177),[2.85,2.95,3.05,3.15])
    for i,k in enumerate(("group_mux_tt","mux_tt","group_sym_tt","sym_tt","group_tt","csa2")):
        col = TEAL if k.startswith("group") else SOFT if k=="csa2" else ORANGE
        interval(c,i,windows[k],col)
    return caption(fig,[
        (a,"Before padding, the grouped mux shortens the bit 9 span by 167 ps. Bit 0 starts 35 ps earlier and the last bit settles 147 ps later, so the ten-bit span grows from 3.299 to 3.481 ns. The serial control uses the new hierarchy."),
        (b,"Grouping all four lanes by multiplier bit saves 541 ps with the serial compressor, 1 ps with the symmetric compressor and 329 ps with the mux. Bit 9 has the widest range in all six layouts."),
        (c,"After padding, each bar gives the allowable launch periods for two-cycle capture at the typical corner. The mux by lane pair starts at 2.859 ns. The grouped mux leaves only 39 ps between its limits."),
    ])


def storage_fig():
    variants = [("csa5","Delay cells only",SOFT,"o"),("csax_fallpad","Falling-edge flops",BLUE,"s"),
                ("csax_latchpad","Transparent latches",TEAL,"D")]
    fig = sheet("Timing the high bits of the dot product",7.23)
    a = panel(fig,[.082,.552,.38,.268],"Last transition (ns)","Result bit")
    b = panel(fig,[.568,.552,.385,.268],"Changed words (%)","Time from launch (ns)")
    c = panel(fig,[.082,.104,.38,.274],"Intervals with extra edges (%)","Result bit")
    d = panel(fig,[.568,.104,.385,.274],"Clock period (ns)","Clock high time (% of period)")
    legend(fig,variants,.894)
    a.set_title("Output D at a 3.2 ns period",fontsize=12.4)
    b.set_title("Last transition on bit 7",fontsize=12.4)
    c.set_title("Multiple transitions at output D",fontsize=12.4)
    d.set_title("Static period limits at the typical corner",fontsize=12.4)
    data = rows("low_bits/events.csv")
    pin_ranges(a,data,variants,"variant")
    a.set(ylim=(3.66,6.63),yticks=np.arange(4,6.51,.5))
    b.set(xlim=(3.66,6.63),xticks=np.arange(4,6.51,.5),ylim=(-2.5,102.5),yticks=np.arange(0,101,20))
    c.set(xlim=(-.55,9.55),xticks=range(10),ylim=(0,50),yticks=range(0,41,10))
    d.set(xlim=(43,57),xticks=[45,50,55],ylim=(2.93,4.91),yticks=[3,3.2,3.6,4,4.4,4.8])
    d.axhline(3.2,color=GREY,ls=(0,(4,3)),lw=1.1)
    for k,(name,label,col,marker) in enumerate(variants):
        r=[v for v in rows("low_bits/quantiles.csv") if v["variant"]==name and v["bit"]=="7"]
        x = field(r,"arrival_ps")/1000
        y = field(r,"percentile")
        b.plot(x,y,color=col,lw=1.7)
        b.plot(x[50],50,marker,color=col,ms=6,mec="white",mew=.67)
        part = [v for v in data if v["variant"]==name]
        n = field(part,"multi_transition_words")
        c.bar(field(part,"bit")+(k-1)*.254,100*n/9999,width=.211,color=col)
        if k:
            phase=[s for s in rows("low_bits/phase.csv") if s["variant"]==name and s["corner"]=="tt"]
            p=field(phase,"duty_pct")+(2*k-3)*.31
            lo,hi = [field(phase,s)/1000 for s in ("min_period_ps","max_period_ps")]
            d.vlines(p,lo,hi,color=col,lw=1.8)
            for z in (lo,hi):
                d.plot(p,z,marker,color=col,ms=4.7,mew=.47,mec="white",ls="none")
    tag(d,(56.96,3.2),"3.2 ns",GREY,(-1,9),"right")
    tag(b,(4.286,50),"4.29",TEAL,(-5,13),"right")
    tag(b,(5.461,50),"5.46",SOFT,(-8,12),"right")
    tag(b,(5.6,50),"5.60",BLUE,(6,-11))
    c.text(6.9,46,"Falling-edge flops",fontsize=10.8,ha="center",va="center",color=BLUE)
    c.text(6.9,42.5,"0 on all ten bits",fontsize=10.8,ha="center",va="center",color=BLUE)
    return caption(fig,[
        (a,"Each range covers the final transition when the bit changes value. Both hybrids register bits 0–3 on the rising edge. Bits 4–9 pass through a latch or a falling-edge flop. Each hybrid uses 97 delay cells, down from 185."),
        (b,"The curves show percentiles for the same 4,931 changes on bit 7. The latch has the earliest median. Falling-edge flops give the smallest span, 58 ps. Symbols mark medians in ns."),
        (c,"Of 9,999 intervals between captures, 2,569 contain multiple bit 7 transitions with a latch. All three layouts deliver every expected word after two cycles in the timed gate simulation."),
        (d,"At 45% duty, neither hybrid admits the 3.2 ns test period. At 50% both do, with 45 ps of setup slack for the flops and 25 ps for the latches."),
    ])


def carry_cone(ax):
    """Draw the two result cones from the shared fork to the final NAND and XNOR."""
    nodes = {493:(.67,3.04),492:(.67,2.16),486:(.67,1.09),488:(.67,.27),
             494:(2.19,3.04),496:(2.19,2.16),491:(3.85,.27),
             495:(3.85,3.04),497:(3.85,1.44),498:(5.64,.59),501:(5.64,2.73)}
    arcs = {493:(494,496),492:(495,496),486:(491,497),488:(491,497),
            494:(495,),495:(501,),496:(497,498),497:(501,),491:(498,)}
    ax.set(xlim=(0,6.96),ylim=(-.1,3.53))
    ax.axis("off")
    for src,sinks in arcs.items():
        for dst in sinks:
            col={493:TEAL,492:ORANGE}.get(src,"#717171")
            curve={(492,495):0,(496,498):.21,(486,497):-.025,(488,497):-.04}.get((src,dst),0)
            ax.annotate("",xy=nodes[dst],xytext=nodes[src],
                        arrowprops=dict(arrowstyle="-|>",connectionstyle=f"arc3,rad={curve}",
                                        lw=1.4 if src in (492,493) else .95,shrinkA=13,
                                        shrinkB=13,color=col,mutation_scale=9))
    for gate,(x,y) in nodes.items():
        col={493:TEAL,492:ORANGE}.get(gate,SOFT)
        ax.text(x,y,str(gate),color=col,va="center",ha="center",fontsize=11.7,
                bbox=dict(boxstyle="circle,pad=.205",facecolor="white",edgecolor=col,
                          linewidth=1.4 if gate in (492,493) else .7))
    for gate,bit in ((498,8),(501,9)):
        x,y=nodes[gate]
        ax.text(x+.39,y,"Bit "+str(bit),color=INK,va="center",fontsize=11.6)


def fork_fig():
    fig=sheet("Alternate paths at the two carry forks",7.5)
    a=panel(fig,[.062,.567,.413,.285],"","")
    b=panel(fig,[.563,.567,.388,.285],"Span reduction (ps)","")
    c=panel(fig,[.087,.105,.384,.284],"Arrival span at D (ns)","")
    d=panel(fig,[.563,.105,.388,.284],"Internal period bound (ns)","")
    carry_cone(a)
    a.set_title("Inputs to the two highest bits",fontsize=12.5)
    b.set_title("Measured cell timing at gate 493",fontsize=12.5)
    c.set_title("Routed layouts with fixed delays",fontsize=12.5)
    d.set_title("Predictions and new routes",fontsize=12.5)
    proxy = {r["case"]:r for r in rows("fork/injected.csv")}
    order=("fixed","cap20","boost4c20","boost4c32","dlxtn_1")
    b.set(xticks=range(5),xticklabels=["Fixed\npair","Fixed\n20 fF","Assist\n20 fF","Assist\n32 fF","Latch"],
          xlim=(-.32,4.48),ylim=(-11,389),yticks=range(0,351,50))
    for i,(name,color,marker) in enumerate((("Fork",TEAL,"D"),("Bit 8",PURPLE,"s"),("Bit 9",BLUE,"o"))):
        u = np.array([float(proxy[k]["proxy_late_ps"])-float(proxy[k]["proxy_early_ps"]) if not i
                 else int(proxy[k][f"b{7+i}_span_ps"]) for k in order])
        x=np.arange(5)+(i-1)*.21
        v=u[0]-u
        b.vlines(x,0,v,lw=1.25,color=color)
        b.plot(x,v,marker,color=color,ms=5.2,ls="none")
        if i==0:
            for xi,yi in zip(x[1:],v[1:]):
                tag(b,(xi,yi),f"{yi:.0f}",color,(0,10),"center",10.6)
        else:
            tag(b,(x[-1],v[-1]),f"{v[-1]:.0f}",color,(5 if i==2 else -1,10),"center",10.3)
        b.plot(.045,.91-.105*i,marker,transform=b.transAxes,ms=5.5,color=color)
        b.text(.081,.91-.105*i,name,transform=b.transAxes,ha="left",va="center",fontsize=11.2,color=color)
    routed=["csa1","fork1","fork2"]
    sta={r["case"]:r for r in rows("fork/results.csv") if r["period_ps"] in ("","3444")}
    fab={r["design"]:r for r in rows("compressors/windows.csv") if r["corner"]=="tt"}
    bitdata={(r["design"],r["bit"]):r for r in rows("compressors/bits.csv") if r["corner"]=="tt"}
    for ax in c,d:
        ax.set(xlim=(-.63,2.6),xticks=[0,1,2],xticklabels=["No delay","493","493 and 492"],
               yticks=[2.8,2.9,3,3.1,3.2],ylim=(2.685,3.28))
        ax.set_xlabel("Delay cell locations")
    for bit,mark,col,side in (("8","s",PURPLE,-1),("9","o",BLUE,1)):
        y=np.array([float(bitdata[k,bit]["raw_span_ps"]) for k in routed])/1000
        line(c,range(3),y,col,mark,1)
        for j,v in enumerate(y):
            tag(c,(j,v),f"{v:.3f}",col,((3,7,0)[j]*(1 if side>0 else -1),(1 if j<2 else -1)*side*12),"center")
        tag(c,(0,y[0]),"Bit "+bit,col,(-9,0),"right",11.4)
    data = [[float(sta[k]["internal_floor_ps"])/1000 for k in ("raw","delay","delay_pair")],
            [float(fab[k]["internal_floor_ps"])/1000 for k in routed]]
    for i,(seq,col,mark,name) in enumerate(zip(data,(SOFT,TEAL),("o","D"),("Original wiring","Rerouted"))):
        line(d,range(3),seq,col,mark,1,"--" if not i else "-")
        for j,y in enumerate(seq):
            if i and not j:
                continue
            tag(d,(j,y),f"{y:.3f}",col,((6 if not i else -3) if j==1 else 0,13 if not i else -13),"center")
        d.plot([1.05,1.32],[3.19-i*.067]*2,lw=1.5,color=col,ls="--" if not i else "-")
        d.plot(1.19,3.19-i*.067,mark,color=col,ms=4.6)
        d.text(1.4,3.19-i*.067,name,va="center",color=col,fontsize=11.1)
    return caption(fig,[
        (a,"Gate numbers identify the routed cells. In the fixed-wiring model, delaying gate 493 shifts the earliest paths to 491 for bit 8 and 492 for bit 9."),
        (b,"Bars show improvement over the fixed pair. With input timing held fixed, all four alternatives save 117 ps at bit 8 and 131 ps at bit 9."),
        (c,"Adding a fixed delay at each fork lets bit 9 narrow by 360 ps. Bit 8 widens by 17 ps on the second edit and becomes the limiting pin."),
        (d,"The two-delay prediction is within 3 ps of the routed bound. Capturing all ten bits still requires delay on the low bits. All timings use the typical corner."),
    ])


def cell_pulse_fig():
    fig=sheet("Pulse survival at gate 493",6.76)
    src=rows("fork/pulse400.csv")
    cases=rows("fork/phases.csv")
    cells=[CELLS[0],("boost4c20","20 fF assist",BLUE,"s"),("boost4c32","32 fF assist",TEAL,"D"),CELLS[-1]]
    starts=sorted(set(field(src,"start_ps")))
    axs = []
    for i,s in enumerate(starts):
        a=panel(fig,[.074+.312*i,.537,.265,.27],"Voltage (V)" if not i else "","Time from input rise (ps)")
        a.set(xlim=(-133,999),ylim=(-.1,2.08),yticks=[0,.45,.9,1.35,1.8],xticks=[0,200,400,600,800])
        a.set_title([f"{1600-s:.0f} ps before enable","100 ps before enable","200 ps after enable"][i],
                    fontsize=12.5)
        axs.append(a)
        a.axhline(.9,ls=(0,(3,2)),color=GREY,lw=.85)
        part = [r for r in src if float(r["start_ps"])==s]
        time=field(part,"t_ps")
        a.plot(time,field(part,"data"),ls="--",lw=1.25,color=GREY)
        if i<2:
            a.axvline(1600-s,ls=":",color=GREY,lw=.96)
        for j,(k,n,col,m) in enumerate(cells):
            a.plot(time,field(part,k),color=col,lw=1.44)
        if not i:
            z=field(part,"boost4c32")
            k=int(z.argmax())
            a.plot(time[k],z[k],"D",color=TEAL,ms=4.5)
            a.annotate(f"{z[k]:.3f} V",(time[k],z[k]),xytext=(746,.57),color=TEAL,fontsize=11,
                       ha="center",arrowprops=dict(arrowstyle="-",color=TEAL,shrinkB=4,lw=.8))
    fig.legend(handles=[Line2D([],[],ls="--",lw=1.4,color=GREY,label="Input")]+[
                Line2D([],[],color=col,lw=1.65,label=name) for k,name,col,m in cells],
               loc="center",bbox_to_anchor=(.514,.888),ncol=5,columnspacing=2.7)
    d = panel(fig,[.158,.108,.807,.228],"","Pulse width (ps)")
    d.grid(visible=False)
    d.spines.left.set_visible(False)
    d.tick_params(axis="y",length=0)
    ticks=[j*4.8+k for j in range(6) for k in range(4)]
    d.set(xlim=(-.65,ticks[-1]+.65),ylim=(-.6,4.45),yticks=range(4),
          yticklabels=[s[1] for s in cells[::-1]],xticks=ticks,xticklabels=["100","200","400","800"]*6)
    d.tick_params(axis="x",labelsize=10)
    for j,edge in enumerate(("rise","fall")):
        for k,start in enumerate(starts):
            pos=(j*3+k)*4.8
            if pos:
                d.axvline(pos-.9,lw=.62,color=GREY,ymax=.93)
            kind = "High" if edge=="rise" else "Low"
            txt = "−"+str(round(1600-start)) if k<2 else "+200"
            d.text(pos+1.5,4,kind+", "+txt+" ps",ha="center",va="center",fontsize=10.8)
            for n,(key,name,col,m) in enumerate(cells[::-1]):
                for idx,width in enumerate((100,200,400,800)):
                    r=next(v for v in cases if v["kind"]=="pulse" and v["cell"]==key and
                           v["edge"]==edge and float(v["input_ps"])==start and int(v["width_ps"])==width)
                    mark,col,fill={"ok":("o",TEAL,TEAL),"runt":("o",ORANGE,"white"),
                                   "lost":("x",RED,RED)}[r["status"]]
                    d.plot(pos+idx,n,mark,ms=5.4,color=col,mfc=fill,mew=1.15)
    return caption(fig,[
        (axs[0],"A 400 ps high pulse starts 375 ps before enable. The 32 fF circuit peaks below half supply. The latch remains low."),
        (axs[1],"Moving the same pulse 275 ps later lets both circuits pass it. The dotted line marks the start of assistance and latch transparency."),
        (axs[2],"With assistance already on, the 32 fF circuit and latch both produce full pulses. The latch adds the most delay."),
        (d,"Columns group inputs by polarity and start time relative to enable. Filled circles reach 90% of the swing and return. Open circles cross halfway twice but fall short of 90%. Crosses mark lost pulses. These tests use isolated inputs at the typical corner."),
    ])


def race_fig():
    fig=sheet("Bit 4 at the closing edge of a transparent latch",6.85)
    a,b = [panel(fig,[.103+.466*i,.592,.374,.239],"","Time from launch 1,116 (ns)") for i in range(2)]
    c = panel(fig,[.117,.111,.36,.292],"","Time from launch 1,116 (ns)")
    d = panel(fig,[.579,.111,.371,.292],"","Clock period (ns)")
    events = rows("low_bits/witness.csv")
    checks = rows("low_bits/slack.csv")
    samples = [("14300",TEAL),("14700",RED)]
    def when(period,signal,value):
        row, = [e for e in events if (e["period_ps"],e["launch"],e["signal"],e["value"])
                ==(period,"1115",signal,value)]
        return float(row["from_next_launch_ps"])/1000

    def wave(ax,t,y,rise,col):
        x0,x1=ax.get_xlim()
        low,high=y-.26,y+.26
        one,two=(low,high) if rise else (high,low)
        ax.plot([x0,t,t,x1],[one,one,two,two],lw=1.8,color=col,clip_on=True)

    for ax,(p,col) in zip([a,b],samples):
        ax.set_title(f"Clock period of {int(p)/1000:.1f} ns",fontsize=12.5)
        ax.grid(visible=False)
        ax.set(xlim=(8.29,8.69),xticks=[8.3,8.4,8.5,8.6],ylim=(-.51,2.02),
               yticks=[0,1],yticklabels=["Data","Gate"])
        ax.spines.left.set_visible(False)
        ax.tick_params(axis="y",length=0)
        close=when(p,"store_4/GATE","0")
        rise=when(p,"store_4/D","1")
        ax.axvspan(8.29,close,ymin=.025,ymax=.775,facecolor="#F0F0F0",lw=0)
        ax.text(8.302,1.626,"Open",fontsize=10.8,ha="left",va="center",color=SOFT)
        wave(ax,close,1,False,SOFT)
        wave(ax,rise,0,True,col)
        for t in (rise,close):
            ax.axvline(t,ymax=.765,ls=":",color=GREY,lw=.85)
        label=f"{abs(rise-close)*1000:.1f} ps "+("after" if rise>close else "before")
        ax.annotate("",(rise,.5),xytext=(close,.5),arrowprops=dict(arrowstyle="<->",color=col,
                    shrinkA=.35,shrinkB=.35,lw=.9,mutation_scale=8))
        ax.text(rise+.01 if rise>close else rise-.01,.5,label,color=col,
                ha="left" if rise>close else "right",va="center",fontsize=11,
                bbox=dict(boxstyle="square,pad=.05",linewidth=0,facecolor="white" if rise>close else "#F0F0F0"))
    c.set(xlim=(8,17.1),xticks=[8,10,12,14,16],ylim=(-.55,1.74),
          yticks=[1,0],yticklabels=["14.3 ns","14.7 ns"])
    c.set_title("D at the output register",fontsize=12.5)
    c.grid(visible=False)
    c.spines.left.set_visible(False)
    c.tick_params(axis="y",length=0)
    for y,(p,col) in zip((1,0),samples):
        capture = when(p,"_506_/CLK","1")
        if y:
            c.plot([8,capture],[.74,.74],color=col,lw=1.7)
        else:
            t=when(p,"_506_/D","1")
            c.plot([8,t,t,capture],[-.26,-.26,.26,.26],lw=1.7,color=col)
        val=.74 if y else .26
        c.plot(capture,val,"o",color=col,ms=5.5)
        tag(c,(capture,val),"0" if y else "1",col,(7,0))
        c.vlines(capture,y-.41,y+.39,color=GREY,lw=.87,ls="--",zorder=0)
    c.text(15.75,1.518,"Capture",fontsize=10.9,color=SOFT,ha="center",va="center")
    c.text(10.05,-.39,"9.918 ns",fontsize=10.5,color=RED,ha="left",va="center")
    c.text(9,1.18,"Expected bit 4 = 0",fontsize=11,color=SOFT,ha="left",va="center")
    d.set_title("Slow corner, 15 delay cells",fontsize=12.5)
    d.set(xlim=(14.071,15.398),xticks=[14.2,14.4,14.6,14.8,15,15.2],
          ylim=(-.23,1.9),yticks=[.315,1.306],yticklabels=["Gate test","Static"])
    d.grid(visible=False)
    d.spines.left.set_visible(False)
    d.tick_params(axis="y",length=0)
    rule,=[v for v in rows("low_bits/phase.csv") if v["variant"]=="csax_latchleanpad" and
           v["corner"]=="ss" and v["duty_pct"]=="50"]
    interval(d,1.306,rule,SOFT,.265)
    for r in checks:
        p = int(r["period_ps"])/1000
        ok = r["passed"]=="True"
        color=TEAL if ok else RED
        d.plot(p,.315,"o" if ok else "x",ms=6.7,color=color,mew=1.4)
        lab="10,000 correct" if ok else "Error at "+f"{int(r['launch']):,}"
        tag(d,(p,.315),lab,color,(0,15),"center",10.7)
        tag(d,(p,.315),f"{p:.1f}",color,(0,-14),"center",10.8)
    return caption(fig,[
        (a,"The sum launched on edge 1,115 needs bit 4 low at edge 1,117. At a 14.3 ns period the latch closes before the next rise at its D input."),
        (b,"At 14.7 ns the same rise arrives 8.550 ns after the next launch. Closing moves 200 ps later and the gate model passes the rise."),
        (c,"The output register sees a one at capture. These are timed digital events in the layout with four low-bit flops and six latches."),
        (d,"The signed Liberty hold time is −801 ps for this transition. Static timing allows both failing periods. The digital latch accepts data until closing, so a rise before closing can overwrite the current word."),
    ])
