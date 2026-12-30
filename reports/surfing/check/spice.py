"""Check the generated timing network and the saved half-supply crossings."""

from hashlib import sha256
import json

from .decode import check, decode, finite, require, result, spine, train
from .guards import data_gaps, launch_guards, older_words, read_guards


# Choose the read from the experiment before looking at any stored result.
FANOUT_READS = {
    ("tt", 520): (3, 0), ("tt", 480): (3, 120), ("tt", 460): (3, 230), ("tt", 450): (3, 225),
    ("ff", 330): (3, 0), ("ss", 1600): (3, 0),
}
SHIFTED_FANOUT = {"fanout_d41": (460, 41), "fanout_d70": (400, 70)}
DIRECTED_FANOUT = "fanout_d70_stress"
DIRECTED_INDICES = (0, 1, 8400, 8401, 8402, 8403)
FUSED_READS = {("tt", 720): (2, 0), ("tt", 480): (3, 0)}
LEAN = ("primary", "strong", "strong_gds", "inset_gds")
# The graph and read shift are fixed by the experiment, before any edge is decoded.
LEAN_TT = {
    ("primary", 480): (("pruned", 0),), ("strong", 480): (("cut2", -80),),
    ("strong_gds", 480): (("cut2", 20),), ("inset_gds", 520): (("cut2", -60),),
    ("inset_gds", 440): (("tail3_w095", 180), ("tail3_h240", 180)),
    ("inset_gds", 460): (("tail3_w095", 120),),
    ("inset_gds", 480): (("tail3_w095", 60), ("tail3_w095", 100)),
}
# Period, static input ramp center and read shift in ps, then the circuit variant.
LEAN_PVT = {
    "tt_w095": (520, 70, -50, "cut2"),
    "ff_w095": (330, 40, -40, "cut2"),
    "ss_w095": (2040, 120, -1320, "cut2"),
    "ss1800_w095": (1800, 120, -700, "cut2"),
    "ff330_tail3_w095": (330, 40, -20, "tail3_w095"),
    "ss1800_tail3_w095": (1800, 120, -600, "tail3_w095"),
}


