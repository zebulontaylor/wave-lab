"""Compare live connections and matched crossings on the dot product."""

from collections import defaultdict
import csv
import gzip

from matplotlib.lines import Line2D
import numpy as np

from style import (BLUE, GREY, HERE, ORANGE, PURPLE, RED, SOFT, TEAL, caption, field,
                   line, numeric, panel, rows, sheet, tag)
from trees import graph

DOT = HERE / "dot"
OUTPUTS = graph.build("dot4")["outputs"]
PLACEMENTS = [("full","Every gate",TEAL,"o"), ("logic","Arithmetic gates",ORANGE,"s"),
              ("fanout2","Gates driving two loads",BLUE,"^")]


def frontiers_fig():
    fig = sheet("Paths that bypass logic levels in the routed dot product",4.85)
    axes = []
    for i,(name, title) in enumerate((("original","Original wave"), ("csa5","Carry-save, 185 delay cells"),
                                     ("cut","22 midpoint registers"))):
        data = [r for r in rows("tree_sta/frontier.csv") if r["design"]==name and r["point"]=="frontier"]
        ax = panel(fig,[.077+.314*i, .16, .275, .592],
                   "Latest − earliest (ns)" if not i else "", "Logic level")
        axes.append(ax)
        ax.set_title(title,fontsize=12.5)
        ax.set(ylim=(-.08,5.45),yticks=range(6))
        for stage in ["0","1"]:
            table = [r for r in data if r["stage"]==stage]
            if not table:
                continue
            x = field(table,"depth") + (10 if stage=="1" else 0)
            for col, color, shape, pattern in (("span_ps", BLUE, "o","-"), ("level_span_ps", ORANGE, "s", "--")):
                line(ax,x,field(table,col)/1000,color,shape,1,pattern)
        if name == "cut":
            ax.set(xlim=(-.2,19.4), xticks=[0,3,6,9,10,13,16,19],
                   xticklabels=["Q","3","6","9","Q","3","6","9"])
            ax.axvline(9.5,c=GREY,lw=.7,ls=":")
            ax.annotate("",(10,.09),xytext=(9,2.788),arrowprops=dict(arrowstyle="-|>",color=PURPLE,lw=1.35))
            tag(ax,(9.5,3.2),"Register bank",PURPLE,(0,1),"center")
            tag(ax,(19,2.593),"2.59",BLUE,(-1,10),"right")
        elif name == "csa5":
            ax.set(xlim=(-.2,13.3),xticks=[0,3,6,9,13])
            tag(ax,(8.5,4.768),"4.77",BLUE,(0,10),"center")
            tag(ax,(13,2.385),"2.385",BLUE,(-5,-23),"right")
        else:
            ax.set(xlim=(-.2,14.3),xticks=[0,3,6,9,12,14])
            tag(ax,(14,4.079),"4.08",BLUE,(-1,10),"right")
            tag(ax,(14,3.542),"3.54",ORANGE,(-1,-18),"right")
    fig.legend(handles=[Line2D([],[],color=BLUE,lw=1.5,marker="o",ms=4,label="All drivers crossing the cut"),
                        Line2D([],[],color=ORANGE,lw=1.5,ls="--",marker="s",ms=4,label="Outputs at this level")],
               loc="center",bbox_to_anchor=(.52,.85),ncol=2,columnspacing=2.3)
    return caption(fig,[
        (axes[0],"Three gates reach level 14. Including earlier results such as bit 0 from level 5 widens the range from 3.54 to 4.08 ns."),
        (axes[1],"At level 8, 23 drivers feed later logic or result pins. Their 4.77 ns span combines unrelated endpoints, so it cannot set the minimum period."),
        (axes[2],"Four bits go straight from the midpoint registers to the result bank. The rest pass through up to nine more levels."),
    ])


def pulse_table(folder, names):
    records = defaultdict(dict)
    with gzip.open(folder / "pulses.csv.gz","rt") as stream:
        for row in csv.DictReader(stream):
            if row["case"] in names and row["status"]=="pass":
                records[row["case"]][row["kind"],int(row["gate"]),int(row["launch"])] = float(row["arrival_ps"])
    return records


def bitspread_fig(folder=DOT):
    fig = sheet("Dot-product arrivals for three FAST placements", 4.95)
    axes = []
    data = pulse_table(folder, [m[0] for m in PLACEMENTS])
    for i,(name,label,color,marker) in enumerate(PLACEMENTS):
        ax = panel(fig,[.086+.31*i,.147,.268,.608],
                   "Arrival from launch (ps)" if i==0 else "", "Result bit")
        axes.append(ax)
        samples = np.array([[data[name]["gate",g,j] for g in OUTPUTS] for j in range(8)])
        x = np.arange(10)
        ax.set_title(label,fontsize=12.5)
        ax.set(xticks=x,xlim=(-.6,9.6),ylim=(1299,1453),yticks=np.arange(1300,1450,25))
        numeric(ax)
        if i:
            ax.tick_params(axis="y",labelleft=False)
        ax.vlines(x,samples.min(0),samples.max(0),color=color,lw=1.2)
        for j in range(1,8):
            ax.scatter(x+(j-4)*.068,samples[j],color=color,s=15,edgecolors="white",
                       linewidth=.3,zorder=3)
        ax.scatter(x,samples[0],color=RED,s=29,marker="D",edgecolors="white",linewidth=.55,zorder=4)
        if i:
            tag(ax,(9,samples[0,-1]),f"{np.ptp(samples[:,9]):.1f} ps",color,(-4,10),"right")
    fig.legend(handles=[Line2D([],[],color=RED,marker="D",lw=0,ms=5,label="Launch 0"),
                        Line2D([],[],color=SOFT,marker="o",lw=0,ms=4,label="Launches 1–7")],
               loc="center",bbox_to_anchor=(.52,.854),ncol=2,columnspacing=2.3,handletextpad=.1)
    return caption(fig, [
        (axes[0],"Each bar spans one bit’s eight crossings. With all 452 gates assisted, differences between bit means account for 81% of the total variance."),
        (axes[1],"With 238 arithmetic gates assisted, bit 9 spans 68.8 ps across launches. No single word spans more than 47.3 ps across bits."),
        (axes[2],"Moving the 238 assists to gates with two loads increases the bit 9 range to 83.6 ps. All three circuits return eight correct words at 2 ns."),
    ])


