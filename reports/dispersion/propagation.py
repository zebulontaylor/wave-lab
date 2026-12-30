"""Carry-tree sensitivity to ideal delay and to a rerouted bit 4 delay cell."""

from matplotlib.colors import LinearSegmentedColormap
import numpy as np

from style import (BLUE, GREY, ORANGE, PURPLE, RED, SOFT, TEAL, caption, field, line,
                   panel, rows, sheet, tag)


def saturation_fig():
    data=rows("saturation/sweep.csv")
    points={(r["mode"],int(r["d493_ps"]),int(r["d492_ps"])):r for r in data}
    fig=sheet("Where added delay stops narrowing the carry paths",7.88)
    a=panel(fig,[.092,.558,.37,.284],"Earliest arrival (ns)","Delay at gate 493 (ps)")
    b=panel(fig,[.576,.558,.37,.284],"Arrival span at D (ns)","Delay at gate 493 (ps)")
    c=panel(fig,[.092,.1,.37,.289],"Delay at gate 492 (ps)","Delay at gate 493 (ps)")
    d=panel(fig,[.576,.1,.37,.289],"Internal period bound (ns)","Delay at each gate (ps)")
    a.set_title("Two routes into bit 9",fontsize=12.5)
    b.set_title("Only gate 493 delayed",fontsize=12.5)
    c.set_title("Internal period bound (ns)",fontsize=12.5)
    d.set_title("Equal delays at gates 492 and 493",fontsize=12.5)
    for ax in a,b:
        ax.set(xlim=(0,500),xticks=range(0,501,100))
    x=np.arange(0,501,2)
    single=[points["fixed",k,0] for k in x]
    first=field(single,"b9_early_ps")
    through=first[0]+x
    bypass=first[-1]*np.ones_like(x)
    a.set(ylim=(1.27,1.92),yticks=np.arange(1.3,1.91,.1))
    for u,col,mark,key in ((through,TEAL,"D","493"),(bypass,ORANGE,"s","492")):
        a.plot(x,u/1000,color=col,lw=1.05,ls=(0,(3,3)))
        chosen=np.array([r["b9_early_via"]==key for r in single])
        line(a,x[chosen],first[chosen]/1000,col,mark,21)
    a.text(13,1.648,"Through 492",color=ORANGE,fontsize=11.4)
    a.text(357,1.826,"Through 493",color=TEAL,fontsize=11.4,ha="center")
    a.annotate("First switch at 246 ps",(246,1.605),xytext=(270,1.396),va="center",
               arrowprops=dict(arrowstyle="-",lw=.85,color=SOFT,shrinkB=4),fontsize=10.8)
    b.set(ylim=(2.727,3.194),yticks=np.arange(2.8,3.19,.1))
    for bit,col,m in ((8,PURPLE,"s"),(9,BLUE,"o")):
        y=field(single,f"b{bit}_span_ps")/1000
        line(b,x,y,col,m,22)
        j=next(k for k,r in enumerate(single) if r[f"b{bit}_early_via"]!="493")
        b.plot(x[j],y[j],m,mfc="white",mec=col,mew=1.6,ms=6.2)
        tag(b,(485,y[-1]),f"Bit {bit}    {y[-1]:.3f}",col,(0,11),"right",11.5)
        tag(b,(x[j],y[j]),f"{x[j]} ps",col,(7,-14) if bit==8 else (8,13))
    g=np.arange(0,501,10)
    z=np.array([[int(points["fixed",i,j]["internal_floor_ps"]) for i in g] for j in g])/1000
    cmap=LinearSegmentedColormap.from_list("delay",["#185e67","#519898","#bddad0","#f3f1e9"])
    c.imshow(z,extent=(-5,505,-5,505),origin="lower",interpolation="nearest",aspect="auto",cmap=cmap)
    c.set(xticks=g[::10],yticks=g[::10],xlim=(0,500),ylim=(0,500))
    c.grid(visible=False)
    for i in (0,10,20,30):
        fg="white" if i>=20 else SOFT
        c.text(15+i*10,408,f"{z[-1,i]:.3f}",rotation=90,ha="center",va="center",
               fontsize=10.8,color=fg)
    c.contour(g,g,z,levels=[2.88,2.96,3.04,3.12],colors="#686868",linewidths=.55)
    c.plot([330,330,500],[500,80,80],color="white",lw=1.15,ls=(0,(3,2)))
    c.text(416,312,"Minimum\n2.845 ns",color="white",fontsize=11.55,ha="center",va="center")
    c.plot(330,80,"o",color="white",ms=4.6)
    c.annotate("330, 80",(330,80),xytext=(245,131),fontsize=10.9,ha="center",color="white",
               arrowprops=dict(arrowstyle="-",color="white",lw=.9,shrinkB=3))
    d.set(xlim=(0,1000),xticks=range(0,1001,200),ylim=(2.73,3.26),yticks=[2.8,2.9,3,3.1,3.2])
    grid=np.arange(0,1001,10)
    both,early = [np.array([float(points[mode,i,i]["internal_floor_ps"])/1000 for i in grid])
                  for mode in ("fixed","early")]
    line(d,grid,both,SOFT,"o",12)
    d.plot(grid,early,color=TEAL,ls=(0,(4,2)),lw=1.65)
    d.plot(grid[::12],early[::12],"D",mfc="white",mec=TEAL,ms=4.1,mew=1.05)
    tag(d,(990,both[-1]),"Fixed   3.181",SOFT,(0,12),"right")
    tag(d,(990,early[-1]),"Early arrivals only   2.845",TEAL,(0,-13),"right")
    d.text(502,3.09,"Minimum from\n330 to 660 ps",ha="center",va="center",fontsize=11)
    d.annotate("",(495,2.86),xytext=(495,3.045),arrowprops=dict(arrowstyle="-",color=GREY,lw=.95))
    return caption(fig,[
        (a,"The earliest arrival follows the faster route. Adding 246 ps at gate 493 makes the path through gate 492 faster. Solid lines show which route wins at the sampled points."),
        (b,"The earliest path changes at 232 ps for bit 8 and 246 ps for bit 9. The latest paths stay fixed across this range."),
        (c,"Each square is a static timing calculation on the original wiring. A 330 ps delay at 493 and 80 ps at 492 reach the lowest internal period bound on this 10 ps grid. The output bank still needs alignment."),
        (d,"Extra delay eventually slows a latest path. Moving only the earliest arrivals would avoid this penalty. That curve assumes fixed slews and perfect control of the two arrival limits."),
    ])


