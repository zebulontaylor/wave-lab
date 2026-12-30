#!/usr/bin/env python3
"""Render verified ngspice pulse crossings and measured receiver voltages offline."""

import argparse
from bisect import bisect_left
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
sys.path.insert(0, str(LAB))
sys.path.insert(0, str(LAB / "reports/surfing"))

from reports.surfing.check.verify import digest, unique, verify_spice
from reports.surfing.check.decode import decode
from reports.surfing.check.spice import bank, crossings
from surfing.arithmetic import add2
from surfing.tile.trace import read_raw, edges, events, payload_sha256

XOR_INPUTS = ("t464", "n464", "t466", "n466")


def observations(data):
    """Identify each output's actual fast pin and its upstream timing spine."""
    pins = data["pins"]
    for i, (one, zero) in enumerate(pins["outputs"]):
        if "spines" in pins:
            fast = "f" + one[1:]
            # Early outputs can leave the chain before the last level.
            leaves = next(level for level in pins["leaves"] if fast in level)
            group = leaves.index(fast) // (len(leaves) // len(pins["spines"]))
            yield group, [fast, one, zero, pins["q"][i]]
        else:
            nodes = [pins["taps"][-1], one, zero]
            if "q" in pins:
                nodes.append(pins["q"][i])
            yield 0, nodes


def raw_path(path, data):
    if data["name"] != "add2":
        return path.with_name("trace.raw")
    name = data["deck_args"]["name"]
    if not name.replace("_", "").isalnum():
        raise ValueError("invalid adder deck name")
    folder = path.parent.parent
    raw = folder / (name + ".raw")
    return raw if raw.exists() else folder / "build/surfing/arithmetic" / raw.name


def measure(path, data, vdd, names):
    """Retain every timestep on the selected nodes, rounded to 1 µV and 10⁻⁶ ps."""
    if "trace_sha256" in data and sha256(path.read_bytes()).hexdigest() != data["trace_sha256"]:
        raise ValueError(f"{path}: raw trace hash differs from measurement")
    if "samples_sha256" in data and payload_sha256(path) != data["samples_sha256"]:
        raise ValueError(f"{path}: raw sample hash differs from measurement")
    time, signals = read_raw(path, data["source"]["stop_ps"])
    for name, saved in data["edges"].items():
        if data["name"] == "add2":
            measured = add2.edges(time, signals[name], vdd/2)
        else:
            measured = edges(time, signals[name], vdd/2)
            if "start_v" in saved:
                measured.update(start_v=signals[name][0], end_v=signals[name][-1])
        if saved != measured:
            raise ValueError(f"{path}: measured {name} differs from crossing log")
    return dict(time=[round(t, 6) for t in time],
                uv={n: [round(v*1e6) for v in signals[n]] for n in sorted(names)})


def samples(path, data, vdd, monitors, save, raw=None):
    names = {n for _, row in monitors for n in row}
    raw = raw or raw_path(path, data)
    archive = HERE / "samples" / (data["deck_sha256"][:16] + ".json.gz")
    key = digest([data["edges"], data.get("samples_sha256")])
    if raw.exists():
        sample = measure(raw, data, vdd, names)
        if save:
            archive.parent.mkdir(exist_ok=True)
            content = json.dumps(dict(crossings=key, sample=sample), separators=(",", ":"))
            archive.write_bytes(gzip.compress(content.encode(), mtime=0))
        return sample
    if save:
        raise ValueError(f"no raw waveform at {raw}")
    if archive.exists():
        record = json.loads(gzip.decompress(archive.read_bytes()))
        if record["crossings"] != key:
            raise ValueError(f"{archive}: voltage samples belong to different crossings")
        return record["sample"]
    return None


def bus(data, which, tap):
    """Decode chronological rail events independently of the stimulus."""
    pins, edge, src = data["pins"], data["edges"], data["source"]
    rails = bank(edge, pins[which])
    words = decode(which, rails, len(rails), edge[tap]["rise_ps"], src["period_ps"], src["stop_ps"])
    return rail_events(rails), words


def rail_events(rails):
    return [sorted([r, f, value] for value, train in enumerate(pair) for r, f in train)
            for pair in rails]


