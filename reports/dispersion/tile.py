"""The direct, midpoint and registered four-cycle compact tiles."""

from functools import lru_cache
import json
from matplotlib.lines import Line2D
import numpy as np

from style import (BLUE, GREY, HERE, INK, ORANGE, PURPLE, RED, SOFT, TEAL,
                   band, caption, field, line, numeric, panel, rows, sheet, tag)
from four_pairs import analyze

STYLES = (("direct","Direct",BLUE,"o"), ("mid21","21 midpoint flops per dot",TEAL,"D"))


def legend(fig, entries=STYLES, height=.91):
    fig.legend(handles=[Line2D([],[],color=col,marker=m,ms=4.6,lw=1.4,label=label)
                       for _,label,col,m in entries],ncol=len(entries),
               loc="upper center",bbox_to_anchor=(.50,height),columnspacing=2.8)


@lru_cache(None)
def data():
    return analyze.load()


def pairs_fig():
    raw = data()["standard"]
    spans = analyze.spreads(raw)
    changes = analyze.changed(raw)
    fig = sheet("Output timing on the same four-wave tile inputs",8.16)
    legend(fig)
    a,b,c,d = [panel(fig,[x,y,.376,.274],label,axis) for x,y,label,axis in (
        (.092,.54,"Word spread (ps)","Percentile"),
        (.575,.54,"Dot position","99th percentile of word spread (ps)"),
        (.092,.099,"Changed bit","Final D transition after launch (ns)"),
        (.575,.099,"Changed bit","Final D transition after launch (ns)"))]
    a.set(xlim=(0,100),xticks=[0,25,50,75,99],ylim=(-10,1000),yticks=range(0,1001,200))
    b.set(xlim=(689,1065),xticks=range(700,1061,100),ylim=(-.55,3.55),
          yticks=range(4),yticklabels=["11","10","01","00"])
    a.set_title("38,622 dot results",fontsize=12.45,pad=9)
    b.set_title("Four dots with shared operands",fontsize=12.45,pad=9)
    b.grid(False)
    b.grid(axis="x",lw=.5,color="#dddddd")
    for axis in (c,d):
        axis.set(xlim=(5.18,6.66),xticks=[5.2,5.4,5.6,5.8,6,6.2,6.4,6.6],
                 ylim=(.46,10.45),yticks=range(1,9))
        axis.spines.left.set_bounds(.5,8.35)
    q99 = []
    for j,(name,_,col,m) in enumerate(STYLES):
        quants = analyze.quantiles(spans[name]["final_fs"])
        x = np.arange(1,100)
        y = np.array([quants[v]/1000 for v in x])
        a.plot(x,y,color=col,lw=1.7)
        for i in (50,99):
            a.plot(i,y[i-1],m,ms=5.3,color=col,clip_on=False)
        tag(a,(50,y[49]),f"{y[49]:.0f}",col,((6,-14) if j else (-6,14)),"left" if j else "right")
        tag(a,(99,y[98]),f"{y[98]:.0f}",col,(-8,10 if j else -1),"right")
        trace = raw[name]["last_fs"]
        touched = changes.sum(axis=2)>=2
        diffs = np.max(np.where(changes,trace,0),axis=2)-np.min(np.where(changes,trace,2**29),axis=2)
        q99.append([analyze.quantiles(diffs[:,i][touched[:,i]])[99]/1000 for i in range(4)])
    for i,(x,y) in enumerate(zip(*q99)):
        bit=3-i
        b.plot([x,y],[bit,bit],color=GREY,lw=1.25)
        for val,(_,_,col,m) in zip([x,y],STYLES):
            b.plot(val,bit,m,ms=5.25,color=col)
            left=val==min(x,y)
            tag(b,(val,bit),f"{val:.0f}",col,(-8 if left else 8,0),"right" if left else "left")
    for axis,n,k in ((c,8744,1),(d,4607,2)):
        totals = raw["sums"][n-1:n+1,k]
        axis.set_title(f"Launch {n:,}    ·    dot {k:02b}    ·    {totals[0]} → {totals[1]}",fontsize=12.45,pad=9)
        bits = np.flatnonzero(changes[n-1,k])
        times = []
        for j,(name,label,col,m) in enumerate(STYLES):
            times.append(raw[name]["last_fs"][n-1,k,bits]/1e6)
        for bit,x,y in zip(bits,*times):
            axis.plot([x,y],[bit,bit],lw=.9,color=GREY)
        for j,((_,_,col,m),t) in enumerate(zip(STYLES,times)):
            axis.plot(t,bits,m,ms=5.5,mew=.55,mec="white",color=col)
            v = 10.02-j*.85
            axis.plot([t.min(),t.max()],[v,v],color=col,lw=1.55,marker="|",ms=5)
            tag(axis,(t.max(),v),f"{np.ptp(t)*1000:.0f} ps",col,(7,0),size=10.5)
    return caption(fig,[
        (a,"Both layouts capture at cycle four with a 1,500 ps period. Word spread runs from the first changed bit to settle to the last. The midpoint reduces the median by 56 ps. Its spread is larger at each integer percentile from 83 through 99."),
        (b,"The standard stream changes at least two bits on 38,622 dot results. The 99th percentile rises most on dot 10. Bits 0–2 settle within 31 ps of each other on this dot, while bits 7 and 8 can arrive a nanosecond later."),
        (c,"The midpoint brings bit 4 closer to the three other changes. The bars show the first and last arrivals in each layout. This word narrows from 988 to 76 ps."),
        (d,"On dot 10 the same change in layout moves bit 7 much later than bit 2. The word widens from 17 to 982 ps. Across the full stream 21,655 results narrow and 16,967 widen."),
    ])