def check_chain(deck, pins, clock=None, *, gasp=False, groups=None, split=False, output_levels=None,
                output_roots=None):
    """Follow the pulse-forming circuit at each level back to one clock."""
    inverters, shapers, sources, wires = {}, {}, [], {}
    cells, buffers, registers, receivers = [], {}, [], []
    links = []
    for line in deck.lower().splitlines()[1:]:
        fields = line.split()
        if not fields:
            continue
        if fields[0] == ".control":
            break
        device = fields[0][0]
        require(device in ".+*vcrx", f"unexpected device {fields[0]}")
        if device == "v":
            sources.append(fields[1])
            require(fields[2] == "0", f"floating source {fields[0]}")
        if device == "r":
            require(fields[2] not in wires, f"duplicate branch for {fields[2]}")
            wires[fields[2]] = fields[1]
        if device == "x" and "inv" in fields:
            require(fields[2] not in inverters, f"duplicate driver for {fields[2]}")
            inverters[fields[2]] = fields[1]
        if device == "x" and "surf_tap" in fields:
            require(not gasp, "unexpected clocked tap in GasP chain")
            require(fields[3] not in shapers, f"duplicate tap {fields[3]}")
            shapers[fields[3]] = fields[1:3]
        if device == "x" and fields[-1] in ("inject", "gasp", "drain"):
            require(gasp, "unexpected GasP stage")
            links.append(fields[1:])
            if fields[-1] == "gasp":
                shapers[fields[3]] = fields[1:3]
        if device == "x" and fields[-1] in ("clkdlybuf4s25_1", "clkbuf_4"):
            require(fields[-2] not in buffers, f"duplicate clock driver {fields[-2]}")
            buffers[fields[-2]] = fields[1]
        if device == "x" and fields[-1] == "dfxtp_1":
            registers.append((fields[1], fields[2], fields[-2]))
        if device == "x" and fields[-1] == "surf_rx":
            receivers.append(fields[1:-1])
        if device == "x" and fields[-1].startswith("fo="):
            fields.pop()
        if device == "x" and fields[-1] in ("surf_tx2", "surf_tx4"):
            # One static input and one timing leaf launch several independent pairs.
            count = int(fields[-1][-1])
            require(len(fields) == 5 + 2*count and fields[-2] == "vdd",
                    f"wrong transmitter width at {fields[0]}")
            for i in range(count):
                cells.append([*fields[:3], *fields[3+2*i:5+2*i], "vdd", "surf_tx"])
        elif device == "x" and fields[-1] in ("sbuf", "psbuf", "sxor", "sxor3", "sand", "smaj", "surf_tx"):
            cells.append(fields)

    root = pins["root"]
    inputs = [rail for pair in pins["inputs"] for rail in pair]
    expected_rx = []
    if "q" in pins:
        prefix = "ext" if clock else "d"
        if groups is None:
            groups = [[i] for i in range(len(pins["inputs"]))]
        inputs = ["clear"] + [f"{prefix}{i}" for i in range(len(groups))]
        expected_rx = [[*pair, "clear", q, "vdd"]
                       for pair, q in zip(pins["outputs"], pins["q"], strict=True)]
        tx = [[cell[1], *cell[3:-1]] for cell in cells if cell[-1] == "surf_tx"]
        require(tx == [[f"d{i}", *pins["inputs"][j], "vdd"] for i, group in enumerate(groups)
                       for j in group],
                "wrong transmitter hookup")
    require(receivers == expected_rx, "wrong receiver hookup")
    require(sorted(sources) == sorted([root, "vdd", *inputs]), "unexpected voltage source")
    expected = []
    if clock:
        for bank, d, q in (("launch", "ext", "d"), ("capture", "q", "out")):
            expected.extend((clk, f"{d}{i}", f"{q}{i}") for i, clk in enumerate(clock[bank]))
    require(sorted(registers) == sorted(expected), "wrong clock or register bank")
    if split:
        launch, capture = set(clock["launch"]), set(clock["capture"])
        require(len(launch) == len(capture) == 4 and not (launch & capture)
                and launch == set(clock["drivers"]), "wrong split register banks")
        require(all(buffers.get(k) == root for k in launch)
                and all(buffers.get(buffers.get(k)) == root for k in capture),
                "wrong split clock depth")
    spines = pins.get("spines", [pins["taps"]])
    require(sorted(shapers) == sorted(tap for row in spines for tap in row), "wrong pulse shapers")

    def path(node, origin):
        visited = []
        while node in inverters:
            require(node not in visited, f"inverter loop at {node}")
            visited.append(node)
            node = inverters[node]
        require(node == origin, f"timing path ends at {node} instead of {origin}")
        return visited[::-1]

    for index, row in enumerate(spines):
        if gasp:
            wire = f"b{index}_p"
            expected = [[root, wire+"0", "clear", "vdd", "inject"]]
            expected.extend([wire+str(i), wire+str(i+1), tap, "clear", "vdd", "gasp"]
                            for i, tap in enumerate(row))
            expected.append([wire+str(len(row)), "vdd", "drain"])
            require(links[:len(expected)] == expected, f"broken GasP spine {index}")
            del links[:len(expected)]
            continue
        origin = root
        if clock:
            origin = f"b{index}_src"
            source = buffers[buffers[origin]]
            require(source == clock["drivers"][index], f"wrong source for {origin}")
            if not split:
                require(source == root or buffers.get(buffers.get(source)) == root,
                        "clock tree lost its root")
        route = path(shapers[row[-1]][1], origin)
        for level, tap in enumerate(row):
            start, end = (path(node, origin) for node in shapers[tap])
            lengths = (3, 5) if level == 0 else (5,)
            require(start == route[:2*level] and len(start) == 2*level
                    and end == route[:len(end)] and len(end) - len(start) in lengths,
                    f"tap {tap} skips an inverter pair or uses a different timing chain")
    require(not links, "extra GasP stage")

    # The small adder takes rail pulses directly. On the full datapaths
    # the launch converters use the first timing level.
    levels = {} if "q" in pins else {tuple(pair): -1 for pair in pins["inputs"]}
    used, tx_roots = set(), {}
    outputs = set(map(tuple, pins["outputs"]))
    for fields in cells:
        fast, one, zero = fields[-5:-2]
        level = 0
        if fields[-1] != "surf_tx":
            args = fields[1:-5]
            stages = {levels[pair] for pair in zip(args[::2], args[1::2], strict=True)}
            require(len(stages) == 1, f"unaligned inputs at {fields[0]}")
            level = stages.pop() + 1
        require((one, zero) not in levels, f"duplicate data driver {fields[0]}")
        levels[one, zero] = level
        if "spines" in pins:
            for _ in range(2):
                require(fast in wires and wires[fast] in inverters, f"unbuffered timing leaf {fast}")
                fast = inverters[wires[fast]]
        require(any(row[level] == fast for row in spines), f"wrong tap on {fields[0]}")
        used.add(fast)
        if fields[-1] == "surf_tx":
            tx_roots[fields[2]] = fast
        if output_roots is not None and (one, zero) in outputs:
            output_roots[fields[-5]] = fast
    require(used == set(shapers), "unused timing tap")
    if output_levels is None:
        output_levels = [len(pins["taps"])-1] * len(pins["outputs"])
    require([levels[tuple(pair)] for pair in pins["outputs"]] == output_levels,
            "output bypasses its designated timing level")
    return tx_roots


def crossings(edges, key):
    signal = edges[key]
    rises, falls = signal["rise_ps"], signal["fall_ps"]
    require(len(rises) == len(falls), f"{key} has an unmatched crossing")
    return list(zip(rises, falls))


def check_model(data, model):
    """The top-level deck can be unchanged while an included cell has changed."""
    from surfing.tile.run import SURF

    keys = ("name", "source", "pins", "supply_v", "temperature_c", "step_ps",
            "assist", "balance_ff", "by_output")
    if "gasp/gasp.spice" not in model["libs"]:
        keys += ("sized", "tapered")
    require(all(data[k] == model[k] for k in keys), "different circuit or operating point")
    require(data["spine_wn_um"] == model["wn"], "different timing-chain sizing")
    require(data["variation"] == model.get("variation"), "wrong threshold shifts")
    for path in model["libs"]:
        source = SURF / path
        generated = model.get("cell_text", {}).get(source.name)
        payload = source.read_bytes() if generated is None else generated.encode()
        require(data["includes_sha256"][source.name] == sha256(payload).hexdigest(),
                f"stale {path}")


def bank(edges, pins):
    # SPICE lists the true rail first. The decoder indexes rails by logic value.
    return [[crossings(edges, zero), crossings(edges, one)] for one, zero in pins]


def transactions(data, inputs, outputs):
    """Keep the derived rows used by other tools tied to the actual crossings."""
    for label, bus in (("inputs", inputs), ("outputs", outputs)):
        streams = [sorted((r, f, v) for v, pulses in enumerate(pair) for r, f in pulses)
                   for pair in bus]
        for i, (row, events) in enumerate(zip(data[label], zip(*streams, strict=True), strict=True)):
            require(row["word"] == sum(v << j for j, (_, _, v) in enumerate(events))
                    and row["rise_ps"] == [r for r, _, _ in events]
                    and row["width_ps"] == [round(f-r, 3) for r, f, _ in events],
                    f"{label} launch {i} disagrees with crossings")


