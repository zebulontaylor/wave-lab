"""Routed arrival envelopes and active output pulses in four signed multipliers."""

from matplotlib.lines import Line2D
from style import (PURPLE, TEAL, SOFT, band, caption, field, line,
                   numeric, panel, rows, sheet, tag)


def multiplier_fig():
    fig = sheet("Signed 8 × 8 multiplication in four routed processing elements", 6.15)
    ax = panel(fig, [.085, .527, .867, .323], "Arrival from launch (ns)", "")
    bx = panel(fig, [.085, .135, .867, .337], "Latest − earliest (ps)", "Logic level and bank pins")
    ax.set(ylim=(1,9),yticks=[1,3,5,7,9])
    bx.set(ylim=(-90,2970),yticks=[0,500,1000,1500,2000,2500])
    numeric(bx)
    for a in (ax,bx):
        a.set_xlim(-.1,44.6)
        a.axvspan(18.6,21.4,color="#f3f3f3",zorder=-3,lw=0)
        a.set_xticks([0,4,8,12,16,19,21,25,29,33,36,38,40,42,44],
                     ["Q","4","8","12","16","D","Q / X","4","8","12","15","D","X","D","Q"])
    ax.tick_params(labelbottom=False)
    legends = []
    for design, color, name, marker in (
            ("pipe", PURPLE, "Midpoint registers", "s"),
            ("surf", TEAL, "Midpoint and output relays", "o")):
        group = [r for r in rows("int8/levels.csv") if r["pe"]=="all" and r["design"]==design]
        ends = {r["point"]:r for r in group if r["point"] not in ("logic", "delay")}
        legends.append(Line2D([],[],marker=marker,lw=1.5,ms=5,color=color,label=name))
        for stage, first, last, at in (
                ("0", "launch_Q", "cut_D" if design=="pipe" else "internal_D", 0),
                ("1", "cut_Q" if design=="pipe" else "internal_X",
                 "capture_D" if design=="pipe" else "output_D", 21)):
            gates = [r for r in group if r["stage"]==stage and r["point"]=="logic"]
            points = [ends[first], *gates, ends[last]]
            x = [at,*(at+int(r["depth"]) for r in gates),19 if not at else 42 if design=="pipe" else 38]
            ab = field(points,"early_ps")/1000, field(points,"late_ps")/1000
            w = field(points,"span_ps")
            band(ax,x[:-1],ab[0][:-1],ab[1][:-1],color,.16,1.2)
            line(bx,x[:-1],w[:-1],color,marker,1)
            for z in ab:
                ax.plot(x[-2:],z[-2:],c=color,ls=":",lw=1.25)
                ax.plot(x[:-1],z[:-1],marker,ms=2.7,c=color)
            bx.plot(x[-2:],w[-2:],c=color,ls=":",lw=1.25)
            for i in (0,-1):
                ax.vlines(x[i],ab[0][i],ab[1][i],color=color,lw=2.0)
                ax.plot([x[i]]*2,[ab[0][i],ab[1][i]],marker,ms=4,color=color)
                bx.plot(x[i],w[i],marker,ms=4,color=color)
        edges = [(19,"cut_D" if design=="pipe" else "internal_D",21,"cut_Q" if design=="pipe" else "internal_X")]
        if design == "surf":
            edges.extend([(38,"output_D",40,"output_X"), (40,"output_X",42,"capture_D")])
        edges.append((42,"capture_D",44,"capture_Q"))
        for x1, first, x2, last in edges:
            p = [ends[first],ends[last]]
            ax.vlines(x2,float(p[1]["early_ps"])/1000,float(p[1]["late_ps"])/1000,color=color,lw=2)
            for a, key, scale, begin in ((ax,"early_ps",1000,"late_ps"), (bx,"span_ps",1,"span_ps")):
                y1, y2 = float(p[0][begin])/scale,float(p[1][key])/scale
                a.plot([x1,x2],[y1,y2],ls="--",c=color,lw=1.15)
                a.plot(x2,y2,marker,c=color,ms=5,mec="white",mew=.5)
    fig.legend(handles=legends,loc="center",bbox_to_anchor=(.519,.887),ncol=2,columnspacing=2.5)
    tag(ax,(18,5.5),"Midpoint",SOFT,(-1,6),"right")
    tag(ax,(42,6.9),"Product register",SOFT,(-6,26),"right")
    tag(bx,(19,2675),"2,675",PURPLE,(2,10),"center")
    tag(bx,(19,2069),"2,069",TEAL,(-7,-23),"right")
    tag(bx,(21,196),"196",PURPLE,(6,16))
    tag(bx,(21,126),"126",TEAL,(-11,3),"right")
    tag(bx,(42,1613),"1,613",PURPLE,(-1,13),"right")
    tag(bx,(38,1451),"1,451",TEAL,(-4,-11),"right")
    tag(bx,(42,84),"84",TEAL,(-4,9),"right")
    return caption(fig, [
        (ax,"Bands span the routed timing bounds at each logic level. D marks a bank input, Q a flip-flop output and X a relay output. Both designs use two 3.4 ns cycles from operand launch to product capture."),
        (bx,"At the midpoint the spread falls from 2,675 to 196 ps through registers and from 2,069 to 126 ps through relays. The second relay bank narrows a 1,451 ps range to 84 ps at the product register input."),
    ])


