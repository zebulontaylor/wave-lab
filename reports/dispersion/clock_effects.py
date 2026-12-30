"""Observed receiver spread and the timing of the intermediate latch opening."""

from matplotlib.lines import Line2D
import numpy as np

from style import (BLUE, GREY, ORANGE, PURPLE, SOFT, TEAL, caption, field, line,
                   numeric, panel, rows, sheet, tag)

LEAN, PAD, FALL = ("csax_"+s for s in ("latchleanfix","latchpad","fallpad"))


def observed(design, corner="tt"):
    data = [r for r in rows("clock_sweep/cases.csv") if r["design"]==design and r["corner"]==corner]
    if corner=="tt":
        data += [r for r in rows("matched/cases.csv") if r["design"]==design and
                 r["corner"]=="tt" and r["period_ps"]=="3444"]
    return sorted(data,key=lambda r:int(r["period_ps"]))


def clock_fig():
    fig = sheet("Clock period and the spread of one result",7.93)
    a,b,c,d = [panel(fig,[x,y,.377,.282],units,"Clock period (ns)") for x,y,units in (
        (.088,.566,"Median word spread (ns)"), (.578,.566,"Word spread (ps)"),
        (.088,.101,"High-bit changes at opening (%)"), (.578,.101,"Intervals with extra edges (%)"))]
    for ax,title in [(a,"Timing of bits 4–9"),(b,"Latches with 15 delays"),
                     (c,"Final transition triggered by the clock"),(d,"Multiple transitions at output D")]:
        ax.set(xlim=(3.20,4.112),xticks=[3.25,3.444,3.6,3.8,4.05],
               xticklabels=["3.25","3.444","3.60","3.80","4.05"])
        ax.axvline(3.444, color=GREY,lw=.75,ls=(0,(4,3)))
        ax.set_title(title,fontsize=12.4)
    a.set(ylim=(-.067,2.288),yticks=[0,.5,1,1.5,2])
    b.set(ylim=(-30,1340),yticks=range(0,1251,250))
    numeric(b)
    c.set(ylim=(37,103),yticks=[40,50,60,70,80,90,100])
    d.set(ylim=(-.22,7.02),yticks=[0,1,2,3,4,5,6])
    gate_rows = rows("latch_model/cases.csv")
    for design,col,m,name in ((FALL,BLUE,"s","Falling flops"),(LEAN,TEAL,"D","15 delays"),
                              (PAD,PURPLE,"v","97 delays")):
        data = observed(design)
        x = field(data,"period_ps")/1000
        if design != PAD:
            y = field(data,"word_p50_ps")/1000
            line(a,x,y,col,m,1)
            if design == LEAN:
                name = "Latches, 15 delays"
            tag(a,(4.05,y[-1]),f"{name}   {1000*y[-1]:,.0f} ps",col,
                (0,-19 if design==FALL else 16),"right",11.3)
        if design == FALL:
            continue
        trig = [r for r in gate_rows if r["design"]==design]
        g = field(trig,"gate_changes")
        share = 100*g/(g+field(trig,"data_changes"))
        line(c,x,share,col,m,1,"--" if design==PAD else "-")
        line(d,x,100*field(data,"multi_intervals")/field(data,"intervals"),col,m,1,
             "--" if design==PAD else "-")
    for key,label,color,marker,delta in (
            ("word_p50_ps","Median",TEAL,"D",13), ("word_p95_ps","95th percentile",ORANGE,"^",15),
            ("worst_word_ps","Largest",SOFT,"o",14)):
        data = observed(LEAN)
        x = field(data,"period_ps")/1000
        y = field(data,key)
        line(b,x,y,color,marker,1)
        j=2
        tag(b,(x[j],y[j]),label,color,(9,delta),size=11.15)
    for ax in (c,d):
        ax.legend(handles=[Line2D([],[],color=col,ls=ls,lw=1.6,marker=m,ms=4.1,label=label)
                       for col,ls,m,label in [(TEAL,"-","D","15 delays"),(PURPLE,"--","v","97 delays")]],
                  loc="lower right" if ax==c else "upper right",handlelength=2.6)
    return caption(fig,[
        (a,"With four rising and six falling flops, each 100 ps added to the period adds 50 ps to the median. With high-transparent latches on the upper six bits, the median falls from 324 to 37 ps at the typical corner."),
        (b,"The vertical line marks the 3.444 ns run used to predict the other four periods. All 120 predicted pin traces match the gate simulations. At 4.05 ns the 95th percentile is 48 ps and the largest spread is 458 ps."),
        (c,"More data is ready when the latch opens at longer periods. In the 15-delay layout, the opening edge triggers 11,375 of 24,482 high-bit changes at 3.25 ns and 23,786 at 4.05 ns."),
        (d,"The 15-delay layout goes from 4,963 to 8 intervals with extra D transitions out of 99,990. At 4.05 ns the clock is only 38 ps below its digital upper limit, and launches are 20% less frequent than at 3.25 ns."),
    ])