def point(row):
    role = row["role"]
    if role == "logic":
        return int(row["depth"])+(4 if int(row["stage"])==2 else 0)
    return {"launch_Q":0,"cut_D":9,"cut_Q":10,"output_D":20,"output_Q":21}[role]


def flight_fig():
    from collections import defaultdict

    want = lambda r: r["layout"]=="fw4_mid21" and r["stream"]=="standard" and not r.get("role","").startswith("delay_")
    levels = sorted(filter(want,rows("four_probe/levels.csv")),key=point)
    keys = {r["pin"]:point(r) for r in rows("four_probe/pins.csv") if want(r)}
    waves = defaultdict(list)
    for r in rows("four_probe/examples.csv"):
        if want(r) and r["pin"] in keys and int(r["launch"])<4:
            waves[int(r["launch"]),keys[r["pin"]]].append(int(r["offset_fs"])/1e6)
    fig = sheet("Four launches through a 2 × 2 dot-product tile",8.34)
    a=panel(fig,[.087,.516,.865,.37],"Time from first launch (ns)","")
    b=panel(fig,[.087,.084,.865,.305],"Latest − earliest (ps)","Logic level or register pin")
    ticks=["Q",*map(str,range(1,9)),"D","Q",*map(str,range(7,16)),"D","Q"]
    x=np.arange(len(ticks))
    parts=(slice(0,10),slice(10,21))
    for ax in (a,b):
        ax.set(xticks=x,xticklabels=ticks,xlim=(-.64,21.55))
        for loc in [9.5,20.5]:
            ax.axvspan(loc-.5,loc+.5,color=SOFT,alpha=.055,lw=0)
        for i in (0,9,10,20,21):
            ax.get_xticklabels()[i].set_fontstyle("italic")
    a.set(ylim=(0,12.45),yticks=np.arange(0,13,2))
    b.set(ylim=(-50,1550),yticks=[0,300,600,900,1200,1500])
    numeric(b)
    for xmid,text in [(4.2,"First section"),(9.5,"Midpoint"),(15.1,"Second section"),(20.5,"Output")]:
        a.text(xmid,1.047,text,fontsize=12.3,ha="center",va="bottom",transform=a.get_xaxis_transform())
    for word,color in enumerate((BLUE,TEAL,ORANGE,PURPLE)):
        lo = np.array([min(waves[word,i]) for i in x])+1.5*word
        hi = np.array([max(waves[word,i]) for i in x])+1.5*word
        for sl in parts:
            band(a,x[sl],lo[sl],hi[sl],color,.23,1.12)
        for cut in (9,20):
            a.plot([cut,cut+1],[hi[cut],lo[cut+1]],lw=1.05,ls=(0,(2,2)),color=color)
        a.vlines([0,9,10,20,21],lo[[0,9,10,20,21]],hi[[0,9,10,20,21]],lw=2.15,color=color)
        a.plot([0,9,10,20,21],(.5*(lo+hi))[[0,9,10,20,21]],"o",ms=2.9,color=color)
        tag(a,(0,hi[0]),f"Word {word}",color,(-1,7.5),"left",10.4)
    sample = next(r for r in rows("four_flight/witness.csv") if r["layout"]=="fw4_mid21"
                  and r["stream"]=="standard" and r["word"]=="0")
    capture=(int(sample["out_clock_first_fs"])-int(sample["source_fs"]))/1e6
    a.hlines(capture,-.25,21.2,lw=.98,ls=(0,(3,3)),color=SOFT)
    a.text(.14,capture+.29,f"First capture   {capture:.3f} ns",fontsize=10.7,color=SOFT)
    a.text(4,10.64,"Launches 1.5 ns apart",fontsize=11.7,ha="center",color=SOFT)
    for key,color,marker in (("span_fs",TEAL,"o"),("max_pin_fs",BLUE,"s")):
        y=field(levels,key)/1000
        for sl in parts:
            line(b,x[sl],y[sl],color,marker,1)
        b.plot(21,y[21],marker,ms=4.3,color=color)
        for j in (9,20):
            b.plot([j,j+1],y[j:j+2],lw=1.2,dashes=(3,2),color=color)
        if key=="span_fs":
            for j,offset in ((9,14),(10,15),(20,14)):
                tag(b,(j,y[j]),f"{y[j]:,.0f}",color,(12 if j==10 else 0,offset),"center")
            tag(b,(6,y[6]),"All pins at level",color,(5,13),"center",11.5)
        else:
            tag(b,(6,y[6]),"Widest single pin",color,(17,-29),"center",11.5)
    return caption(fig,[
        (a,"Each band spans the first and last transitions at each level on one of the first four launches. The last input flop for word 3 switches 877 ps before the first capture of word 0. Two words share each section. The 84 midpoint flops divide levels 7 and 8 across the two sections."),
        (b,"Over 10,000 standard launches the midpoint compresses the span from 1,177 ps at D to 134 ps at Q. It grows to 1,187 ps at the output D pins. Blue shows the widest individual pin at each level. Both curves include pulses and the delays on the way to each bank."),
    ])