def repair_fig():
    from carry import interval,row_axis
    fig=sheet("Changing one delay cell before the bit 4 latch",5.19)
    a=panel(fig,[.106,.154,.367,.624],"","Time relative to latch closure (ns)")
    b=panel(fig,[.609,.154,.351,.624],"","Clock period (ns)")
    a.set_title("Launch 1,115 at 14.7 ns",fontsize=12.5)
    b.set_title("Slow-corner period limits",fontsize=12.5)
    a.grid(visible=False)
    a.spines.left.set_visible(False)
    a.tick_params(axis="y",length=0)
    a.set(xlim=(-.56,2.06),ylim=(-.63,4.85),xticks=[-.5,0,.5,1,1.5,2],
          yticks=[4,3,1,0],yticklabels=["Latch D","Latch Q","Latch D","Latch Q"])
    a.axvspan(-.56,0,color="#F0F0F0",lw=0)
    a.axvline(0,color=GREY,ls=(0,(4,2)),lw=.9)
    a.text(-.29,4.54,"Open",fontsize=10.5,color=SOFT,ha="center")
    a.text(.09,4.54,"Closed",fontsize=10.5,color=SOFT,ha="left")
    setup = [("csax_latchleanpad","witness","Short cell",RED),
             ("csax_latchleanfix","fixed_witness","Long cell",TEAL)]
    for i,(key,file,label,col) in enumerate(setup):
        subset=[r for r in rows("low_bits/"+file+".csv") if r["period_ps"]=="14700"]
        edge={r["signal"]:float(r["from_close_ps"])/1000 for r in subset if r["value"]=="1"}
        start=4-3*i
        for signal,y in [("store_4/D",start),("store_4/Q",start-1)]:
            lo,hi=y-.245,y+.245
            if signal in edge:
                t=edge[signal]
                a.plot([-.56,t,t,2.06],[lo,lo,hi,hi],lw=1.8,color=col)
                tag(a,(t,hi),f"{1000*t:+,.1f} ps".replace("-","−"),col,(5,-11))
            else:
                a.hlines(lo,-.56,2.06,color=col,lw=1.8)
                tag(a,(1.96,lo),"Stays low",col,(-2,11),"right")
        a.text(2.015,start+.54,label,color=col,fontsize=12,ha="right")
    a.axhline(2.24,color="#DADADA",lw=.8)
    row_axis(b,["Short cell","Long cell","Short cell","Long cell","45% high","50% high","55% high"],
             (13.04,16.81),[13.5,14,14.5,15,15.5,16,16.5])
    b.set(ylim=(-.6,9.42),yticks=[8,7,4.95,3.95,2,.99,-.02],
          yticklabels=["Short cell","Long cell","Short cell","Long cell","45% high","50% high","55% high"])
    b.axvline(14.7,color=GREY,ls=(0,(4,2)),lw=.9,zorder=0)
    for section,y in (("Signed setup and hold, 50% high",9.03),
                      ("Negative checks set to zero, 50% high",5.98),
                      ("Long cell, negative checks set to zero",2.96)):
        b.text(13.09,y,section,fontsize=11.3,ha="left",va="center",
               bbox=dict(facecolor="white",edgecolor="none",pad=.5))
    for j,(file,y) in enumerate([("phase",8),("digital",4.95)]):
        data=rows(f"low_bits/{file}.csv")
        for i,(key,_,label,col) in enumerate(setup):
            rec,=[r for r in data if r["variant"]==key and r["corner"]=="ss" and r["duty_pct"]=="50"]
            interval(b,y-i,rec,TEAL if i else SOFT)
            if not j:
                b.plot(14.7,y-i,"o" if i else "x",mfc=col,mec=col,mew=1.8,ms=6.2)
    for j,k in enumerate(("45","50","55")):
        rec,=[r for r in data if r["variant"]==setup[-1][0] and r["corner"]=="ss" and r["duty_pct"]==k]
        interval(b,2-1.01*j,rec,TEAL)
    for time,y,label in [(14.26,4.95,"438 ps gap"),(13.88,-.02,"141 ps gap")]:
        b.text(time+.08,y,label,ha="left",va="center",color=RED,fontsize=11,
               bbox=dict(facecolor="white",edgecolor="none",pad=.1))
    return caption(fig,[
        (a,"Both routes have 15 delay cells and 3,578 µm² of cell area. Replacing the second delay on bit 4 and rerouting moves the next rise from 30 ps before closure to 953 ps after it. The digital latch now holds the required zero."),
        (b,"At 14.7 ns the short cell fails the timed simulation (×) and the longer one passes 10,000 launches (●). Setting negative timing checks to zero leaves 14.142–14.900 ns for the new layout at 50% duty. The interval closes at 55%."),
    ])