def glitch_fig():
    base = "clock_sweep/adjacent/"
    events = rows(base+"probes.csv")
    arrival = rows(base+"witness.csv")
    pairs = rows(base+"differences.csv")
    periods = (3664,3666)
    fig = sheet("Bit 8 on launch 1,731, from sum 98 to 269",7.92)
    a,b,c,d = [panel(fig,[x,y,.365,.29],label,axis) for x,y,label,axis in (
        (.110,.564,"","Time after launch (ps)"),
        (.596,.564,"","Time from the falling edge of D (ps)"),
        (.110,.101,"Result bit","Arrival at the receiver (ps)"),
        (.596,.101,"Spread at 3,666 ps (ps)","Spread at 3,664 ps (ps)"))]
    for ax,t in ((a,"Latch input and output"),(b,"Pending rise at latch Q"),
                 (c,"All transitions on the same word"), (d,"9,719 words at both periods")):
        ax.set_title(t,fontsize=12.4,pad=9)
    for ax in (a,b):
        ax.grid(False)
        ax.spines.left.set_visible(False)
        ax.tick_params(axis="y",length=0,pad=5)
    a.set(xlim=(3900,5080),xticks=np.arange(4000,5050,200),ylim=(-.3,3.9),
          yticks=[.37,1.75,3.13],yticklabels=["Q at 3,666","Q at 3,664","D"])
    b.set(xlim=(-1.75,1.75),xticks=[-1.5,-1,-.5,0,.5,1,1.5],ylim=(-.15,1.5),
          yticks=[.2,1.05],yticklabels=["3,666","3,664"])
    c.set(xlim=(4300,5070),xticks=np.arange(4400,5100,100),ylim=(-.54,9.88),
          yticks=range(10))
    d.set(xlim=(-22,930),ylim=(-22,930),xticks=range(0,901,200),yticks=range(0,901,200))
    d.plot([0,900],[0,900],ls=(0,(3,3)),lw=1,color=GREY)
    data = field([r for r in events if int(r["period_ps"])==3664 and r["pin"]=="store_8/D"],"time_fs")/1000
    fall,rise = data[1:]
    a.axvspan(fall,rise,color=GREY,alpha=.10,lw=0)
    a.step([3900,*data,5080],2.76+.73*np.array([0,1,0,1,1]),where="post",lw=1.6,color=SOFT)
    a.text(.995,.97,"211 ps pulse",transform=a.transAxes,ha="right",va="top",color=SOFT,fontsize=10.7)
    b.axvline(0,ls=(0,(4,3)),color=GREY,lw=1)
    b.text(.03,1.43,"D falls",va="top",fontsize=11)
    keys=[]
    arcs = {int(r["period_ps"]):r for r in rows("latch_period/witness.csv")}
    for j,(t,col,m) in enumerate(((3664,TEAL,"o"),(3666,ORANGE,"s"))):
        when, = [int(r["time_fs"])/1000 for r in events if int(r["period_ps"])==t and r["pin"]=="store_8/Q"]
        y = 1.38*(1-j)
        a.step([3900,when,5080],[y,y+.73,y+.73],where="post",lw=1.7,color=col)
        tag(a,(when,y+.3),f"{when:,.1f}",col,(-4,3),"right",10.8)
        delta = -float(arcs[t]["fall_minus_due_fs"])/1000
        v = 1.05-.85*j
        b.plot([delta,0],[v,v],lw=1.4,color=col,ls=(0,(3,2)) if j else "-")
        b.plot(delta,v,m,ms=6.3,mfc=("white" if j else col),mec=col,mew=1.3)
        if j:
            b.plot(delta,v,"x",ms=7,mew=1.2,color=col)
        tag(b,(delta,v),("Canceled" if j else "Delivered")+f"   {delta:+.3f}".replace("-","−"),
            col,(0,17),"center")
        for r in arrival:
            if int(r["period_ps"])!=t:
                continue
            times = [int(z)/1000 for z in r["gate_D_fs"].split()]
            y = int(r["bit"])+.13*(1-2*j)
            if not times:
                continue
            changed = r["old"]!=r["new"]
            if not changed:
                c.plot(times,[y]*len(times),color=col,ls=(0,(3,2)),lw=.9)
            c.plot(times,[y]*len(times),m,mec=col,mfc=col if changed else "white",ms=4.45,mew=1.1)
        keys.append(Line2D([],[],marker=m,color=col,ms=4.8,ls="none",label=f"{t:,} ps"))
    c.legend(handles=keys,loc="lower right",handlelength=1)
    c.text(4638,7.16,"Bit 7 pulse",ha="center",va="bottom",fontsize=10.7,color=SOFT)
    c.text(4993,8.4,"Bit 8",ha="center",fontsize=11,color=ORANGE)
    x,y=field(pairs,"before_ps"),field(pairs,"after_ps")
    neutral = abs(y-x) <= 2.0001
    d.scatter(x[neutral],y[neutral],s=6,color=BLUE,lw=0,alpha=.25,rasterized=True)
    d.scatter(x[~neutral],y[~neutral],s=17,color=ORANGE,ec="white",lw=.3)
    delta = y-x
    i = delta.argmax()
    tag(d,(x[i],y[i]),"Launch 1,731",ORANGE,(8,1))
    tag(d,(788,797),"Equal spread",SOFT,(-21,3),"right")
    return caption(fig,[
        (a,"On the 97-delay layout the input to the bit 8 latch falls briefly at 4,447.587 ps. Increasing the period by 2 ps shifts the latch opening by 2 ps. The output rise moves by 546.585 ps."),
        (b,"At 3,664 ps the opening edge drives Q high 1.155 ps before D falls. At 3,666 ps the fall cancels the pending rise. The next rise on D drives Q instead. This is the digital pulse rejection rule at TT."),
        (c,"The span of the changed bits grows from 82 to 629 ps. Hollow marks include both edges on bit 7, which ends unchanged. Counting that pulse raises the first span to 357 ps."),
        (d,"For 9,693 words the spread changes by at most 2 ps. Orange marks the 26 larger changes. The 95th percentile falls by 2 ps while the 99th rises by 1.4 ps."),
    ])
