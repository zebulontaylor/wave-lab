"""Controlled changes to the launch phase and assist locations in the pulsed dot."""

from matplotlib.lines import Line2D
import numpy as np

from style import (BLUE, GREY, ORANGE, PURPLE, SOFT, TEAL, band, caption, field, line,
                   numeric, panel, rows, sheet, tag)

MASKS = (
    ("full","All gates",TEAL,"o"),
    ("logic","Arithmetic gates",ORANGE,"s"),
    ("fanout2","Two-load gates",BLUE,"^"),
    ("cut10_logic","Arithmetic gates and 15 flops",PURPLE,"D"),
)


def launch_fig():
    fig = sheet("A 70 ps change in launch time through a 452-gate dot product",7.89)
    a,b,c,d = [panel(fig,[x,y,.378,.265],unit,axis) for x,y,unit,axis in (
        (.093,.558,"Arrival from the main clock (ps)","Logic level"),
        (.582,.558,"Largest shift (ps)","Logic level"),
        (.093,.103,"Latest − earliest (ps)","Logic level"),
        (.582,.103,"Shift on each word (ps)","Result bit"))]
    fig.legend(handles=[Line2D([],[],color=col,marker=m,lw=1.5,ms=4.2,label=label,
                               ls="--" if key=="cut10_logic" else "-")
                        for key,label,col,m in MASKS],
               loc="center",bbox_to_anchor=(.52,.897),ncol=4,columnspacing=2.34)
    for ax,t in ((a,"Earliest and latest crossings"),(b,"Same gate and operand"),
                 (c,"All gates, operands and launch times"),(d,"Eight pairs per bit")):
        ax.set_title(t,fontsize=12.35)
        if ax!=d:
            ax.set(xlim=(-.16,15.34),xticks=[0,3,6,9,12,15])
    a.set(ylim=(100,2500),yticks=[250,750,1250,1750,2250])
    numeric(a)
    b.set(ylim=(-3,77),yticks=np.arange(0,76,15))
    c.set(ylim=(0,114),yticks=np.arange(0,111,20))
    d.set(ylim=(-1,42),yticks=np.arange(0,41,10),xlim=(-.58,9.58),xticks=range(10))

    offsets = rows("dot/shift/offsets.csv")
    levels = rows("dot/shift/levels.csv")
    pairs = rows("calibration/shift_events.csv")
    for j,(key,name,col,marker) in enumerate(MASKS):
        records = [r for r in offsets if r["case"]==key]
        x = field(records,"level")
        if key in ("full","cut10_logic"):
            low,high = [],[]
            for r in records:
                sub = [s for s in levels if s["case"].startswith(key+"_tx")
                       and s["kind"]==r["kind"] and s["level"]==r["level"]]
                low.append(min(field(sub,"early_ps")))
                high.append(max(field(sub,"late_ps")))
            for sl in ([slice(0,11),slice(11,None)] if j==3 else [slice(None)]):
                band(a,x[sl],np.array(low)[sl],np.array(high)[sl],col,.27,1.25)
            if j==3:
                a.annotate("",(10,low[11]),(10,high[10]),arrowprops=dict(arrowstyle="->",lw=1.25,color=col))
        for ax,f in [(b,"shift_ps"),(c,"pooled_ps")]:
            z=field(records,f)
            if j==3:
                ax.plot(x,z,color=col,ls=(0,(4,2)),lw=1.45)
                ax.plot(x[11:],z[11:],marker,ms=4.55,color=col,mec="white",mew=.55)
            else:
                line(ax,x,z,col,marker,2)
        if j==3:
            d.axhline(0,lw=1.35,ls=(0,(4,2)),color=col)
            continue
        for bit in range(10):
            diff = field([r for r in pairs if r["mask"]==key and int(r["bit"])==bit],
                         "measured_rise_ps")
            k=bit+(j-1)*.215
            d.vlines(k,min(diff),max(diff),color=col,lw=1.15)
            d.plot([k]*len(diff),diff,marker,ms=3.8,mec="white",mew=.25,color=col)
    a.text(9.45,1588,"Relaunch",color=PURPLE,fontsize=11,ha="right")
    a.text(14.9,1020,"All gates",color=TEAL,fontsize=11,ha="right")
    tag(b,(15,6.425),"6.4 ps",TEAL,(0,11),"right")
    tag(b,(15,38.505),"38.5 ps",BLUE,(0,12),"right")
    tag(b,(15,35.48),"35.5 ps",ORANGE,(0,-12),"right")
    tag(c,(15,43.501),"43.5 ps",PURPLE,(0,-14),"right")
    tag(c,(10,6.319),"6.3 ps at relaunch",PURPLE,(-9,4),"right")
    return caption(fig,[
        (a,"The input transmitter moves by −35, 0 or +35 ps while the timing chain stays on the main clock. The bands cover all three settings and eight words. The register bank after level 10 adds one cycle to the read time."),
        (b,"For each gate and word, subtract the early crossing from the late one. With assistance at every gate, the largest absolute shift falls to 6.4 ps. Relaunching from the bank leaves less than 0.1 ps of shift on every result bit."),
        (c,"Pooling different gates and operands gives a larger spread. The fully assisted outputs span 65.2 ps. After the bank the spread grows from 6.3 to 43.5 ps."),
        (d,"Bit 0 retains the largest shift in all three designs without storage. Arithmetic-only and two-load assistance each use 238 of 452 gates. Each mark compares the same bit and word in the early and late simulations."),
    ])