def check_levels(data, corner, root):
    """Match the saved representative leaf at each level to its full-tree envelope."""
    clock, source = data["timing"], data["source"]
    require(clock["corner"] == corner and clock["period_ps"] == source["period_ps"],
            "different timing corner or period")
    levels, supply = data["levels"], data["supply_v"]
    for j, (stage, leaves) in enumerate(zip(levels, data["pins"]["leaves"], strict=True)):
        require(stage["level"] == j and stage["count"] == len(leaves)
                and stage["max_inactive_v"] < supply/2 and stage["min_low_gap_ps"] > 0
                and min(stage["min_fast_peak_v"], stage["min_data_peak_v"]) >= .9*supply,
                f"level {j} has missing pins, a runt pulse or no spacer")
    for i, (pulse, (t, _)) in enumerate(zip(clock["pulses"], root, strict=True)):
        for stage, rise, width in zip(levels[1:], pulse["rise_ps"], pulse["width_ps"], strict=True):
            a, b = stage["fast_delay_ps"]
            lo, hi = stage["fast_width_ps"]
            require(a <= round(rise - t, 3) <= b and lo <= width <= hi,
                    f"leaf outside measured range on launch {i} level {stage['level']}")


def overlap(data, root, *, before_result=True, net=None, physical=None):
    """Check an old-wave pulse that spans all input rises of the next wave."""
    import graph
    from surfing.tile.measure import expected

    if net is None:
        net = graph.build(data["name"])
    launches = [row["rise_ps"] for row in data["inputs"]]
    if physical is not None:
        rises = [sorted(r for rail in pair for r, _ in rail) for pair in physical]
        launches = list(zip(*rises, strict=True))
    by_id = {gate["id"]: gate["level"] for gate in net["nodes"]}
    pending = 0
    for i, (launch, item) in enumerate(zip(launches[1:], data["overlap"], strict=True)):
        lo, hi = min(launch), max(launch)
        lead = round(min(data["outputs"][i]["rise_ps"]) - hi, 3)
        last = round(max(data["outputs"][i]["rise_ps"]) - hi, 3)
        pending += last > 0
        require(item["new_launch"] == i+1 and item["input_span_ps"] == [lo, hi]
                and item["before_first_old_output_ps"] == lead
                and (lead > 0 if before_result else lead < 0 and item["before_last_old_output_ps"] == last)
                and 0 < item["old_gates_high"] <= len(by_id), f"missing overlap on launch {i+1}")
        old = item["witness"]
        node = int(old["pin"][1:])
        value = expected(net, data["source"]["words"][i])[node]
        t, u = old["rise_ps"], old["fall_ps"]
        if old["pin"] in data["edges"]:
            require((t, u) in crossings(data["edges"], old["pin"]),
                    f"invalid overlap witness on launch {i+1}")
        stage = data["levels"][by_id[node]]
        earliest, latest = stage["data_delay_ps"]
        narrow, wide = stage["data_width_ps"]
        require(old["pin"] == ("t" if value else "n") + str(node)
                and t < lo <= hi < u and earliest <= round(t-root[i][0], 3) <= latest
                and narrow <= round(u-t, 3) <= wide, f"invalid overlap witness on launch {i+1}")
    return pending


def receivers(data, outputs, root, guard=0, *, capture=(2, 0)):
    """A cleared storage bit changes exactly when its pulsed value changes."""
    edges, source, pins = data["edges"], data["source"], data["pins"]["q"]
    cycles, shift = capture
    samples = [r + cycles*source["period_ps"] + shift for r, _ in root]
    require(samples[-1]+guard < source["stop_ps"], "trace ends before final read")
    if data["name"] != "add2":
        for i, (sample, word, q) in enumerate(zip(samples, source["words"], data["q"], strict=True)):
            lo, hi = q["stable_ps"]
            require(q["time_ps"] == sample and q["word"] == result(data["name"], word)
                    and 0 <= lo < sample < hi <= source["stop_ps"], f"invalid Q sample for launch {i}")
    for bit, (key, rails) in enumerate(zip(pins, outputs, strict=True)):
        events = sorted((rise, value) for value, pulses in enumerate(rails) for rise, _ in pulses)
        history = {1: iter(edges[key]["rise_ps"]), 0: iter(edges[key]["fall_ps"])}
        previous = 0
        for i, (start, value) in enumerate(events):
            if value != previous:
                t = next(history[value], None)
                require(finite(t) and start < t < samples[i]-guard
                        and (i == 0 or t > samples[i-1]+guard),
                        f"Q bit {bit} launch {i} missed {value}")
            previous = value
        require(not any(list(seq) for seq in history.values()), f"Q bit {bit} extra edge")


def failed_read(data, samples, trial):
    """Recover settled bits from Q edges. The 10–90% uncertainty mask needs analog samples."""
    pins = data["pins"]["q"]
    first = None
    wrong = unsettled = 0
    records = zip(samples, data["source"]["words"], trial["samples"], strict=True)
    for i, (time, word, row) in enumerate(records):
        want = result("tile", word)
        actual = 0
        for bit, pin in enumerate(pins):
            trace = data["edges"][pin]
            value = sum(t < time for t in trace["rise_ps"]) - sum(t < time for t in trace["fall_ps"])
            require(value in (0, 1), f"Q bit {bit} invalid at control read {i}")
            actual |= value << bit
        uncertain = row["unsettled_mask"]
        stable = any(q["stable_ps"][0] < time < q["stable_ps"][1] for q in data["q"])
        require(type(uncertain) is int and 0 <= uncertain < 1 << len(pins) and not (stable and uncertain)
                and row["time_ps"] == time and row["expected"] == want
                and row["high_mask"] == (actual & ~uncertain)
                and row["wrong_mask"] == ((actual ^ want) & ~uncertain),
                f"wrong control masks at launch {i}")
        wrong += row["wrong_mask"].bit_count()
        unsettled += uncertain.bit_count()
        bad = row["wrong_mask"] | uncertain
        if bad and first is None:
            pin = pins[(bad & -bad).bit_length()-1]
            first = dict(kind="storage", reason=f"{pin} wrong at read {i}, {time} ps", nodes=[pin])
    require(first and trial["failure"] == first, "wrong failed read witness")
    return dict(wrong_bits=wrong, unsettled_bits=unsettled)