def transistor_fig():
    trials=rows("latch_race/results.csv")
    traces=rows("latch_race/waveforms.csv")
    fig=sheet("Transistor replay of bit 4 at the slow corner",7.29)
    a,b,c,d=[panel(fig,[x,y,.366,.275],v,t) for x,y,v,t in [
        (.089,.562,"Voltage (V)","Time from closure (ps)"),
        (.573,.562,"Voltage (V)","Time from closure (ns)"),
        (.089,.105,"Latch Q (V)","Time from closure (ns)"),
        (.573,.105,"Captured bit","D rise relative to closure (ps)")]]
    for ax,heading in [(a,"Data rise 30 ps before closure"),(b,"Receiver clock and stored values"),
                       (c,"Two rises 25 ps apart"),(d,"Incoming data timing and capture")]:
        ax.set_title(heading,fontsize=12.4)
    for ax in a,b,c:
        ax.set(ylim=(-.12,1.62),yticks=[0,.35,.7,1.05,1.4])
    base=[r for r in traces if float(r["d_minus_close_ps"])==-30.199]
    t=field(base,"time_ps")
    a.set(xlim=(-330,330),xticks=[-300,-150,0,150,300])
    a.axvline(0,color=GREY,lw=.9,ls=":")
    a.plot(t,field(base,"gate_v"),color=SOFT,lw=1.6)
    a.plot(t,field(base,"d_v"),color=BLUE,lw=1.65)
    a.plot(t,field(base,"latch_q_v"),color=TEAL,lw=1.5)
    a.plot([-30.199,0],[.7,.7],ls="none",marker="o",color=SOFT,ms=4.9)
    a.plot(-30.199,.7,"o",color=BLUE,ms=4.9)
    tag(a,(-245,1.39),"Gate",SOFT,(0,-13),"center")
    tag(a,(190,1.4),"Data",BLUE,(0,-13),"center")
    tag(a,(-248,0),"Latch Q",TEAL,(0,11),"center")
    b.set(ylim=(-.20,1.62),xlim=(6.25,10.3),xticks=[6.5,7,7.5,8,8.5,9,9.5,10])
    b.axvline(7.470754,color=GREY,lw=.9,ls=":")
    for name,col,style in [("clk_v",SOFT,"--"),("latch_q_v",TEAL,"-"),("receiver_q_v",PURPLE,"-")]:
        b.plot(t/1000,field(base,name),color=col,ls=style,lw=1.65)
    tag(b,(7.329,.78),"Clock",SOFT,(-1,0),"right")
    tag(b,(6.31,1.4),"Flop Q",PURPLE,(0,-13))
    tag(b,(7.881,0),"Latch Q",TEAL,(0,12),"center")
    b.plot(7.470754,.7,"o",ms=4,color=SOFT)
    c.set(xlim=(-.48,4.58),xticks=range(5))
    c.axvline(0,color=GREY,lw=.9,ls=":")
    for offset,col in ((-675,ORANGE),(-650,TEAL)):
        trace=[r for r in traces if float(r["d_minus_close_ps"])==offset]
        c.plot(field(trace,"time_ps")/1000,field(trace,"latch_q_v"),color=col,lw=1.65)
    tag(c,(3.62,1.39),"−675 ps",ORANGE,(0,-13),"center")
    tag(c,(3.62,0),"−650 ps",TEAL,(0,11),"center")
    c.plot(2.166239,.7,"o",color=ORANGE,ms=4.9)
    tag(c,(2.166,.7),"2.166 ns",ORANGE,(8,0))
    d.set(xlim=(-850,115),ylim=(-.24,1.25),xticks=range(-800,101,200),yticks=[0,1])
    d.spines.left.set_bounds(0,1)
    d.axvspan(-675,-650,lw=0,color="#EEEEEE")
    d.axvline(0,color=GREY,lw=.87,ls=":")
    group=sorted((r for r in trials if r["case"]=="nominal"),key=lambda r:float(r["d_minus_close_ps"]))
    x,y=field(group,"d_minus_close_ps"),field(group,"captured")
    d.plot(x,y,"o",color=BLUE,ms=4.7,ls="none")
    d.plot(-30.199,0,"o",ms=9,markeredgecolor=TEAL,mew=1.5,mfc="none")
    d.annotate("−675 to −650 ps",(-662,.63),xytext=(-582,.63),ha="left",va="center",
               color=SOFT,fontsize=11,arrowprops=dict(arrowstyle="-",color=SOFT,shrinkA=4,lw=.9))
    d.annotate("Saved rise",(-30.199,0),xytext=(-229,.357),ha="center",va="center",
               color=TEAL,fontsize=11,arrowprops=dict(arrowstyle="-",color=TEAL,shrinkB=6,lw=.9))
    return caption(fig,[
        (a,"The latch sees the edge times from the failing gate simulation. Estimated pin ramps drive a schematic latch, its extracted wire and the receiving flop at 1.4 V and −40 °C."),
        (b,"The receiver captures zero at 7.471 ns as the latch reopens. Flop Q falls at 8.378 ns and latch Q rises at 8.725 ns. The digital model captured one."),
        (c,"Moving D earlier changes the outcome. At −675 ps the latch output reaches half supply 2.166 ns after closure. At −650 ps it stays low through capture."),
        (d,"Both 4 ps and 1 ps timesteps put the change between these points. Reducing D rise time or increasing gate fall time by 25% flips the −650 ps case. The exact boundary depends on the ramps and device models."),
    ])
