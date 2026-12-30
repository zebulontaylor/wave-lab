"""Recheck the archived VCS logs, then build the offline RV32 issue timeline."""
import argparse
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys

if __package__:
    from . import dot
    from .evidence import ARCHIVE, HERE, LAB, RV, LATENCIES, read, require
else:
    import dot
    from evidence import ARCHIVE, HERE, LAB, RV, LATENCIES, read, require
sys.path[:0] = [str(RV/"tb"), str(LAB)]
import rv32_surf as model
from reports.local_page import replace

PROFILES = LAB.parent/"wave-eda/surfing/transfer/backannotate"
MACROS = LAB.parent/"wave-physical/surfing/compile_io/evidence"
TRIALS = {"calibrated": ("phase760", "tt", 760, -255),
          "pulse": ("pre760", "tt", 760, -152),
          "ff": ("pre530", "ff", 530, -106)}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def program_words(raw):
    """Take instructions from the actual simulator image, independent of local clang."""
    lines = iter(raw.decode().splitlines())
    suite = {}
    for _ in range(int(next(lines))):
        name, size, count = next(lines).split()
        words = [int(next(lines), 16) for _ in range(int(size))]
        require(name not in suite and len(list(model.execute(words))) == int(count),
                f"{name}: inconsistent instruction count")
        suite[name] = words
    require(next(lines, None) is None and model.image(suite).encode() == raw, "different image")
    return suite


def replay(meta, payload):
    """Match each event to its dynamic instruction, including repeated PCs."""
    suite = program_words(payload["programs.hex"])
    report = json.loads(payload["rv32_surf.json"])
    require(report["programs_sha256"] == meta["files"]["programs.hex"] and
            report["project"] == "wave-rv32-surf", "different CAE suite")
    traces = {l:StringIO(payload[f"rv32_surf_{l}.log"].decode()) for l in LATENCIES}
    programs = {}
    for name, image in suite.items():
        steps = list(model.execute(image))
        rows, runs = [], {}
        for l, stream in traces.items():
            events = model.compare(stream, name, model.schedule(steps, l))
            stats = model.metrics(events, l)
            require(all(report["runs"][str(l)][name][k] == v for k,v in stats.items()),
                    f"{name}: different counters for latency {l}")
            retire = [t for t,k in events if k == "W"]
            slots = []
            require(len(retire) == len(steps), "retirement count")
            for i,(step, wb) in enumerate(zip(steps, retire)):
                pc, word, fault, rd, value = events[wb,"W"]
                ex = wb-l-2
                if not l:
                    rows.append([pc, word, rd, value, *step.sources, fault, step.store_data,
                                 step.request, step.target, None])
                else:
                    require(rows[i][:4] == [pc,word,rd,value] and events[ex,"E"][0] == pc,
                            "commit order or execution edge changed")
                    if (ex,"L") in events:
                        launch = [*events[ex,"L"][1:], *events[wb-1,"V"]]
                        if rows[i][-1] is None:
                            rows[i][-1] = launch
                        require(rows[i][-1] == launch, "arithmetic differs across latencies")
                # Reference S is a decode interlock, one edge before a vacant EX slot.
                s = ex-1 if l else ex-2
                waits = []
                while (s,"S") in events:
                    flags = events[s,"S"]
                    waits.append(flags[1]+2*flags[2] if flags else 4)
                    s -= 1
                slots.append([ex, *events.get((ex,"E"),(pc,0,0))[1:], waits[::-1]])
            require(sum(len(r[3]) for r in slots) == stats["stalls"], f"{name}: unmatched stall")
            runs[l] = dict(stats=stats, slots=slots)
        programs[name] = dict(rows=rows, runs=runs)
    require(not any(t.read() for t in traces.values()), "unmatched trailing events")
    return programs


def high_intervals(folder, run):
    """Two observed highs and a lower bound on all TX #2 rails being high."""
    require(all(digest(folder/file) == run["hashes"][file] for file in ("pins.json","results.json")),
            "different transistor measurements")
    edges = json.loads((folder/"pins.json").read_bytes())["half"]
    row = json.loads((folder/"results.json").read_bytes())
    overlap = run["overlap"]
    touch = overlap["simultaneous_three"][0]
    last = edges[touch["last_pin"]]
    gate = row["core"]["overlap"][1]["witness"]
    first, complete = overlap["launches"][2]["tx_ps"]
    guaranteed = round(first + row["quality"]["transmitters"]["width_ps"][0], 3)
    intervals = [[last["rise_ps"][0], last["fall_ps"][0]],
                 [gate["rise_ps"], gate["fall_ps"]], [complete, guaranteed]]
    require(gate["pin"] == touch["gate"] and intervals[0][1] == touch["last_fall_ps"] and
            max(a for a,b in intervals) == touch["time_ps"] and
            round(min(b for a,b in intervals) - complete, 3) == touch["shared_ps"],
            "different shared pulse interval")
    return intervals