def selected_fig():
    """Map each wire onto the earliest product bit to which it contributes."""
    from collections import defaultdict
    import numpy as np
    from matplotlib.collections import LineCollection
    from style import BLUE, ORANGE, GREY

    fig = sheet("The 23 signals stored inside the signed multiplier",7.72)
    a = panel(fig,[.08,.515,.864,.342],"Lowest product bit reached","Gate depth")
    b = panel(fig,[.08,.125,.864,.235],"Arrival at D (ns)","Stored signal, in order of gate depth")
    a.set(xlim=(-.55,28.8),ylim=(-1.02,16.41),xticks=[*range(0,28,2),28],
          xticklabels=["In",*map(str,range(2,28,2)),"Out"],yticks=np.arange(16))
    a.tick_params(axis="y",labelsize=9.8,pad=3)
    a.grid(visible=False)
    levels=defaultdict(list)
    net={r["net"]:r for r in rows("int8_cut/nodes.csv")}
    wires=rows("int8_cut/edges.csv")
    moves=next(r for r in rows("int8_cut/pairs.csv") if r["width"]=="23")
    other=moves["spread_only"].split()
    selected=[r["net"] for r in rows("int8_cut/selected.csv")]
    for k,v in net.items():
        depth=28 if v["kind"]=="output" else int(v["depth"])
        levels[depth,min(map(int,v["outputs"].split()))].append(k)
    coords={k:(x,y) for (x,y),nets in levels.items() for k in nets}
    adj=defaultdict(list)
    for e in wires:
        u,v=e["source"],e["target"]
        adj[u].append(v)
        adj[v].append(u)
    for _ in range(4):
        for (x,y),members in levels.items():
            members.sort(key=lambda k:np.mean([coords[n][1] for n in adj[k]]))
            gap=min(.36,.78/max(1,len(members)-1))
            for i,k in enumerate(members):
                coords[k]=x,y+(i-(len(members)-1)/2)*gap

    for start,point in [(False,False),(False,True),(True,False)]:
        segments=[]
        for e in wires:
            u,v=e["source"],e["target"]
            if (e["crossing"]=="1",net[u]["stage"]=="1")==(start,point):
                segments.append((coords[u],coords[v]))
        a.add_collection(LineCollection(segments,linewidths=.96 if start else .52,
                           colors=BLUE if start else "#848484" if point else "#AAAAAA",
                           alpha=.8 if start or point else .54,zorder=1))
    for kind,group,col,mark,ms in [
            ("other",[k for k in net if k not in selected+other],"#595959","o",2.6),
            ("selected",selected,BLUE,"D",5.7),("other",other,ORANGE,"s",5.6)]:
        a.plot(*zip(*(coords[k] for k in group)),ls="none",marker=mark,color=col,
               ms=ms,mew=.4,mec="white",zorder=2 if ms<4 else 4)
    a.axvline(14.5,lw=1,ls=(0,(3,3)),color=GREY,zorder=0)
    a.text(14.85,.61,"Straight cut",fontsize=11.1,color=GREY,va="center",
           bbox=dict(facecolor="white",edgecolor="none",pad=.5))
    fig.legend(handles=[
        Line2D([],[],marker="D",color=BLUE,label="Selected signal",lw=1.2,ms=5.3),
        Line2D([],[],marker="s",color=ORANGE,label="Alternative signal",ls="none",ms=5.1),
        Line2D([],[],marker="o",color="#676767",label="Other logic and ports",lw=.6,ms=3.5)],
        loc="center",bbox_to_anchor=(.52,.898),ncol=3,columnspacing=3.1)
    for name,off in [("n62",(15,-4)),("n492",(0,9))]:
        a.annotate(name,coords[name],xytext=off,textcoords="offset points",
                   ha="center",va="center",fontsize=10.5,color=BLUE,
                   bbox=dict(pad=.2,facecolor="white",edgecolor="none"))

    b.set(xticks=range(len(selected)),xticklabels=selected,ylim=(1.49,4.69),
          yticks=[1.5,2,2.5,3,3.5,4,4.5],xlim=(-.55,len(selected)-.45))
    b.tick_params(axis="x",labelsize=10.3)
    functions = [("pipe","cut_D","Flop",PURPLE,"o"),("surf","internal_D","Relay",TEAL,"s")]
    for i,(design,pin,label,col,mark) in enumerate(functions):
        taps={r["label"].replace("q0_","n"):r for r in rows("int8/pins.csv")
              if r["pe"]=="3" and r["design"]==design and r["point"]==pin}
        samples=[taps[k] for k in selected]
        x=np.arange(len(samples))+(i-.5)*.292
        lo,hi=[field(samples,key)/1000 for key in ("early_ps","late_ps")]
        b.vlines(x,lo,hi,lw=1.7,color=col)
        for y in lo,hi:
            b.plot(x,y,mark,color=col,ms=3.6,mew=0)
        b.plot([.21,1],[4.382-.489*i]*2,lw=1.7,color=col,marker=mark,ms=4.2)
        b.text(1.3,4.382-.489*i,label,ha="left",va="center",fontsize=11.4,color=col)
    return caption(fig,[
        (a,"Each point is a gate or port. Diamonds mark the 23 wires chosen for storage. They range from depth 1 to 17. A straight cut after depth 14 needs 30 wires. The spread objective replaces n428 and n452 with n453 and n454, shown as orange squares."),
        (b,"Both layouts store the same signals in processing element (1, 1). Each interval spans the early and late D arrivals at the typical corner. The relay layout adds delays on 16 bank inputs."),
    ])


