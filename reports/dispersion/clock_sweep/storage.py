"""Check intermediate data, clock and propagation times while recording path coverage."""

from bisect import bisect_right
from collections import Counter, defaultdict
import re


def propagation(section, inst, probes, clock):
    """A long period can hide every D change while the latch is opaque."""
    from prepare import check, launch

    ctrl = probes[inst+"/"+clock]
    active = "0" if clock == "CLK_N" else "1"
    data = probes[inst+"/D"]
    times = [t for t,_ in data]
    sources = {clock:{}}
    for t,value in ctrl:
        if value == active:
            j = bisect_right(times,t)
            if j:
                sources[clock][t] = data[j-1][1]
    if clock == "GATE":
        clocks = [t for t,_ in ctrl]
        sources["D"] = {}
        for t,level in data:
            j = bisect_right(clocks,t)
            if j and ctrl[j-1][1]=="1":
                sources["D"][t] = level
    offsets = {}
    for pin in sources:
        pattern = rf"\(IOPATH (?:\((?:pos|neg)edge )?{pin}\)? Q" + launch.TRIPLET * 2
        pair, = re.findall(pattern,section)
        offsets[pin] = {val:int(v.replace(".","")) for val,v in zip("10",pair,strict=True)}
    coverage = Counter({pin:0 for pin in sources})
    for t,level in probes[inst+"/Q"]:
        if t < check.FIRST_SOURCE_FS:
            continue
        eligible = [pin for pin,candidates in sources.items()
                    if level in ("0","1") and candidates.get(t-offsets[pin][level])==level]
        if not eligible:
            raise ValueError(f"{inst}/Q at {t} fs has no matching control or transparent D event")
        coverage["+".join(eligible)] += 1
    if not sum(coverage.values()):
        raise ValueError(f"no Q transitions on {inst}")
    return dict(coverage)


def verify(folder, logs, info, timing, tag, period):
    """Check all bits and both clock edges, including captures at latch closure."""
    from midpoints import check, clock, delays, insertion

    case = f"{tag}_{period}"
    sdf = (folder / f"{tag}.sdf").read_text()
    arcs = delays(sdf)
    corner, = [c for c in timing["corners"] if c["name"].startswith(tag+"_")]
    rows = {r["name"]:r for r in corner["endpoints"]}
    step, words = period*1000, info["words"]
    _, expected = check.stimulus(logs/f"{case}_stimulus.log",info["top"],words,step)
    allowed = set(info["probes"])
    probes = defaultdict(list)
    with (logs/f"{case}_probe.log").open() as f:
        for line in f:
            mark,t,pin,val = line.split()
            if mark!="P" or pin not in allowed or val not in "01xz":
                raise ValueError(line)
            probes[pin].append((int(t),val))
    results = {}
    for i,inst in enumerate(info["middles"]):
        ctl = clock(info["storage"],i)
        clk = inst+"/"+ctl
        rise,fall = insertion(arcs,clk)
        obs = [(t,v) for t,v in probes[clk] if t>=check.FIRST_SOURCE_FS]
        if len(obs)<2*(words+1):
            raise ValueError(f"{clk}: missing clocks")
        for j,event in enumerate(obs):
            edge = check.FIRST_SOURCE_FS + j*(step//2) + (rise if j%2==0 else fall)
            if event != (edge, "10"[j%2]):
                raise ValueError(f"{clk}: unexpected edge {event}")
        if ctl=="CLK_N" and probes[inst+"/RESET_B"]!=[(0,"1")]:
            raise ValueError(f"{inst}: reset changed")
        sample = [obs[2*(j+1)+int(i>=4)][0] for j in range(words)]
        d = inst+"/D"
        margins = {val:[1000*(max(0,rows[d+":"+edge][k])+timing["uncertainty_ps"])
                        for k in ("setup_ps","hold_ps")]
                   for val,edge in (("0","fall"),("1","rise"))}
        events = [(t,f"D {t} {v}") for t,v in probes[d]]
        events.extend((t,f"C {t} {j} {(expected[j]>>i)&1}") for j,t in enumerate(sample))
        end = obs[-1][0]
        labels = [s for t,s in sorted(events) if t<=end]+[f"E {end}"]
        checks = check.inspect(labels,margins,None,words,expected_edges_fs=sample)
        body, = [s for s in sdf.split("\n (CELL\n") if f"(INSTANCE {inst})" in s]
        paths = propagation(body,inst,probes,ctl)
        src,dr,df = arcs[info["captures"][i]+"/D"]
        lines = (logs/f"{case}_bit{i}_events.log").read_text().splitlines()
        stop = int(lines[-1].split()[1])
        actual = [s for s in lines if s.startswith("D ")]
        projected = [(t+(dr if v=="1" else df),v) for t,v in probes[src]]
        if src!=inst+"/Q" or [f"D {t} {v}" for t,v in projected if t<stop]!=actual:
            raise ValueError(f"{inst}: Q plus interconnect differs from capture D")
        results[d] = dict(checks, rise_insertion_fs=rise, fall_insertion_fs=fall, q_events_by_path=paths)
    return results
