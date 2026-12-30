"""Screen reset troughs on a fixed set of dual-rail drivers, offline only."""

from bisect import bisect_left, bisect_right
from hashlib import sha256
from pathlib import Path
import argparse
import json
import runpy
import re

if __package__:
    from . import replay
else:
    import replay

HERE = Path(__file__).resolve().parent
ANCHOR = "tile680_coupled"
FOLDED = replay.SURF/"folded_rc/evidence"
ROUTES = replay.extract.PHYSICAL/"build/surfing/compact_route"
read = replay.extract.read
require = replay.require


def source(name):
    if name.startswith("folded_"):
        return replay.extract.flat_record(name)
    if name.startswith("routed_"):
        return read(FOLDED/f"{name}.json")
    return replay.trace(name)[0]


def layout(record):
    route = record["annotation"]["route"]
    root = ROUTES/route
    graph = read(root/"graph.json")
    rc = read(root/"rc.json")
    for key,file in (("spef_sha256","routed.spef"),("graph_sha256","graph.json")):
        require(record["annotation"][key] == sha256((root/file).read_bytes()).hexdigest(), file)
    cells = {name:(kind,{k:v for k,v in connections.items() if k != "fast"})
             for name,(kind,connections) in graph["cells"].items() if name.startswith("xg")}
    cap = []
    for gate,(kind,pins) in cells.items():
        for output in ("yf","yt"):
            node = pins[output]
            require(node[1:] == gate[2:], "unexpected rail mapping")
            cap.append(dict(net=node, kind=kind, **rc[node]))
    cap.sort(key=lambda item:(-item["cap_ff"],item["net"]))
    rails = {x["net"] for x in cap}
    largest = []
    for item in cap:
        if item["net"][1:] not in [row["net"][1:] for row in largest]:
            largest.append(item)
        if len(largest) == 4:
            break
    names, by_net = {}, {}
    net = None
    coupled = {}
    section = ""
    text = (root/"routed.spef").read_text()
    require("*C_UNIT 1 PF" in text, "expected pF")
    for line in text.splitlines():
        fields = line.split()
        if not fields:
            continue
        if fields[0].startswith("*"):
            section = fields[0]
        if len(fields)==2 and fields[1] in rails:
            names[fields[0]] = fields[1]
        elif section == "*D_NET":
            net = names.get(fields[1])
            if net:
                by_net[net] = 1000*float(fields[2])
                coupled[net] = 0
        elif section == "*CAP" and net and len(fields)==4:
            coupled[net] += 1000*float(fields[3])
    require(all(abs(coupled[row["net"]]-row["coupling_ff"]) < .00001 for row in largest),
            "SPEF coupling mismatch")
    require(all(abs(by_net[row["net"]]-row["cap_ff"]) < .00001 for row in cap), "SPEF mismatch")
    return dict(connectivity_sha256=sha256(json.dumps(cells,sort_keys=True).encode()).hexdigest(),
                largest=largest, spef_sha256=record["annotation"]["spef_sha256"])



def observe(folder):
    """Recompute the dual-rail reset gaps used by pulse_quality."""
    record = source(folder.name)
    path = folder/"trace.raw"
    helpers = runpy.run_path(str(replay.SURF/"tile/trace.py"))
    digest = helpers["payload_sha256"](path)
    require(digest == record["samples_sha256"], "wrong reset trace")
    time, volts = helpers["read_raw"](path,record["source"]["stop_ps"])
    start = bisect_left(time,record.get("startup",{}).get("quiet_start_ps",0))
    time = time[start:]
    half = record["supply_v"]/2
    gates = sorted(int(m[1]) for pin in volts if (m:=re.fullmatch(r"pin_xg(\d+)_at",pin)))
    if record.get("view") == "flat":
        # Collapsed wires retain the driver names. Only input aliases disappear.
        count = record["coverage"]["drivers"]
        gates = list(range(count-record["quality"]["gates"]["groups"],count))
    require(len(gates) == sum(record["coverage"]["gates"].values()), "gate count mismatch")

    highs = []

    def troughs(gate):
        pairs = [volts[f"{side}{gate}"][start:] for side in ("t","n")]
        events, pulses = [], []
        for rail in pairs:
            crossings = helpers["edges"](time,rail,half)
            pulses.extend(crossings["peak_v"])
            events.extend(zip(crossings["rise_ps"],crossings["fall_ps"],strict=True))
        events.sort()
        highs.append(round(min(pulses)*1e6))
        require(len(events) == len(record["source"]["words"]), "invalid pulse count")
        out = []
        for (_,fall),(rise,_) in zip(events,events[1:]):
            lo,hi = bisect_right(time,fall),bisect_left(time,rise)
            # The two rails must be low at the same sample between events.
            v = min((max(pairs[0][i],pairs[1][i]) for i in range(lo,hi)), default=half)
            out.append(round(v,8))
        return out

    require(gates == list(range(gates[0],gates[-1]+1)), "nonconsecutive driver IDs")
    peaks = [max(troughs(g)) for g in gates]
    result = dict(samples_sha256=digest, first=gates[0],
                  worst_uv=[round(v*1e6) for v in peaks])
    if record["coverage"]["receivers"] == 10:
        result["minimum_peak_uv"] = highs
    if folder.name in BASELINES:
        result["layout"] = layout(record)
    return result