def banks_fig():
    fig = sheet("Moving the register bank in the dot product", 5.15)
    ax = panel(fig,[.079,.148,.414,.598],"Latest − earliest (ps)","Logic level")
    bx = panel(fig,[.583,.148,.373,.598],"Output spread (ps)","Register location")
    ax.set(xlim=(-.18,15.27),xticks=[0,3,6,8,10,12,15],ylim=(-3,86),yticks=[0,20,40,60,80])
    bx.set(xlim=(-.51,2.51),xticks=[0,1,2],xticklabels=["None","Level 8","Level 10"],ylim=(0,78))
    ax.set_title("FAST at arithmetic gates",fontsize=12.5)
    bx.set_title("SPICE and fitted delays on the same words",fontsize=12.5)
    curves = rows("dot/levels.csv")
    for case, label, color, marker in (("logic","No bank",ORANGE,"s"), ("cut_logic","21 registers",PURPLE,"o"),
                                       ("cut10_logic","15 registers",BLUE,"^")):
        pts = [r for r in curves if r["case"]==case]
        end = next((i for i,r in enumerate(pts) if r["kind"]=="relaunch"),len(pts))
        pre, post = pts[:end], pts[end:]
        if post:
            x = int(post[0]["level"])
            ax.annotate("",(x,float(post[0]["span_ps"])),xytext=(x,float(pre[-1]["span_ps"])),
                        arrowprops=dict(arrowstyle="-|>",lw=1.3,color=color,shrinkA=4,shrinkB=5))
            tag(ax,(x,float(post[0]["span_ps"])),f'{float(post[0]["span_ps"]):.1f}',color,
                (-6,0) if x==8 else (6,0),"right" if x==8 else "left")
            line(ax,field(post,"level"),field(post,"span_ps"),color,marker,1)
            ax.plot(x,float(pre[-1]["span_ps"]),marker,c=color,ms=5)
            tag(ax,(x,float(pre[-1]["span_ps"])),label,color,(-5,19 if x==8 else 12),
                "right" if x==8 else "center")
        else:
            line(ax,field(pre,"level"),field(pre,"span_ps"),color,marker,1)
            tag(ax,(15,float(pre[-1]["span_ps"])),label,color,(-1,11),"right")
    saved = rows("tree_replay/cuts.csv")
    for offset, group, cls, color, marker in ((-.119,"full","full",TEAL,"o"),(.119,"logic","arithmetic",ORANGE,"s")):
        nominal = [r for r in rows("tree_replay/witness.csv") if r["design"]==cls and r["offset_ps"]=="0"]
        model = [np.ptp(field(nominal,"arrival_ps"))]
        model.extend(float(r["output_span_ps"]) for r in sorted(saved,key=lambda r:int(r["cut"]))
                     if r["split"]=="witness" and r["offset_ps"]=="0" and r["design"]==cls)
        measured = []
        for i,case in enumerate([group,*[c+("_logic" if group=="logic" else "") for c in ("cut","cut10")]]):
            r = next(r for r in curves if r["case"]==case and r["level"]=="15")
            measured.append(float(r["span_ps"]))
            x=i+offset
            bx.vlines(x,model[i],measured[i],color=color,lw=1.25)
            for y,fc in ((model[i],"white"),(measured[i],color)):
                bx.plot(x,y,marker,ms=6.4,mfc=fc,mec=color,mew=1.3)
        if group=="logic":
            tag(bx,(2+offset,model[-1]),f"{model[-1]:.1f}",color,(7,0))
            tag(bx,(2+offset,measured[-1]),f"{measured[-1]:.1f}",color,(7,0))
    bx.legend(handles=[
        Line2D([],[],marker="o",ms=6,lw=0,color=TEAL,label="All gates"),
        Line2D([],[],marker="s",ms=6,lw=0,color=ORANGE,label="Arithmetic only")],
        loc="upper right",borderaxespad=.45,handletextpad=.03)
    return caption(fig, [
        (ax,"A bank at level 10 needs six fewer registers. Its guarded setup margin falls from 230.5 to 80.5 ps. Both banks restart the pulse train for a 3 ns read, one cycle later than the unregistered circuit."),
        (bx,"Open symbols show the fit with simultaneous relaunch. Filled symbols show SPICE. At level 10 the two placements give nearly the same measured spread, about 43 ps."),
    ])