def read_trials(data, outputs, root, capture):
    """Check each alternative read on the same transient, including the early control."""
    period = data["source"]["period_ps"]
    required = [(2, 0)]
    if data["variant"] == "fused" and period == 480:
        required.append((2, 240))
    if capture != (2, 0):
        required.append((3, 0))
    if period == 480 and capture[1]:
        required.append((3, 120))
    if capture[1]:
        required.append((3, period//2))
    if capture == (4, 0):
        required.extend([(3, period//2), capture])
    trials = data["read_trials"]
    require([(t["cycles"], t["shift_ps"]) for t in trials] == required,
            "missing or changed read schedule")
    checks = []
    for point, trial in zip(required, trials, strict=True):
        cycles, shift = point
        samples = [r + cycles*period + shift for r, _ in root]
        require(samples[-1] < data["source"]["stop_ps"], "control outside transient")
        row = dict(cycles=cycles, shift_ps=shift, passed=trial["passed"])
        if trial["passed"] is True:
            require((point != (2, 0) or point == capture) and "failure" not in trial
                    and "samples" not in trial, "unexpected passing control")
            if point == capture:
                require("q" not in trial, "duplicate selected read")
            else:
                receivers(data | {"q": trial["q"]}, outputs, root, capture=point)
                require([q["stable_ps"] for q in trial["q"]] == [q["stable_ps"] for q in data["q"]],
                        "inconsistent stable windows on the same transient")
        else:
            require(trial["passed"] is False and point != capture and "q" not in trial,
                    "selected read failed")
            row.update(failed_read(data, samples, trial))
        checks.append(row)
    return checks


def corner_reads(data, outputs, root, capture):
    """Check both unshifted control reads against the trimmed circuit's stored bits."""
    pins = data["pins"]
    groups = {"root": 1, "taps": sum(map(len, pins["spines"])), "leaves": sum(map(len, pins["leaves"]))}
    for name, size in groups.items():
        clocks = data["clock_windows"][name]
        require(clocks["pulses"] == size*len(root) and clocks["low_10_ps"][0] > 0
                and not clocks.get("runts") and not clocks.get("pins_with_runt"),
                f"incomplete or weak {name} clock pulses")
    period = data["source"]["period_ps"]
    selected = capture[0]*period + capture[1]
    before, after = data["guard_ps"]
    require(data["common_read_ps"] == [round(selected-before, 3), round(selected+after, 3)],
            "incorrect common read window")
    for cycles, trial in zip((2, 3), data["control_reads"], strict=True):
        require((trial["cycles"], trial["shift_ps"]) == (cycles, 0), "changed unshifted read")
        if trial["passed"] is True:
            other = data | {"q": trial["q"]}
            receivers(other, outputs, root, capture=(cycles, 0))
            margins = list(read_guards(other).values())
            require(trial["guard_ps"] == margins and trial["guarded"] is (min(margins) >= 20)
                    and [q["stable_ps"] for q in other["q"]] == [q["stable_ps"] for q in data["q"]],
                    "inconsistent alternate read window")
        else:
            require(trial["passed"] is False and trial["guarded"] is False, "failed read marked safe")
            failed_read(data, [r+cycles*period for r, _ in root], trial)


def resized_spine(old, prior, data, model):
    """The two decks may differ only in spine widths after the first two pairs."""
    check_model(old, prior)
    keys = ("source", "pins", "temperature_c", "supply_v", "step_ps", "includes_sha256")
    require(all(old[k] == data[k] for k in keys) and old["edges"]["clk"] == data["edges"]["clk"]
            and old["deck_sha256"] == sha256(prior["deck"].encode()).hexdigest()
            and old["samples_sha256"] != data["samples_sha256"],
            f"unmatched {prior['corner'].upper()} repair")
    changed = set()
    for a, b in zip(prior["deck"].splitlines(), model["deck"].splitlines(), strict=True):
        if a != b:
            require(a.endswith(" vdd inv wn=0.8") and b == a.removesuffix("0.8")+"1.15",
                    f"unexpected circuit change on {a.split()[0]}")
            changed.add(a.split()[0])
    require(changed == {f"Xb0_{key}" for j in range(2, 18) for key in (f"neg{j}", f"clk{j+1}")},
            "repair must resize the 32 later spine inverters")


def matched_repair(data, model):
    from surfing.tile.run import HERE, variant

    old = json.loads((HERE / "dot4_ff.json").read_bytes())
    prior = variant("dot4", "v1", corner="ff")
    resized_spine(old, prior, data, model)
    pins = old["pins"]["outputs"][8]
    require(old["failure"]["nodes"] == pins == ["t474", "n474"], "wrong FF repair target")
    words = [q["word"] for q in data["q"]]
    require([a ^ b for a, b in zip(words, old["failure"]["stored_words"], strict=True)]
            == [0, 256, 0, 256], "different FF failure pattern")
    peaks = [v for pin in pins for v in data["edges"][pin]["peak_v"]]
    before = xor_inputs(old, prior["graph"])
    after = xor_inputs(data, model["graph"])
    require(old["failure"]["input_overlap_ps"] == before, "wrong FF input overlap")
    return dict(q_words=words, min_peak_v=min(peaks), min_overlap_ps=min(after),
                v1_input_overlap_ps=before, input_overlap_ps=after)


def retimed_repair(data, model):
    """Compare the faster launch schedule to the same circuit at 700 ps."""
    from surfing.tile.run import HERE, variant

    old = json.loads((HERE / "repair/dot4_ff.json").read_bytes())
    prior = variant("dot4", "repair", corner="ff")
    check_model(old, prior)
    keys = ("pins", "temperature_c", "supply_v", "step_ps", "includes_sha256")
    require(all(old[k] == data[k] for k in keys) and old["source"]["words"] == data["source"]["words"]
            and old["deck_sha256"] == sha256(prior["deck"].encode()).hexdigest()
            and old["samples_sha256"] != data["samples_sha256"], "changed circuit at 600 ps")
    # Join SPICE continuation lines before identifying the changed source.
    previous, current = (d["deck"].replace("\n+ ", " ").splitlines() for d in (prior, model))
    for a, b in zip(previous, current, strict=True):
        if a != b:
            require(a.split()[0] == b.split()[0] and a.startswith(("Vclk ", "Vd", "tran ")),
                    f"unexpected change at 600 ps on {a.split()[0]}")
    words = [q["word"] for q in data["q"]]
    require(words == [q["word"] for q in old["q"]], "different stored results at 600 ps")
    first, last = [], []
    for i, row in enumerate(data["inputs"][1:]):
        complete = max(row["rise_ps"])
        previous = data["outputs"][i]["rise_ps"]
        first.append(round(min(previous) - complete, 3))
        last.append(round(max(previous) - complete, 3))
        require(data["overlap"][i]["before_last_old_output_ps"] == last[-1],
                "wrong final output lead at 600 ps")
    return dict(q_words=words, input_overlap_ps=xor_inputs(data, model["graph"]),
                before_first_output_ps=first, before_last_output_ps=last,
                prior_input_overlap_ps=xor_inputs(old, prior["graph"]))


def xor_inputs(data, graph, missing=(1, 3)):
    """Measure both input pulses to XOR 474 against stage 14 of the same launch."""
    from surfing.tile.measure import expected

    edges, source = data["edges"], data["source"]
    period, stop = source["period_ps"], source["stop_ps"]
    words = source["words"]
    gate, = [node for node in graph["nodes"] if node["id"] == graph["outputs"][8]]
    require(gate["op"] == "sxor" and gate["args"] == [464, 466], "changed XOR 474 wiring")
    leaf = crossings(edges, "f474")
    train("f474", leaf, stop, len(words))
    pairs = [["t464", "n464"], ["t466", "n466"]]
    args = decode("XOR 474", bank(edges, pairs), 2, edges["b0_14"]["rise_ps"], period, stop)
    for i, (item, word, (fast, _)) in enumerate(zip(args, words, leaf, strict=True)):
        truth = expected(graph, word)
        require(item.value == truth[464] + 2*truth[466]
                and (item.value.bit_count() & 1) == (result("dot4", word) >> 8 & 1)
                and 0 < fast - edges["b0_15"]["rise_ps"][i] < period/2,
                f"wrong XOR 474 inputs or timing at launch {i}")
        outputs = [(p, r) for p in ("t474", "n474") for r in edges[p]["rise_ps"]
                   if abs(r-fast) < period/2]
        if "failure" in data and i in missing:
            require(not outputs, f"expected missing XOR 474 pulse at launch {i}")
        else:
            want = "t474" if truth[474] else "n474"
            require(len(outputs) == 1 and outputs[0][0] == want and outputs[0][1] > item.last_rise,
                    f"wrong XOR 474 firing at launch {i}")
    return [round(item.first_fall-item.last_rise, 3) for item in args]


def adder(data, corner, linked, ports, *, extracted=False, eight=False):
    """Regenerate the actual top-level circuit, including every relay stage."""
    from surfing.arithmetic import add2

    if extracted:
        from surfing.macro.run import settings
        args = settings(corner, eight=eight)
    else:
        trial = corner + ("_ports" if ports else "_links" if linked else "_add2")
        args = next(row for row in add2.trials() if row["name"] == trial)
    require(data["deck_args"] == args, "wrong adder experiment")
    links = args.get("links", 0)
    deck, stop = add2.deck(**args)
    source = dict(rise_ps=500, data_rise_ps=None if ports else 500+args["delay"], period_ps=args["period"],
                  stop_ps=stop, words=add2.WORDS)
    stages = add2.stages(links)
    pins = dict(inputs=list(map(add2.rails, add2.INPUTS)), outputs=list(map(add2.rails, add2.OUTPUTS)),
                root="clk", taps=[f"f{i}" for i in range(len(stages)+int(ports))])
    if ports:
        pins["q"] = ["q0", "q1", "q2"]
    target = {pins["root"], *pins["taps"], *(node for pair in pins["inputs"] for node in pair)}
    target.update(pins.get("q", []))
    target.update(node for stage in stages for g in stage for node in add2.rails(g[0]))
    if not extracted:
        require(data["edges"].keys() == target, "wrong adder trace signals")
    expected = [add2.expected(word, links) for word in add2.WORDS]
    spans = []
    for tap, gates in zip(pins["taps"][int(ports):], stages, strict=True):
        stage = bank(data["edges"], [add2.rails(g[0]) for g in gates])
        values = decode(tap + " stage", stage, len(gates),
                        data["edges"][tap]["rise_ps"], args["period"], stop)
        spans.append(values)
        for i, (value, truth) in enumerate(zip(values, expected, strict=True)):
            require(value.value == sum(truth[g[0]] << j for j, g in enumerate(gates)),
                    f"wrong internal rail at {tap} launch {i}")
    for bit, pair in enumerate(pins["inputs"]):
        for value, rail in enumerate(reversed(pair)):
            ids = [i for i, word in enumerate(add2.WORDS) if (word >> bit & 1) == value]
            pulses = crossings(data["edges"], rail)
            if ports:
                timing = data["edges"]["f0"]["rise_ps"]
                require(all(timing[i] < t for i, (t, _) in zip(ids, pulses, strict=True)),
                        f"{rail} precedes transmitter pulse")
            else:
                times = [source["data_rise_ps"] + i*args["period"] for i in ids]
                require(pulses == [(t, t+args["width"]) for t in times],
                        f"{rail} does not follow launch schedule")
    # Simultaneously observe all four first-stage pulses of launch i+1 and
    # all three final sums of launch i. A held receiver output cannot qualify.
    overlap_ps = min(min(a.first_fall, b.first_fall) - max(a.last_rise, b.last_rise)
                     for a, b in zip(spans[0][1:], spans[-1][:-1], strict=True))
    require(not links or overlap_ps > 0, "no overlap between first and final adder stages")
    return dict(pins=pins, source=source, deck=deck, links=links, overlap_ps=overlap_ps)


def directed_fanout(nominal):
    """Only the 64 static input sources can differ from the six-word 400 ps run."""
    from surfing.native import words
    from surfing.optimized.stress import circuit

    model = circuit()
    stream = words(nominal["graph"], max(DIRECTED_INDICES)+1, 0xd1b54a32d192ed03)
    selected = [stream[i] for i in DIRECTED_INDICES]
    source = nominal["source"] | {"words": selected}
    require(model["source"] == source and model["graph"] == nominal["graph"]
            and sum((a ^ b).bit_count() for a, b in zip(selected, selected[1:])) == 195,
            "different directed launch history")
    drivers = {}
    for bit in range(64):
        voltage = 0.0
        points = ["0 0.0"]
        for i, packed in enumerate(selected):
            value = ((packed >> bit) & 1)*nominal["supply_v"]
            if value != voltage:
                t = source["rise_ps"] + i*source["period_ps"] + 70
                points.append(f"{t-15}p {voltage} {t+15}p {value}")
                voltage = value
        drivers[f"Vd{bit}"] = f"Vd{bit} d{bit} 0 PWL({' '.join(points)})"
    for before, after in zip(nominal["deck"].splitlines(), model["deck"].splitlines(), strict=True):
        key = before.partition(" ")[0]
        require(after == drivers.pop(key, before), f"unexpected directed deck change at {key}")
    require(not drivers, "missing directed data sources")
    return model


def fanout_model(corner, period_ps, rev="fanout", *, pvt=None, lean_case=None):
    """Check the TX4 copies against their logical operand before decoding any edge."""
    from surfing.optimized.run import circuit

    widths = {("tt", 850): .95, ("tt", 800): 1.15, ("ff", 550): 1.15, ("ss", 2450): 1.15}
    if rev in LEAN:
        from surfing.lean import connected
        if pvt is not None:
            require(rev == "inset_gds" and pvt in LEAN_PVT and pvt[:2] == corner,
                    "unknown lean corner experiment")
            period, offset, shift, kind = LEAN_PVT[pvt]
            require(period_ps == period, "unknown lean tile period")
        else:
            require(corner == "tt" and (rev, period_ps) in LEAN_TT,
                    "unknown lean tile experiment")
            choices = LEAN_TT[rev, period_ps]
            kind, shift = choices[0] if lean_case is None else lean_case
            require((kind, shift) in choices, "wrong lean capture path")
            offset = 70
        model = connected.circuit(kind, period_ps, corner)
        if rev != "primary":
            model = connected.design.drive(model, offset)
        if pvt is not None and kind == "cut2":
            from surfing.trim.chain import apply_trim
            model = apply_trim(model, "w0.95")
        model["cell_text"] = connected.files(model, rev)
        model["read"] = (3, shift)
        model["lean_kind"] = kind
    elif rev in ("pruned_psbuf", "cut2_psbuf"):
        from surfing.compact.design import circuit as compact
        require((corner, period_ps) == ("tt", 480), "unknown pruned relay experiment")
        model = compact(rev, period_ps)
        relays = 292 if rev == "pruned_psbuf" else 232
        require(model["deck"].count(" vdd psbuf\n") == relays, "wrong number of physical relays")
    elif rev == "fused":
        require((corner, period_ps) in FUSED_READS, "unknown fused experiment")
        model = circuit("tile", rev, corner, period=period_ps, wn=1.15, taper=True, keeper=True)
    elif rev == DIRECTED_FANOUT:
        model = directed_fanout(fanout_model(corner, period_ps, "fanout_d70"))
    elif rev in SHIFTED_FANOUT:
        from surfing.compact.design import drive
        period, phase = SHIFTED_FANOUT[rev]
        require((corner, period_ps) == ("tt", period), "unknown shifted transmitter experiment")
        model = drive(circuit("tile", "fanout", corner, period=period_ps, wn=1.15, taper=True), phase)
    else:
        width = 1.15 if (corner, period_ps) in FANOUT_READS else widths.get((corner, period_ps))
        require(width is not None, "unknown shared-transmitter experiment")
        model = circuit("tile", rev, corner, period=period_ps, wn=width, taper=True)
    expected = [[4*i+j for j in range(4)] for i in range(64)]
    require(model["groups"] == expected and model["graph"]["input_bits"] == [i//4 for i in range(256)]
            and model["pins"]["leaves"][0] == [f"f{group[0]}" for group in expected],
            "wrong shared-transmitter grouping")
    return model


def leaf_anchors(data, roots, groups, key):
    """Follow each measured leaf back to its physical timing tap."""
    records = data[key]
    source = data["source"]
    require(records.keys() == roots.keys() == {f"f{g[0]}" for g in groups},
            f"missing {key} timing leaves")
    anchors = []
    for group in groups:
        key = f"f{group[0]}"
        leaf = crossings(records, key)
        tap = crossings(data["edges"], roots[key])
        spine([leaf], len(source["words"]), source["period_ps"], source["stop_ps"], tap)
        peaks = records[key]["peak_v"]
        require(len(peaks) == len(leaf) and min(peaks) >= .9*data["supply_v"], f"{key} runt leaf")
        anchors.extend([records[key]["rise_ps"]] * len(group))
    return anchors


def transmitter_anchors(data, tx_roots, groups):
    return leaf_anchors(data, tx_roots, groups, "tx_timing")


def verify_spice(data, name, corner, linked=False, *, ports=False, rev="v1", period_ps=None,
                 pvt=None, lean_case=None):
    if "failure" in data:
        raise ValueError(f"failed transistor run: {data['failure'].get('reason', 'rejected')}")
    directed = (name, corner, rev) == ("dot4", "tt", "witness_repair")
    resized = (name, corner, rev) == ("dot4", "ff", "repair")
    lean = rev in LEAN
    partial = pvt == "ss_w095"
    fused = rev in ("fused", "pruned_psbuf", "cut2_psbuf")
    shifted = rev in SHIFTED_FANOUT or rev == DIRECTED_FANOUT
    fanout = name == "tile" and (rev == "fanout" or fused or lean or shifted)
    require(period_ps is None or fanout or resized and period_ps == 600, "unknown period override")
    repair = resized and period_ps is None
    tapered_ff = (name, corner, rev) == ("dot4", "ff", "tapered")
    if name == "add2":
        model = adder(data, corner, linked, ports)
    elif fanout:
        from surfing.optimized.run import graph_hash
        model = fanout_model(corner, period_ps, rev, pvt=pvt, lean_case=lean_case)
        if rev == DIRECTED_FANOUT:
            require(data.get("directed_indices") == list(DIRECTED_INDICES), "wrong directed indices")
        else:
            require("directed_indices" not in data, "directed trace in nominal experiment")
        check_model(data, model)
        require(data["graph_sha256"] == graph_hash(model["graph"]), "different fanout graph")
        if lean:
            from surfing.lean import connected
            require(data["variant"] == model["lean_kind"]
                    and data["passed"] is True and data["profile"] == rev
                    and data["settings"] == connected.family.PROFILES[rev]
                    and data["inventory"] == connected.inventory(model["deck"])
                    and data["data_offset_ps"] == model.get("data_offset_ps") and "q_thresholds" in data
                    and (data["read_cycles"], data["read_shift_ps"]) == model["read"],
                    "different lean tile experiment")
        else:
            require(data["variant"] == ("fused" if fused else "fanout") and data["taper"],
                    "different fanout graph")
            if not fused:
                require(data.get("data_offset_ps") == model.get("data_offset_ps"),
                        "wrong fanout data phase")
        if fused:
            require(data["design_kind"] == rev and data["keeper"] and "q_thresholds" in data,
                    "wrong fused physical design")
    elif directed:
        from surfing.tile.witness import circuit
        model = circuit(name, corner, repair=True)
        check_model(data, model)
    elif rev == "gasp":
        from surfing.gasp.dot import design
        model = design(name)
        check_model(data, model)
    elif (name, corner, rev) == ("tile", "tt", "grouped_split"):
        from surfing.tile.run import variant
        from surfing.tile.shifts import perturb
        model = perturb(variant("tile", "grouped"), 25, 0, split=True, arith_only=True)
        require(model["variation"]["count"] == 8480, "wrong number of split threshold shifts")
        check_model(data, model)
    else:
        from surfing.tile.run import variant
        model = variant(name, rev, corner=corner, period=period_ps)
        check_model(data, model)
    pins, source = model["pins"], model["source"]
    require(data["name"] == name and data["source"] == source and data["pins"] == pins,
            "launch schedule or monitored pins differ from the generated circuit")
    require(data["deck_sha256"] == sha256(model["deck"].encode()).hexdigest(), "stale deck")
    output_levels = None
    if (lean and rev != "primary") or rev == "cut2_psbuf":
        net = model["graph"]
        levels = {node["id"]: node["level"] for node in net["nodes"]}
        output_levels = [levels[pin] for pin in net["outputs"]]
        tail3 = model.get("lean_kind", "").startswith("tail3")
        counts = (16, 12, 12) if tail3 else (28, 4, 8)
        require(sorted(output_levels) == [j for j, n in enumerate(counts, 9) for _ in range(n)],
                "wrong shortened output stages")
    output_roots = {}
    tx_roots = check_chain(model["deck"], pins, gasp=rev == "gasp", groups=model.get("groups"),
                           output_levels=output_levels, output_roots=output_roots)
    edges = data["edges"]
    count = len(source["words"])
    period, stop = source["period_ps"], source["stop_ps"]
    root = crossings(edges, pins["root"])
    for i, (rise, fall) in enumerate(root):
        t = source["rise_ps"] + i*period
        require(abs(rise-t) < .001 and abs(fall-t-model.get("high_ps", period/2)) < .001,
                f"root pulse {i} off schedule")
    for row in pins.get("spines", [])[1:]:
        spine([crossings(edges, key) for key in row], count, period, stop, root)
    inputs = bank(edges, pins["inputs"])
    outputs = bank(edges, pins["outputs"])
    taps = [crossings(edges, key) for key in pins["taps"]]
    anchors = output_anchors = None
    if fanout and (fused or lean or shifted or period in (450, 460)):
        anchors = transmitter_anchors(data, tx_roots, model["groups"])
    if output_levels:
        groups = [[pin] for pin in model["graph"]["outputs"]]
        output_anchors = leaf_anchors(data, output_roots, groups, "output_timing")
    summary = check(name, "spice", corner, period, stop, source["words"], inputs, outputs, taps,
                    root=root, links=model.get("links", 0),
                    input_bits=model.get("graph", {}).get("input_bits"), input_anchors=anchors,
                    require_two=False if repair or tapered_ff or partial else None,
                    output_anchors=output_anchors)
    if output_levels:
        # Per-bit SR receivers can capture different weights at different levels.
        # Their two rails must still reset before that bit's next pulse.
        streams = [sorted(zero + one) for zero, one in outputs]
        summary["min_pair_spacer_ps"] = min(b[0]-a[1] for stream in streams
                                            for a, b in zip(stream, stream[1:]))
        summary["common_spacer"] = summary["min_spacer_ps"] > 0
    if model.get("links"):
        summary["min_stage_overlap_ps"] = model["overlap_ps"]
    if ports:
        receivers(data, outputs, root, guard=20)
        summary["ports"] = True
    elif "q" in pins:
        summary["revision"] = rev
        signals = {pins["root"], *pins["q"], *(tap for row in pins["spines"] for tap in row)}
        if resized or directed:
            signals.update(["t464", "n464", "t466", "n466", "f474"])
        signals.update(key for pair in pins["inputs"] + pins["outputs"] for key in pair)
        require(edges.keys() == signals, "wrong connected trace signals")
        for key in signals.difference(pins["q"]):
            record = edges[key]
            require(len(record["peak_v"]) == len(record["rise_ps"])
                    and all(v >= .9*data["supply_v"] for v in record["peak_v"]), f"{key} runt pulse")
        check_levels(data, corner, root)
        # Derived transactions contain the first pair of each TX. Wave timing
        # and occupancy use all pairs, including the other three copies.
        primary = [inputs[group[0]] for group in model["groups"]]
        transactions(data, primary, outputs)
        pending = overlap(data, root, before_result=not (repair or tapered_ff or partial),
                          net=model["graph"], physical=inputs)
        capture, controls = (2, 0), False
        if fanout:
            summary.update(tx_pairs=len(inputs), launch_bits=len(primary),
                           min_lead_ps=min(row["before_first_old_output_ps"] for row in data["overlap"]))
        if fanout and not lean:
            schedule = FUSED_READS if fused else FANOUT_READS
            if rev in ("fanout_d70", DIRECTED_FANOUT):
                schedule = {("tt", 400): (4, 0)}
            capture = schedule.get((corner, period), capture)
            controls = (corner, period) in schedule
            declared = (data.get("capture_cycles", None if controls else 2),
                        data.get("capture_shift_ps", None if controls else 0))
            require(declared == capture and ("read_trials" in data) == controls, "wrong fanout read schedule")
        if lean:
            capture = model["read"]
            summary.update(capture_cycles=capture[0], capture_shift_ps=capture[1])
            if rev == "inset_gds":
                kind = model["lean_kind"]
                summary["variant"] = kind.removesuffix("_w095").removesuffix("_h240")
                if pvt or kind.endswith("_w095"):
                    summary["trim"] = "w095"
                if kind.endswith("_h240"):
                    summary["high_ps"] = model["high_ps"]
            if pvt:
                require(data["all_inputs_before_first_output"] is (not partial),
                        "incorrect first-output overlap")
            if partial:
                require(pending == count-1 and summary["peak_inflight"] == 1,
                        "expected inputs between the first and last result bits")
                summary["launches_before_final_output"] = pending
        receivers(data, outputs, root, guard=20 if lean else 0, capture=capture)
        if pvt:
            corner_reads(data, outputs, root, capture)
        if lean or fused or shifted or (fanout and period in (450, 460)):
            older_words(data, model["graph"])
        if lean or fused or shifted:
            margins = read_guards(data)
            summary["guards"] = launch_guards(data, model) | margins
            if shifted:
                require(min(summary["guards"].values()) > 0, "shifted waveform misses a guard")
                require(summary["peak_inflight"] == 3 and
                        all(row["older"][0]["before_first_old_output_ps"] > 0
                            and row["older"][0]["old_arithmetic_high"] > 0 for row in data["three_words"]),
                        "shifted waveform lost three-way overlap")
            if lean:
                data_gaps(data, model)
                require(min(margins.values()) >= 20 and data["guard_ps"] == list(margins.values()),
                        "wrong lean receiver guard")
                passed = summary["guards"]["tx_10pct_ps"] > 0
                require(data["accepted"] is passed and data["launch_guard_passed"] is passed,
                        "wrong lean launch guard")
                summary.update(accepted=passed, launch_guard_passed=passed)
        if controls:
            summary.update(capture_cycles=capture[0], capture_shift_ps=capture[1],
                           read_trials=read_trials(data, outputs, root, capture))
        if rev == DIRECTED_FANOUT:
            require(not any(row["passed"] for row in summary["read_trials"][:-1]),
                    "expected the three earlier directed reads to fail")
            summary["directed_indices"] = list(DIRECTED_INDICES)
        if repair:
            require(pending == 0, "FF repair must finish all sums before the next input")
            summary["repair"] = matched_repair(data, model)
        elif resized:
            summary["retimed"] = retimed_repair(data, model)
        if tapered_ff:
            require(pending == 4, "expected four launches during partial FF results")
            summary["launches_before_final_output"] = pending
    return summary