BASELINES = (ANCHOR, "guide640_coupled", "routed_tt680")


def reading(name):
    return read(HERE/"reset"/(name+".json"))


def gates(row):
    return dict(enumerate(row["worst_uv"], row["first"]))


def select_pairs(reset_reference, hardware, budget):
    """Allocate half the pairs to worst reset, then fill by largest wire C."""
    require(budget in (2,4), "expected two or four pairs")
    require(reset_reference["layout"]["connectivity_sha256"] ==
            hardware["layout"]["connectivity_sha256"], "different arithmetic connectivity")
    reset = gates(reset_reference)
    pairs = sorted(reset,key=lambda g:-reset[g])[:budget//2]
    for item in hardware["layout"]["largest"]:
        gate = int(item["net"][1:])
        if gate not in pairs:
            pairs.append(gate)
        if len(pairs)==budget:
            return pairs
    raise ValueError("insufficient unique gate IDs")


def variants(name):
    base = reading(name)
    result = {f"local_{n}":select_pairs(base,base,n) for n in (2,4)}
    original = reading(ANCHOR)
    if original["layout"]["connectivity_sha256"] == base["layout"]["connectivity_sha256"]:
        reference = gates(original)
        result["original_4"] = sorted(reference,key=lambda g:-reference[g])[:4]
        for n in (2,4):
            result[f"transfer_{n}"] = select_pairs(original,base,n)
    return result


def report():
    families = {reading(anchor)["layout"]["spef_sha256"]:anchor for anchor in BASELINES}
    selections = {anchor:variants(anchor) for anchor in BASELINES}
    scores, alarms = {}, {}
    for training,tests in replay.TRIALS.items():
        for name in (training, *tests):
            record, row = source(name), reading(name)
            hardware = record.get("reference",record["annotation"])
            anchor = families[hardware["spef_sha256"]]
            values = gates(row)
            golden = (record["quality"]["gates"]["max_reset"]
                      if "quality" in record else record["worst_reset"])
            require(row["samples_sha256"] == record["samples_sha256"] and
                    len(values) == sum(record["coverage"]["gates"].values()) and
                    abs(max(values.values())-1e6*golden["volts"]) <= 6 and
                    abs(values[int(golden["pin"][1:])]-1e6*golden["volts"]) <= 6, name)
            threshold = round(100000*record["supply_v"])
            # Quantization to microvolts cannot be allowed to change a verdict.
            require(all(abs(v-threshold)>1 for v in values.values()), "ambiguous threshold")
            bad = [g for g,v in values.items() if v>=threshold]
            selected = {k:max(values[g] for g in group) for k,group in selections[anchor].items()}
            scores[name] = dict(anchor=anchor, limit_uv=threshold, failures=bad,
                                all_uv=max(values.values()), monitored_uv=selected,
                                misses=[k for k,v in selected.items() if bad and v<threshold])
            if "minimum_peak_uv" in row:
                high = dict(enumerate(row["minimum_peak_uv"],row["first"]))
                weakest = record["quality"]["gates"]["min_peak"]
                require(high.keys()==values.keys() and
                        abs(min(high.values())-1e6*weakest["volts"])<=1, "peak mismatch")
                # The archived peak detector rounds to 10 µV.
                floor = 9*threshold
                require(all(abs(v-floor)>5 for v in high.values()), "ambiguous peak")
                low = [g for g,v in high.items() if v<floor]
                monitored = {k:min(high[g] for g in group) for k,group in selections[anchor].items()}
                scores[name]["high"] = dict(all_uv=min(high.values()), limit_uv=floor, failures=low,
                                            monitored_uv=monitored,
                                            misses=[k for k,v in monitored.items() if low and v>=floor])
        if tests:
            row = scores[training]
            alarms[training] = dict(training_alarm=2*row["monitored_uv"]["local_2"] >= row["limit_uv"],
                                    failed_bursts=[n for n in tests if scores[n]["failures"]])
    return dict(pairs=selections, cases=scores, training_only=alarms)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders",type=Path,nargs="*")
    parser.add_argument("--save",action="store_true")
    args = parser.parse_args()
    if not args.folders:
        summary = report()
        output = HERE/"sentinels.json"
        if args.save:
            output.write_text(json.dumps(summary,indent=2)+"\n")
        require(read(output)==summary, "sentinel results changed")
        print(summary["pairs"])
        print(summary["training_only"])
    for folder in args.folders:
        row = observe(folder)
        file = HERE/"reset"/(folder.name+".json")
        if args.save:
            file.parent.mkdir(exist_ok=True)
            file.write_text(json.dumps(row,separators=(",",":"))+"\n")
        require(read(file) == row, str(file))
        print(folder.name, sorted(enumerate(row["worst_uv"],row["first"]),key=lambda p:-p[1])[:4], flush=True)