def shapers(model, monitors, stages):
    """Follow each tap's two inputs in the checked SPICE deck."""
    subcircuits = [l.split() for l in model["deck"].splitlines() if l.startswith("X")]
    drivers = {p[2]: p[1] for p in subcircuits if p[4:5] == ["inv"]}
    gates = {p[3]: p[1:3] for p in subcircuits if p[5:6] == ["surf_tap"]}
    loads = {p[2]: p[1] for l in model["deck"].splitlines() if l.startswith("Rp")
             for p in [l.split()]}
    for (chain, nodes), stage in zip(monitors, stages):
        if not loads[nodes[0]].startswith(f"p{chain}_{stage}_"):
            raise ValueError("wrong output tap")

    def count(pin, stop):
        seen = set()
        while pin != stop:
            if pin in seen or pin not in drivers:
                raise ValueError("broken inverter chain")
            seen.add(pin)
            pin = drivers[pin]
        return len(seen)

    def shape(tap):
        local, inverted = gates[tap]
        steps = count(local, model["pins"]["root"])
        delay = count(inverted, local)
        if steps % 2 or not delay % 2:
            raise ValueError("wrong shaper polarities")
        return [tap, steps // 2, delay]

    return [[shape(t) for t in row] for row in model["pins"]["spines"]]


def burst(data):
    """Use every physical transmitter for occupancy, and one per bit for the selector."""
    from reports.surfing.check.spice import fanout_model
    from reports.surfing.tile_metrics import launch_clearance
    src, pins, edge = data["source"], data["pins"], data["edges"]
    period = src["period_ps"]
    offset = data.get("data_offset_ps")
    rev = data.get("profile") or (f"fanout_d{offset}" if offset is not None else "fanout")
    case = (data["variant"], data["read_shift_ps"]) if rev == "inset_gds" else None
    summary = verify_spice(data, "tile", "tt", rev=rev, period_ps=period, lean_case=case)
    model = fanout_model("tt", period, rev, lean_case=case)
    if rev == "fanout":
        margins = json.loads((LAB.parent / "wave-physical/surfing/optimized/rates/input_margins.json").read_bytes())
        guard, = [row for row in margins if row["samples_sha256"] == data["samples_sha256"]]
        summary.update(launch_clearance(data, guard))
    elif rev == "fanout_d70":
        replay = json.loads((LAB / "reports/surfing/comparison.json").read_bytes())["fast_replays"]["tt400_d70"]
        summary.update(data_center_ps=offset, launch_guard_passed=summary["guards"]["tx_10pct_ps"] > 0,
                       flags=replay["recovery_flags"], **summary["guards"])
    elif rev == "fanout_d41":
        probe = json.loads((LAB.parent / "wave-physical/surfing/optimized/recovery/results.json").read_bytes())
        record, = [r for r in probe["recorded_pins"] if r["source_sha256"] == data["samples_sha256"]]
        gate, nxt = record["intervals"][:2]
        parts = [gate[key] for key in ("fall_to_low_ps", "low_to_ready_ps", "ready_to_trigger_ps")]
        if abs(sum(parts)+nxt["delay_ps"]-gate["gap_ps"]) > .003:
            raise ValueError("inconsistent recovery times")
        summary.update(data_center_ps=data["data_offset_ps"], launch_guard_passed=summary["guards"]["tx_10pct_ps"]>0,
                       recovery=[gate["gap_ps"], *parts, nxt["delay_ps"]], **summary["guards"])
    else:
        if not summary["accepted"]:
            raise ValueError("rejected early-output burst")
        summary.update(data_center_ps=data["data_offset_ps"], **summary["guards"])
    inputs = rail_events(bank(edge, pins["inputs"]))
    outputs = rail_events(bank(edge, pins["outputs"]))
    words = []
    for i, value in enumerate(src["words"]):
        tx = [pin[i][0] for pin in inputs]
        rx = [pin[i][0] for pin in outputs]
        q = data["q"][i]
        words.append(dict(read=q["time_ps"], start=min(tx), ready=max(tx),
                          tx_end=min(pin[i][1] for pin in inputs), first=min(rx),
                          valid=max(rx), end=min(pin[i][1] for pin in outputs),
                          operands=[(value >> j) & 15 for j in range(0, 64, 4)],
                          results=[(q["word"] >> j) & 1023 for j in range(0, 40, 10)]))
    levels = {gate["id"]: gate["level"] for gate in model["graph"]["nodes"]}
    for frame in data["three_words"]:
        i = frame["launch"]
        if not all("witness" in row for row in frame["older"]):
            continue
        older = [dict(**row["witness"], launch=row["launch"], count=row["old_arithmetic_high"],
                      level=levels[row["witness"]["gate"]]) for row in frame["older"]]
        w = words[i]
        # A strict triple must end at the first output even when that gate stays high.
        end = min(w["tx_end"], *(gate["fall_ps"] for gate in older))
        end = min(end, words[i-2 if summary["peak_inflight"] == 3 else i-1]["first"])
        if end > w["ready"]:
            w.update(probes=older, until=end)
    if summary["peak_inflight"] == 3 and not any("probes" in w for w in words):
        raise ValueError("missing simultaneous gate witnesses")
    monitors = list(observations(data))
    taps = [next(i for i, level in enumerate(pins["leaves"]) if names[0] in level)
            for _, names in monitors]
    return dict(summary=summary, words=words, root=crossings(edge, pins["root"]),
                spines=[[crossings(edge, tap) for tap in group] for group in pins["spines"]],
                shapers=shapers(model, monitors, taps),
                inputs=[inputs[group[0]] for group in model["groups"]], outputs=outputs,
                monitors=monitors, output_taps=taps, stop=src["stop_ps"], vdd=data["supply_v"],
                temperature=data["temperature_c"], deck=data["deck_sha256"], analog=None)


def load(path, save=False, macro=False):
    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    if data.get("annotation", {}).get("route") in ("cut2_tx2", "cut2_guide"):
        from traceview.surfing.routed import view
        return view(data, path, save)
    if data.get("variant") in ("fanout", "cut2", "tail3_w095") and not macro:
        return burst(data)
    args = data.get("deck_args", {})
    name = data["name"]
    corner = args["corner"] if name == "add2" else data["timing"]["corner"]
    ports = bool(args.get("boundary"))
    if "gasp.spice" in data.get("includes_sha256", {}):
        rev = "gasp"
    elif data.get("by_output"):
        rev = "sized" if data.get("sized") else "tapered" if data.get("tapered") else "v1b"
    else:
        rev = "repair" if data.get("tapered") else "v1"
    if macro:
        from traceview.surfing import physical
        summary, activity, drawing, data["samples_sha256"] = physical.verify(path, data)
    elif "witnesses" in data and "failure" not in data:
        from reports.surfing.check.verify import verify_witness_repair
        summary = verify_witness_repair(data)
    else:
        period = 600 if rev == "repair" and data["source"]["period_ps"] == 600 else None
        summary = verify_spice(data, name, corner, linked=bool(args.get("links")),
                               ports=ports, rev=rev, period_ps=period)
    pins, edge = data["pins"], data["edges"]
    taps = pins["taps"]
    inputs, src = bus(data, "inputs", taps[0])
    outputs, dst = bus(data, "outputs", taps[-1])
    spines = [[crossings(edge, tap) for tap in group] for group in pins.get("spines", [taps])]
    vdd, temp = add2.PVT[corner]
    monitors = list(observations(data))
    if summary["links"]:
        first = [add2.rails(g[0]) for g in add2.stages(summary["links"])[0]]
        level = decode("stage 1", bank(edge, first), len(first), edge[taps[int(ports)]]["rise_ps"],
                       summary["period_ps"], data["source"]["stop_ps"])
    # JSON numbers lose precision for packed 64-bit tile operands. Store nibbles LSB first.
    words = []
    for i, (a, b) in enumerate(zip(src, dst, strict=True)):
        nibbles = [(a.value >> j) & 15 for j in range(0, len(inputs), 4)]
        results = [(b.value >> j) & 1023 for j in range(0, len(outputs), 10)]
        read = None
        if "q" in pins:
            read = edge["clk"]["rise_ps"][i] + 2 * summary["period_ps"]
        words.append(dict(read=read, start=a.first_rise, ready=a.last_rise, first=b.first_rise,
                          valid=b.last_rise, end=b.first_fall, operands=nibbles, results=results))
        if summary["links"]:
            words[-1]["stage"] = [level[i].last_rise, level[i].first_fall]
    probes = list(monitors)
    repair = "repair" in summary or summary.get("revision") == "witness_repair"
    if repair:
        probes.append((0, ["f474", *XOR_INPUTS]))
    raw = None
    if macro and save:
        folder = physical.run.BUILD / "eight" if args["links"] == 5 else physical.run.DEST
        raw = folder / (args["name"] + ".raw")
    analog = samples(path, data, vdd, probes, save, raw)
    if analog:
        validate_voltages(analog, probes, edge, vdd, len(words))
    view = dict(summary=summary, words=words, root=crossings(edge, pins["root"]),
                spines=spines, inputs=inputs, outputs=outputs, monitors=monitors,
                stop=data["source"]["stop_ps"], vdd=vdd, temperature=temp,
                deck=data["deck_sha256"], analog=analog, overlap=data.get("overlap"))
    if repair and analog:
        results = [w["results"][0] for w in words]
        view["xor"] = xor_windows(data, analog, results, [q["word"] for q in data["q"]])
    if macro:
        view.update(activity=activity, drawing=drawing)
    return view


def validate_voltages(sample, monitors, events, vdd, count):
    """Recheck saved microvolt samples against independently archived half-supply events."""
    time = sample["time"]
    if len(time) < 2 or any(a >= b for a, b in zip(time, time[1:])):
        raise ValueError("invalid voltage sample times")
    local = {}
    for _, row in monitors:
        for node in row:
            volts = sample["uv"][node]
            if len(volts) != len(time):
                raise ValueError(f"{node}: missing voltage samples")
            measured = edges(time, volts, vdd * 500000)
            if node in events:
                for kind in ("rise_ps", "fall_ps"):
                    for t, expected in zip(measured[kind], events[node][kind], strict=True):
                        if abs(t - expected) > .003:
                            raise ValueError(f"{node}: voltage crossing differs from trace")
            if node == row[0]:
                if len(measured["rise_ps"]) != count or len(measured["fall_ps"]) != count:
                    raise ValueError(f"{node}: missing timing pulses")
                local[node] = measured["rise_ps"]
    sample["fast"] = local


def xor_windows(data, analog, expected, stored):
    """Associate the two XOR inputs, output and Q with each local timing pulse."""
    from surfing.review import corners

    if "witnesses" in data:
        key = "witness_tt" if "failure" in data else "witness_repair_tt"
    else:
        key = "ff" if "failure" in data else "repair_ff"
    record = json.loads((corners.HERE / "corners.json").read_bytes(), object_pairs_hook=unique)[key]
    corners.compare(record, data)
    timing = corners.xor_timing(record, data)
    t, uv = analog["time"], analog["uv"]
    threshold = data["supply_v"] * 500000
    early = edges(t, uv["f474"], threshold * .2)["rise_ps"]
    pins = [*XOR_INPUTS, "t474", "n474"]
    pulses = {n: edges(t, uv[n], threshold) for n in pins}
    inputs = [events(pins[j:j+2], pulses) for j in (0, 2)]
    outputs = events(pins[4:], pulses)
    period = data["source"]["period_ps"]
    windows = []
    for i, (fast, onset, a, b, clock, want, got) in enumerate(zip(
            analog["fast"]["f474"], early, *inputs, data["edges"]["clk"]["rise_ps"],
            expected, stored, strict=True)):
        left = bisect_left(t, fast-period/2)
        right = bisect_left(t, fast+period/2)
        read = clock + 2*period
        sample = bisect_left(t, read)
        q = uv["q8"][sample-1:sample+1]
        value = (want >> 8) & 1
        hits = [v for r, _, v in outputs if abs(r-fast) < period/2]
        if (a[2] ^ b[2] != value or hits != ([value] if want == got else [])
                or len(q) != 2 or any((v >= threshold) != bool(got & 256) for v in q)):
            raise ValueError(f"unexpected XOR outcome on launch {i}")
        start, end = max(a[0], b[0]), min(a[0]+a[1], b[0]+b[1])
        peak = max(uv["t474" if value else "n474"][left:right])/1e6
        if (peak != record["output8_peak_v"]["t474" if value else "n474"][i]
                or timing[i]["overlap_ps"] != round(end-start, 3)
                or abs(timing[i]["fast10_minus_close_ps"] - (onset-end)) > .003):
            raise ValueError(f"voltage differs from measured XOR on launch {i}")
        windows.append(dict(start=start, end=end, fast=fast, onset=onset, read=read, expected=want, stored=got,
                            overlap=round(end-start, 3), peak=peak,
                            inputs=[pins[1-a[2]], pins[3-b[2]]]))
    for replay in data.get("witnesses", []):
        windows[replay["launch"]]["replay"] = replay["replay_launch"]
    return windows


def counterexample(path, save=False, witness=False):
    """Keep the failed run out of the ordinary passing trace decoder."""
    from reports.surfing.audit import failed_dot

    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    if witness:
        from reports.surfing.check.verify import verify_witness
        summary = verify_witness(data)
        corner = "tt"
    else:
        summary = failed_dot(data)
        corner = "ff"
    if (data["supply_v"], data["temperature_c"]) != add2.PVT[corner]:
        raise ValueError("supply or temperature differs from failure record")
    pins = [(0, ["f474", *XOR_INPUTS, "t474", "n474", "q8"])]
    analog = samples(path, data, data["supply_v"], pins, save)
    if not analog:
        raise ValueError("missing voltage record for failed run")
    failure = data["failure"]
    expected, actual = failure["expected_words"], failure["stored_words"]
    if expected != summary["expected"] or actual != summary["actual"]:
        raise ValueError("counterexample differs from measured failure")
    validate_voltages(analog, pins, data["edges"], data["supply_v"], len(actual))
    windows = xor_windows(data, analog, expected, actual)
    if failure["input_overlap_ps"] != [w["overlap"] for w in windows]:
        raise ValueError("input overlap differs from measured failure")
    return dict(analog=analog, xor=windows, vdd=data["supply_v"], deck=data["deck_sha256"],
                period=data["source"]["period_ps"], source=data["source"])


def phase_trials():
    """Compare different and matched launch histories on the same pulsed-input circuit."""
    from reports.surfing import audit
    from surfing.review import adder

    pair = audit.restoration({})
    history = json.loads((adder.HERE / "adder.json").read_bytes(), object_pairs_hook=unique)
    adder.check(history)
    result = {}
    for corner, modes in history["runs"].items():
        result[corner] = dict(pair[corner + "_links"], period=add2.LINKS[corner][0],
                              matched={mode: row["change_ps"] for mode, row in modes.items()})
    return result


def comparison(path, revision):
    """Use the same audited layout, guarded timing and area inputs as the report."""
    from reports.surfing import audit
    from surfing.area import estimate
    report = json.loads(path.read_bytes(), object_pairs_hook=unique)
    controls = audit.controls({})
    area = audit.area({}, controls, audit.settled({}))
    if area != report["area"] or controls != report["controls"]:
        raise ValueError("tile comparison differs from the saved measurements")
    base = json.loads((estimate.HERE / "results.json").read_bytes())
    model = estimate.estimate("tile", base["references"], base["dual_rail_footprints"], revision)
    return dict(area=model["prefill_um2"], controls=controls)


def tile_comparison(report, source):
    """Join a burst to the audited comparison by its complete crossing-file hash."""
    saved = json.loads((LAB / "reports/pareto/results.json").read_bytes(), object_pairs_hook=unique)
    digest = sha256(source.read_bytes()).hexdigest()
    matches = [(k, d) for k, d in saved["surfing"].items()
               if saved["sources"].get(d["source"]) == digest]
    if len(matches) != 1:
        raise ValueError("burst does not match the Pareto evidence")
    name, d = matches[0]
    data = json.loads(report.read_bytes(), object_pairs_hook=unique)
    summary = data["compact_wires"][name] if d.get("routed") else data["transistor_tiles"][name]
    if data["sha256"][d["source"]] != digest or d["area"] != summary["prefill_um2"]:
        raise ValueError("different burst area or evidence")
    split = None
    if d.get("split"):
        row = d["split"]
        split = dict(passed=True, read=row["read"], margin=[row["before"], row["after"]])
    if d["group"] in ("tail3_inset", "cut2_strong"):
        profile = "strong_gds" if d["group"] == "cut2_strong" else "inset_gds"
        split = next((r for r in saved["splits"] if r["profile"] == profile
                      and r["period"] == d["period"] and r["read"] == d["latency"]), None)
    cases = saved["cases"]
    controls = {}
    for key in ("tile_compact/1", "pipe2d/2", "pipe8/8"):
        point = cases["tt/0/1/fixed"]["settings"][key]
        controls[key] = dict(area=point[0], period=point[1],
                             sdf=cases["tt/0/1/sdf"]["settings"].get(key) == point,
                             stress=cases["tt/50000/1/fixed"]["settings"][key][1])
    forecast = d.get("forecast")
    circuits = [(k, r) for k, r in saved["surfing"].items() if r.get("group") == "tile_reg"]
    eligible = [(k, r) for k, r in circuits if r["accepted"]]
    if eligible:
        key, clocked = min(eligible, key=lambda pair: pair[1]["period"])
        record = data[key]
        if not record["passed"] or record["stored_bits"] != 40*record["launches"] or (
                clocked["period"], clocked["area"]) != (record["period_ps"], record["cell_area_um2"]):
            raise ValueError("unmatched registered tile")
    else:
        clocked = None
    weak = saved["surfing"]["weak_rc_tt"]
    if (saved["experiments"]["weak_power"] != data["weak_power"]
            or weak["accepted"] != data["weak_power"]["passed"]):
        raise ValueError("different weak-cell stress verdict")
    return dict(area=d["area"], controls=controls, split=split, burst=True, weak=weak,
                rejected=d.get("rejected"), witness=d.get("witness"),
                additional=bool(d.get("controls")), forecast=forecast, probes=d.get("probes"),
                clocked=clocked, misses=[dict(period=r["period"], reason=r["rejected"])
                                        for _,r in circuits if not r["accepted"]])


def render(paths, output, save=False, report=None, failure=None, macros=(), witness=None):
    traces = [load(path, save) for path in paths]
    if any(t["summary"]["links"] for t in traces):
        traces[0]["phase"] = phase_trials()
    if not paths and not macros:
        raise ValueError("select at least one passing trace")
    for path in macros:
        trace = load(path, save, macro=True)
        traces.append(trace)
        traces[0].setdefault("layouts", {})[trace["summary"]["links"]] = trace.pop("drawing")
    for key, source, corner in (("failure", failure, "ff"), ("witness", witness, "tt")):
        if source:
            original = counterexample(source, save, witness=key == "witness")
            traces[0][key] = original
            for path, trace in zip(paths, traces):
                if "xor" in trace and trace["summary"]["corner"] == corner:
                    if json.loads(path.read_bytes())["source"] != original["source"]:
                        raise ValueError(f"{corner} repair changes the launch schedule or data")
    if report:
        tiles = [(t, path) for t, path in zip(traces, paths) if t["summary"]["operation"] == "tile"
                 and t["summary"]["corner"] == "tt"]
        if not tiles:
            raise ValueError("the comparison requires a nominal TT tile")
        for tile, path in tiles:
            tile["comparison"] = (tile_comparison(report, path) if "output_taps" in tile
                                  else comparison(report, tile["summary"]["revision"]))
    payload = json.dumps(traces, allow_nan=False, separators=(",", ":")).replace("<", r"\u003c")
    page = (HERE / "viewer.html").read_text().replace("/* TRACES */", payload)
    page = page.replace("/* LAYOUT */", (HERE / "layout.js").read_text() if macros else "")
    output.parent.mkdir(parents=True, exist_ok=True)
    from reports.local_page import publish
    publish(output, page)
    count = sum(bool(t["analog"]) for t in traces)
    print(f"{output}: {len(traces)} verified ngspice traces, {count} with voltages"
          + (", separate FF failure" if failure else "") + (", separate TT failure" if witness else ""))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, help="ngspice crossing JSON files")
    parser.add_argument("-o", "--output", type=Path, default=LAB / "build/surfing.html")
    parser.add_argument("--save-samples", action="store_true", help="archive output voltages from adjacent raw files")
    parser.add_argument("--comparison", type=Path, help="audited tile comparison JSON")
    parser.add_argument("--failure", type=Path, help="FF dot-product failure JSON")
    parser.add_argument("--witness", type=Path, help="TT directed dot-product failure JSON")
    parser.add_argument("--macro", type=Path, action="append", default=[], help="extracted layout trace JSON")
    args = parser.parse_args()
    try:
        render(args.paths, args.output, args.save_samples, args.comparison, args.failure,
               args.macro, args.witness)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        parser.error(str(error))