CIRCUITS = (("fw4_direct","Direct",BLUE,"s"),("fw4_mid21","One bank",TEAL,"o"),("pipe4","Three banks",PURPLE,"D"))


def section_groups(layout):
    data = [r for r in rows("four_probe/levels.csv") if r["stream"]=="standard" and r["layout"]==layout]
    section = 1
    while True:
        def exactly(role,index):
            row, = (r for r in data if int(r["stage"])==index and r["role"]==role)
            return row
        group = [r for r in data if int(r["stage"])==section]
        start = exactly("launch_Q",1) if section==1 else exactly("cut_Q",section-1)
        end = next(r for r in group if r["role"].endswith("_D"))
        yield [start]+[r for r in group if r["role"]=="logic"]+[end]
        if end["role"]=="output_D":
            return
        section+=1


def layout_fig():
    fig = sheet("Arrival envelopes through 952 logic gates",8.02)
    axes=[]
    for j,(layout,title,col,m) in enumerate(CIRCUITS):
        ax=panel(fig,[.077+j*.316,.522,.257,.357],"Arrival from launch (ns)" if not j else "","Logic level")
        axes.append(ax)
        ax.set(xlim=(-.7,17.5),ylim=(.55,8.52),xticks=[0,3,6,9,12,15,17],
               xticklabels=["Q","3","6","9","12","15","D"],yticks=range(1,9))
        sections=list(section_groups(layout))
        ps=int(sections[0][0]["period_ps"])
        ax.set_title(f"{title}, {ps/1000:.2f} ns period",pad=9,fontsize=12.4)
        for i,r in enumerate(sections):
            x=[float(p["depth"]) for p in r[1:-1]]
            x=np.array([x[0]-.72 if i else 0,*x,x[-1]+.72 if i<len(sections)-1 else 17])
            low,high=field(r,"early_fs")/1e6,field(r,"late_fs")/1e6
            band(ax,x,low,high,col,.24,1.22)
            ax.vlines(x[1:-1],low[1:-1],high[1:-1],color=col,lw=.6,alpha=.59)
            ax.vlines(x[[0,-1]],low[[0,-1]],high[[0,-1]],color=INK,lw=1.65)
            if i:
                ax.plot([old_x,x[0]],[old_hi,low[0]],color=SOFT,ls=(0,(2,2)),lw=1)
                tag(ax,(old_x,old_hi),r[0]["pins"]+" flops",SOFT,(7,0),"left",10.45)
            old_hi,old_x=high[-1],x[-1]
        tag(ax,(17,high[-1]),f'{int(r[-1]["span_fs"])/1000:,.0f} ps',col,
            (-7,12),"right")
    b=panel(fig,[.085,.095,.858,.268],"Widest pin (ps)","Logic level")
    b.set(xlim=(-.3,16.35),ylim=(0,1400),xticks=range(17),
          xticklabels=["Q"]+list(map(str,range(1,16)))+["D"],yticks=[0,300,600,900,1200])
    numeric(b)
    for layout,label,col,m in CIRCUITS:
        groups=list(section_groups(layout))
        logic=[p for g in groups for p in g[1:-1]]
        worst=[max([int(p["max_pin_fs"]) for p in logic if int(p["depth"])==i]) for i in range(1,16)]
        s=[int(groups[0][0]["max_pin_fs"]),*worst,int(groups[-1][-1]["max_pin_fs"])]
        line(b,np.arange(17),np.array(s)/1000,col,m,1)
    b.legend(handles=[Line2D([],[],color=col,marker=m,lw=1.45,ms=4.6,label=name)
                      for _,name,col,m in CIRCUITS],loc="upper left",ncol=3,handlelength=1.9,
             columnspacing=1.4,fontsize=10.6)
    return caption(fig,[
        (axes[0],"Bands span all recorded changes on the standard stream at TT. Black bars mark launch Q and receiving D. The direct tile passes these 10,000 launches at 1.50 ns even though its static timing limits do not overlap."),
        (axes[1],"One bank holds two waves on each side. Levels 7 and 8 each contain gates on both sides of the bank. The output D pins span 1,187 ps, down from 1,365 ps on the direct route."),
        (axes[2],"The three banks store 188, 88 and 60 bits. This tile ran at its TT timing limit of 1.78 ns per launch. All three designs capture each result four cycles after launch."),
        (b,"At each depth take the widest span on any individual gate, including both sections when a depth straddles a bank. The drops after levels 3, 7 and 11 reflect the three cuts. Delay cells affect arrival times and add no logic levels."),
    ])