def array_fig():
    from style import BLUE, GREY, ORANGE
    fig=sheet("One signed product in four routed multipliers",7.42)
    a,b,c,d=[panel(fig,[x,y,.37,.266],v,t) for x,y,v,t in [
        (.088,.554,"Load at X (fF)","Product bit"),
        (.571,.554,"Arrival at X (ns)","Product bit"),
        (.088,.101,"Arrival at X (ns)","Product bit"),
        (.571,.101,"Enable to X (ps)","Load at X (fF)")]]
    pe=[(BLUE,"o"),(ORANGE,"D"),(TEAL,"s"),(PURPLE,"^")]
    fig.legend(handles=[Line2D([],[],color=col,lw=1.45,ms=4.6,marker=m,label=f"PE {n}")
                       for n,(col,m) in enumerate(pe)],ncol=4,columnspacing=3.2,
               loc="center",bbox_to_anchor=(.51,.892))
    for ax,name in [(a,"Output relay capacitance"),(b,"Half-supply crossing"),(c,"90% crossing"),
                    (d,"Delay to half supply")]:
        ax.set_title(name,fontsize=12.5)
    for ax in (a,b,c):
        ax.set_xticks(range(16))
        ax.set_xlim(-.43,15.42)
    a.set(ylim=(0,20.3),yticks=range(0,21,5))
    for ax in b,c:
        ax.set(ylim=(7.11,7.4),yticks=[7.12,7.18,7.24,7.3,7.36])
    d.set(ylim=(49,156),xlim=(.35,19.35),xticks=range(2,19,2),yticks=range(60,151,20))
    data=[r for r in rows("int8/array_pulses.csv") if r["launch"]=="3" and r["stage"]=="1"]
    probes={r["relay"]:r for r in rows("int8/loads.csv")}
    for n,(col,m) in enumerate(pe):
        q=sorted((r for r in data if int(r["pe"])==n),key=lambda r:int(r["label"][1:]))
        x=[int(r["label"][1:]) for r in q]
        for ax,f,divisor in [(a,"load_ff",1),(b,"x50_ps",1000),(c,"x90_ps",1000)]:
            ax.plot(x,field(q,f)/divisor,marker=m,lw=1.3,ms=4.6,color=col,mew=.42,mec="white")
        d.plot(field(q,"load_ff"),field(q,"e_to_x50_ps"),m,ms=5.1,mew=.35,mec="white",color=col)
    ordered=sorted([probes[r["relay"]] for r in data],key=lambda r:float(r["load_ff"]))
    d.plot(field(ordered,"load_ff"),field(ordered,"rise_ps"),color=SOFT,lw=1.55)
    d.text(13.47,91,"Isolated relay",color=SOFT,ha="center",va="center",fontsize=11.3)
    d.annotate("",(12.43,106.4),xytext=(13.47,95),arrowprops=dict(arrowstyle="-",color=SOFT,lw=.8))
    a.annotate("18.01 fF",(1,18.014),xytext=(6.3,18.03),color=ORANGE,va="center",fontsize=11.2,
               arrowprops=dict(arrowstyle="-",color=ORANGE,shrinkB=4))
    for ax,f in [(b,"x50_ps"),(c,"x90_ps")]:
        value=field(data,f)/1000
        lo,hi=min(value),max(value)
        x=11.35 if ax is c else 11.07
        ax.vlines(x,lo,hi,lw=.91,color=GREY)
        ax.hlines([lo,hi],x-.25,x+.25,lw=.95,color=GREY)
        tag(ax,(x,lo*.38+hi*.62),f"{(hi-lo)*1000:.1f} ps",SOFT,(7,0))
    return caption(fig,[
        (a,"Launch 3 (−1 × 1) drives all 16 output relays high in each processing element. In PE 1, bits 0–5 see loads of 14.2 to 18.0 fF."),
        (b,"At half supply, 64 rising edges span 81.1 ps after alignment to each multiplier’s launch. The traces use routed wires and the same 3.4 ns period."),
        (c,"On the same voltage transitions, the last crossing at 90% is 193.3 ps behind the first. The heavily loaded outputs take longer to settle."),
        (d,"The black curve connects isolated relay measurements at the same loads. On PE 1 bit 1 the circuit takes 142.0 ps from enable to half supply. The isolated relay takes 130.4 ps."),
    ])