def pulses(meta, physical, variant):
    sys.path.insert(0, str(RV/"surfing/exec"))
    from pulses import emit

    name, corner, spacing, offset = TRIALS[variant]
    proof = json.loads((HERE/f"{variant}.json").read_text())
    require(all(meta["files"][k] == v for k,v in proof["shared"].items()), "pulse trace changed")
    profile = json.loads((PROFILES/f"{name}_profile.json").read_bytes())
    graph = json.loads((RV/"surfing/exec/graph.json").read_bytes())
    body = emit(graph, profile, idle_option=True)
    require(sha256(body.encode()).hexdigest() == proof["rtl"], "different pulse implementation")
    base = f"estimated-{corner}-{spacing}-{-offset}"
    run = physical["runs"][base+"-train"]
    passed = variant != "pulse"
    config = run["settings"]
    require(config["period_ps"] == spacing and config["data_offset_ps"] == offset and
            config["cycles"] == 3 and config["mode"] == "estimated" and run["useful"] == 4 and
            not any(run["port_errors"]), "changed training circuit or output")
    if passed:
        cpu = physical["runs"][base+"-cpu"]
        require(cpu["electrical"] == "pass" and cpu["settings"] == config and
                cpu["useful"] == 6 and not any(cpu["port_errors"]), "CPU operands failed")
    routed = None
    if variant == "calibrated":
        key = base.replace("estimated", "extracted")+"-train"
        trial = physical["runs"][key]
        raw = RV/"surfing/physical/measurements"/key/"results.json"
        require(digest(raw) == trial["hashes"][raw.name] and
                trial["settings"] == dict(config, mode="extracted") and
                trial["useful"] == run["useful"] and trial["electrical"] == "fail" and
                trial["port_errors"][1] > 0, "different routed control")
        routed = dict(bad=trial["port_errors"][1], bits=32*trial["useful"],
                      slack=trial["launch_margin_ps"]["tx_post"], read=trial["read_ps"])
    period = profile["period_ps"]
    records = run["overlap"]["launches"][:3]
    require(profile["graph_sha256"] == physical["graph_sha256"] and
            period == spacing and run["electrical"] == ("pass" if passed else "fail"),
            "changed training reference")
    raw = proof["overlap"].split()
    fields = dict(token.split("=") for token in raw[1:])
    levels = list(map(int, fields["levels"].split(",")))
    phase = int(fields["phase_ps"])
    windows = [profile["tx_ps"], *(r["pulse_ps"] for r in profile["levels"])]
    require(len(levels) == int(fields["words"]) == 3 and all(
        windows[j][0] <= phase+i*period < windows[j][1] for i,j in enumerate(levels)),
        "pulse evidence disagrees with fitted level windows")
    require([len(r["in_flight"]) for r in records] == [1,2,2] and
            records[1]["tx_ps"][1] < records[0]["rx_ps"][0] < records[2]["tx_ps"][1],
            "different complete-wave ordering")
    touch = run["overlap"]["simultaneous_three"][0]
    require(touch["time_ps"] == records[2]["tx_ps"][1] and touch["prior_gates"] > 0 and
            touch["older_receiver_pins"] == 32 and touch["shared_ps"] > 0, "no observed pulse overlap")
    return dict(period=period, launches=records, phase=phase, levels=levels, windows=windows,
                offset=offset, passed=passed, ramp=run["before_next_input_ramp_ps"], route=routed,
                highs=high_intervals(RV/"surfing/physical/measurements"/(base+"-train"), run),
                touch=touch, hold=run["capture_margin_ps"]["hold"],
                time=int(fields["time_ps"]), run=proof["run"], slack=run["launch_margin_ps"]["tx_pre"])


def masks():
    directory = MACROS.parents[1]/"assembly/compiled"
    original = json.loads((directory/"rv32_surf_operation_reg.json").read_bytes())
    filled = json.loads((directory/"rv32_exec_filled.json").read_bytes())
    patch = json.loads((directory/"rv32_exec_filled_repairs.json").read_bytes())
    route = json.loads((MACROS/"routes/rv32_exec.json").read_bytes())
    require(original["sha256"]["routed.def"] == route["sha256"]["routed.def"] and
            patch["original_gds_sha256"] == original["sha256"]["rv32_surf_operation_reg.gds"] and
            patch["repaired_sha256"] == filled["sha256"]["routed.def"] and
            original["mos_graph"] == filled["mos_graph"] and patch["layer"] == "met2",
            "different assembly or edit")
    edit, = patch["edits"]
    return dict(pin=edit["net"], area=edit["added_nm2"]/1e6,
                original=original["drc"]["klayout_items"], filled=filled["drc"]["klayout_items"],
                magic=filled["drc"]["magic"])