def overlap_fig():
    records = [r for r in rows("four_probe/overlap.csv") if r["layout"]=="fw4_direct"
               and r["stream"]=="standard" and r["role"]=="logic"]
    fig=sheet("Adjacent words on two branches of dot 01",8.04)
    a=panel(fig,[.092,.574,.374,.279],"Smallest gap (ps)","Logic level")
    b=panel(fig,[.580,.574,.372,.279],"Time after launch 5,662 (ns)","Delay cells after gate 214")
    c=panel(fig,[.139,.089,.817,.322],"","Time after launch 5,662 (ns)")
    a.set_title("Consecutive launches at a 1.5 ns period",pad=7,fontsize=12.5)
    b.set_title("Gate 214 to input A of XOR 211",pad=7,fontsize=12.5)
    a.set(xlim=(.64,15.4),xticks=range(1,16,2),ylim=(-222,1340),yticks=[0,300,600,900,1200])
    numeric(a)
    a.axhline(0,color=GREY,lw=.9)
    line(a,field(records,"depth"),field(records,"same_pin_fs")/1000,BLUE,"s",1)
    line(a,field(records,"depth"),field(records,"gap_fs")/1000,TEAL,"o",1)
    tag(a,(5,827),"Same pin",BLUE,(3,16))
    tag(a,(4,677),"Across all pins",TEAL,(7,-22),"right")
    a.plot(10,-79.355,"o",color=RED,ms=5.6)
    tag(a,(10,-79.355),"−79",RED,(9,-1))
    ev = [r for r in rows("four_probe/branches.csv") if int(r["pair"])==5662]
    meta=json.loads((HERE/"four_probe/branches.json").read_text())
    def trace(key):
        return [(int(r["offset_fs"])/1e6+1.5*(int(r["launch"])-5662),int(r["value"]),int(r["launch"])-5662)
                for r in ev if r["pin"]==key]
    b.set(xlim=(-.2,7.32),xticks=range(8),ylim=(2.38,5.43),yticks=[2.5,3,3.5,4,4.5,5])
    branch, = [p for p in meta["paths"] if p[0]=="d01_214_" and p[-1]=="d01_211_"]
    wires=[branch[0]+"/Y"]+[inst+"/X" for inst in branch[1:-1]]
    for j,(col,m,label) in enumerate([(BLUE,"o","Word 5,662"),(ORANGE,"s","Word 5,663")]):
        y=[trace(n)[j][0] for n in wires]
        line(b,range(8),y,col,m,1)
        tag(b,(3,y[3]),label,col,(-4,16),"center")
    late=trace("d01_171_/X")[1][0]
    early=trace("d01_214_/Y")[1][0]
    old = trace("d01_211_/B")[0][0]
    new = trace("d01_211_/A")[1][0]
    c.spines.left.set_visible(False)
    c.grid(False)
    keys=["d01_214_/Y","d01_171_/X","d01_170_/B1","d01_170_/B2","d01_170_/Y","d01_211_/A","d01_211_/B","d01_211_/X"]
    c.set(xlim=(2.51,5.85),xticks=np.arange(2.6,5.9,.4),ylim=(-.39,8.77),yticks=np.arange(7,-1,-1)+.265,
          yticklabels=["214 out","171 out","170 input B1","170 input B2","170 out","XOR 211 A","XOR 211 B","XOR 211 out"])
    c.tick_params(axis="y",length=0)
    c.fill_between([early,late],5.88,7.61,color=RED,alpha=.14,lw=0)
    c.fill_between([old,new],.93,2.64,color=TEAL,alpha=.12,lw=0)
    for j,key in enumerate(keys):
        y=7-j
        values=trace(key)
        x=[2.51]+[t for t,v,w in values]+[5.85]
        z=[meta["initial"]["5662"][key]]+[v for t,v,w in values]
        c.step(x,y+.53*np.array(z+[z[-1]]),where="post",lw=1.07,color=SOFT)
        for t,v,w in values:
            color,m=(ORANGE,"s") if w else (BLUE,"o")
            c.plot([t,t],[y,y+.53],color=color,lw=1.95)
            c.plot(t,y+.53*v,m,color=color,ms=3.8)
    c.text(.5*(early+late),8.05,"79 ps overlap",ha="center",color=RED,fontsize=11.1)
    c.text(.5*(old+new),1.50,"825 ps gap",ha="center",va="center",color=TEAL,fontsize=11.1)
    c.legend(handles=[Line2D([],[],color=col,marker=m,lw=0,ms=5,label=label) for col,m,label in
                 [(BLUE,"o","5,662"),(ORANGE,"s","5,663")]],loc="upper right",ncol=2,columnspacing=.9,handlelength=.8)
    return caption(fig,[
        (a,"In the direct tile, four of 9,926 active pairs at level 10 overlap across different pins. On each individual pin the words stay at least 387 ps apart at this level. These are measured gaps between transitions."),
        (b,"The largest overlap occurs on launches 5,662 and 5,663. The rising edge of the second word leaves gate 214 at 3.944 ns. Seven delay cells and their wires move that edge to 5.026 ns at the XOR input."),
        (c,"Word 5,663 reaches gate 214 before word 5,662 finishes at gate 171. The last change from 171 reaches gate 170 while its B2 input is low, so 170 stays high. The XOR inputs see an 825 ps gap between words. Both words pass the four-cycle capture checks."),
    ])