def wire_fig():
    import numpy as np
    from matplotlib.collections import LineCollection
    from int8_wires.geometry import segments
    from style import ORANGE, GREY

    fig = sheet("Wire loading at the multiplier outputs", 7.72)
    a = panel(fig,[.082,.57,.405,.291],"Vertical position (µm)","Horizontal position (µm)")
    b = panel(fig,[.581,.57,.377,.291],"Wire capacitance (fF)","Product bit")
    c = panel(fig,[.082,.105,.405,.288],"Time from enable (ps)","Product bit")
    d = panel(fig,[.613,.105,.345,.288],"","Time from launch (ns)")
    a.set_title("Six output routes per multiplier",fontsize=12.4)
    a.set(xlim=(96,209),ylim=(104,177),xticks=range(100,211,20),
          yticks=[110,120,130,146,156,166,176],yticklabels=[110,120,130,240,250,260,270])
    a.set_aspect("equal", adjustable="box")
    b.set(xlim=(-.44,5.44),ylim=(-.28,18.81),xticks=range(6),yticks=[0,4,8,12,16])
    b.set_title("Capacitance from the routed wires",fontsize=12.4)
    wires = rows("int8_wires/wires.csv")
    for pe,col,m in (("1",ORANGE,"s"),("3",TEAL,"D")):
        subset = [r for r in wires if r["pe"]==pe]
        for r in subset:
            metal = np.array(segments(r["net"],float(r["length_um"])))
            if pe=="3":
                metal[:,:,1] -= 94
            chosen = r["bit"]=="1"
            a.add_collection(LineCollection(metal,colors=col if chosen else GREY,
                                             lw=2.1 if chosen else 1.05,
                                             capstyle="round",zorder=4 if chosen else 2))
        x = field(subset,"bit")
        caps = field(subset,"wire_ff")
        b.plot(x,caps,m,color=col,ms=6.1)
        for bit,v in enumerate(caps):
            tag(b,(bit,v),f"{v:.2f}",col,(0,11),"center",10.1)
    b.text(2.5,17.37,"PE 1",color=ORANGE,ha="center",fontsize=11.4)
    b.text(2.5,4.17,"PE 3",color=TEAL,ha="center",fontsize=11.4)
    a.axhspan(136,141,facecolor="white",edgecolor="none",zorder=6)
    for y in (136,141):
        a.axhline(y,lw=.75,ls=(0,(3,3)),color=GREY,zorder=6)
    a.plot([96,96],[136.25,140.75],lw=2,color="white",zorder=7,clip_on=False)
    a.text(150.5,106.36,"PE 1, bit 1     93.745 µm",ha="center",fontsize=11.1,color=ORANGE)
    a.annotate("PE 3, bit 1     9.025 µm",(126,149.95),xytext=(149,159.5),fontsize=11.1,
               color=TEAL,arrowprops=dict(arrowstyle="-",color=TEAL,shrinkB=3,lw=.9))
    c.set_title("PE 1 on the product −1 × 1",fontsize=12.4)
    c.set(xlim=(-.48,15.48),ylim=(50,321),xticks=range(16),yticks=range(60,301,60))
    slots = [r for r in rows("int8_wires/slots.csv") if r["launch"]=="3" and r["stage"]=="1"]
    for j,(key,col,mark) in enumerate((("original",ORANGE,"s"),("c",TEAL,"D"))):
        part = [r for r in slots if r["variant"]==key]
        x = np.array([int(r["bit"][1:]) for r in part]) + (j-.5)*.314
        l,h = [field(part,f"e_to_x{k}_ps") for k in (50,90)]
        c.vlines(x,l,h,color=col,lw=1.4)
        c.plot(x,l,mark,color=col,ms=4.55,ls="none")
        c.plot(x,h,mark,color=col,mec=col,mfc="white",ms=4.4,ls="none")
    c.text(10.45,272,"Original load",ha="center",color=ORANGE,fontsize=11.1)
    c.text(10.45,237,"PE 3 wire capacitance",ha="center",color=TEAL,fontsize=11.1)
    for y,fc,s in ((195,"white","90% of supply"),(163,SOFT,"50% of supply")):
        c.plot(8.37,y,"o",ms=4.5,mfc=fc,mec=SOFT)
        tag(c,(8.37,y),s,SOFT,(7,0),size=10.8)
    d.set_title("All four multipliers",fontsize=12.4)
    d.set(yticks=range(4),yticklabels=["X at 90%","D at 50%","X at 50%","Enable"],
          xlim=(7.049,7.431),xticks=np.arange(7.1,7.41,.1),ylim=(-.47,3.47))
    d.spines.left.set_visible(False)
    d.tick_params(axis="y",length=0)
    d.grid(axis="x",color="#DDDDDD",lw=.55)
    d.grid(axis="y",visible=False)
    for i,variable in enumerate(("x90","receiver50","x50","e50")):
        for j,(key,col,mark) in enumerate((("original",ORANGE,"s"),("c",TEAL,"D"))):
            r = next(r for r in rows("int8_wires/summary.csv")
                     if r["group"]=="all" and r["variant"]==key)
            lo,hi,width = [float(r[f"{variable}_{x}_ps"]) for x in ("min","max","span")]
            y = i+(j-.5)*.352
            d.plot([lo/1000,hi/1000],[y,y],marker=mark,color=col,lw=1.9,ms=4.5)
            tag(d,(hi/1000,y),f"{width:.1f} ps",col,(6,0),size=10.5)
    return caption(fig, [
        (a,"The segments follow the extracted routes from the output relays to the product registers. Bit 1 is highlighted. The dashed break skips part of the die between processing elements."),
        (b,"For bits 0–5, each PE 1 wire contributes at least 12 fF. The corresponding wires in PE 3 contribute at most 1.1 fF."),
        (c,"Scaling only the PE 1 wire capacitances to their PE 3 values moves the bit 1 crossing at half supply from 142 to 82 ps after enable. Open markers show the 90% crossings."),
        (d,"Across 212 high pulses, the spread at relay output X shrinks from 83 to 28 ps at half supply. Matching resistance too moves those crossings by less than 0.08 ps. The simulations keep the same wiring topology, clock and receiver loads."),
    ])