def macros(meta, physical):
    selected = json.loads((RV/"surfing/exec/selected.json").read_bytes())
    match = selected["selection"]
    folder = MACROS/"increment"
    route = MACROS/"routes/rv32_exec.json"
    small = json.loads((folder/"preflight.json").read_bytes())
    large = json.loads(route.read_bytes())
    require(physical["route_sha256"] == digest(route) and large["routed"] and
            not large["router_violations"], "different routed execution block")
    require(match["winner"] == "increment_lead" and match["depth"] == small["depth"] and
            match["mapping_sha256"] == digest(folder/"mapping.json") and
            match["source_file_sha256"] == digest(folder/"rv32_surf_operation.json") and
            selected["shared_inputs_sha256"]["programs.hex"] == meta["files"]["programs.hex"] and
            all(selected["identical_traces_sha256"][str(i)] == meta["files"][f"rv32_surf_{i}.log"]
                for i in LATENCIES), "selected execution block differs")
    keys = ("physical_cells", "depth", "cell_area_um2", "placed_core_area_um2")
    return {k:{field:row[field] for field in keys} for k,row in (("selected",small),("routed",large))}


def controller(meta, macro):
    screens = {}
    retimed = meta["retimed"]
    require(retimed["rtl"] == digest(RV/"rtl/rv32_surf_retimed.sv") and
            all(retimed["matches"][str(i)] == meta["files"][f"rv32_surf_{i}.log"] for i in (1,3)),
            "different retimed controller")
    for key, family, label in ((1,"surf","l1"), (3,"surf","l3"), ("r1","retimed","l1"),
                               ("r3","retimed","l3"), ("fixed","retimed","fixed")):
        doc = json.loads((RV/f"timing/{family}/{label}.json").read_bytes())
        settings = doc["settings"]
        core = doc["rv32_surf_core" if family == "surf" else "core"]
        src = "rtl/rv32_surf_core.sv" if family == "surf" else "rtl/rv32_surf_retimed.sv"
        require(core["inputs"][src] == digest(RV/src) and
                settings["latency"] == (3 if label == "l3" else 1) and
                (settings["drive"] if family == "surf" else settings["conventional"] == (key == "fixed")),
                "different controller screen")
        tt = core["corners"]["tt_025C_1v80"]
        path = tt["paths"]["registers"]
        require(path["setup_ps"]+tt["register_slack_ps"] == settings["period_ps"],
                "inconsistent controller timing")
        area = core["area_um2"]
        if key == "fixed":
            require(core["inputs"]["controller.v"] == screens["r1"]["netlist"],
                    "carry-select remapped the controller")
        else:
            # The mapped boundary uses placeholder flops for 65 inputs and 32 outputs.
            area += macro["cell_area_um2"] - 97 * core["sequential_um2"] / core["flops"]
        screens[key] = dict(path, period=settings["period_ps"], slack=tt["register_slack_ps"],
                            area=round(area,4), netlist=core["inputs"]["mapped.v"])
    return screens


def collect():
    raw = ARCHIVE.read_bytes()
    meta, payload = read(raw)
    physical = json.loads((RV/"surfing/physical/summary.json").read_bytes())
    blocks = macros(meta, physical)
    return dict(programs=replay(meta, payload), **{k:pulses(meta,physical,k) for k in TRIALS},
                screens=controller(meta, blocks["routed"]), macros=blocks, masks=masks(),
                packed=dot.collect(), run=meta["graph"], retimed=meta["retimed"]["run"],
                sha=sha256(raw).hexdigest(), rom=meta["files"]["programs.hex"])


def publish(data, output):
    html = (HERE/"viewer.html").read_text()
    content = json.dumps(data, separators=(",",":"), allow_nan=False).replace("<","\\u003c")
    replace(output, html.replace("__ARCHIVE__", "../traceview/rv32/traces.tar.xz").replace("__RV_DATA__", content))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", type=Path, default=LAB/"build/rv32.html")
    args = parser.parse_args()
    records = collect()
    publish(records, args.o)
    print(f'{args.o} · {len(records["programs"])} programs × {len(LATENCIES)} verified traces')
