"""Recheck failed lean cells separately from accepted arithmetic runs."""

from hashlib import sha256

from .decode import decode, require, result, spine
from .guards import launch_guards, read_guards
from .spice import bank, check_chain, check_model, crossings, transmitter_anchors


def same_transient(data, nominal):
    """A shifted read must use the original physical pulses and receiver voltages."""
    keys = ("samples_sha256", "deck_sha256", "includes_sha256", "graph_sha256",
            "source", "pins", "edges", "tx_timing", "tx_low", "output_timing",
            "q_thresholds", "data_gaps", "input_margins", "read_cycles")
    require(nominal["read_shift_ps"] == 0 and all(data[k] == nominal[k] for k in keys),
            "shifted read uses a different transient")


def diagnostic_reads(data, model, errors, shift):
    """Recover the unsettled and wrong bit positions at each failed read."""
    source = model["source"]
    period = source["period_ps"]
    reads = data["diagnostic"]["reads"]
    first_bad = None
    for i, (word, read) in enumerate(zip(source["words"], reads, strict=True)):
        t = source["rise_ps"] + (i+3)*period + shift
        expected = result(model["name"], word)
        unknown, wrong = [], []
        for bit, pin in enumerate(model["pins"]["q"]):
            low, high = data["q_thresholds"][pin]["10"], data["q_thresholds"][pin]["90"]
            states = []
            for trace in (low, data["edges"][pin], high):
                state = sum(a < t for a in trace["rise_ps"]) - sum(a < t for a in trace["fall_ps"])
                states.append(state)
            require(1 >= states[0] >= states[1] >= states[2] >= 0,
                    f"inconsistent diagnostic voltages at {pin} launch {i}")
            if states[0] != states[2]:
                unknown.append(bit)
            elif states[0] != expected >> bit & 1:
                wrong.append(bit)
            if first_bad is None and (unknown or wrong):
                first_bad = pin
        require((unknown, wrong) == errors.get(i, ([], [])), f"wrong diagnostic bits at launch {i}")
        measured = None if unknown else expected ^ sum(1 << bit for bit in wrong)
        require(read == dict(launch=i, time_ps=t, expected=expected, measured=measured),
                f"changed diagnostic read {i}")
    return first_bad


def weak_leaf(data, model, leaf, peak):
    signal = data["edges"][leaf]
    require(data["failure"]["kind"] == "pulse" and data["failure"]["nodes"] == [leaf]
            and any(leaf in row for row in model["pins"]["leaves"])
            and len(crossings(data["edges"], leaf)) == len(signal["peak_v"]) == 6
            and min(signal["peak_v"]) == peak < .9*model["supply_v"], "wrong weak leaf witness")
    gaps = data["data_gaps"]
    if leaf == "f512":
        stats = data["clock_windows"]["leaves"]
        require((stats["runts"], stats["pins_with_runt"]) == (660, 248)
                and stats["pulses"] == 6*sum(map(len, model["pins"]["leaves"])),
                "wrong FF clock pulse totals")
        require(not gaps["wrong_sequences"], "unexpected FF parity failure")
    elif leaf == "f520":
        lost = {a: len(crossings(data["edges"], a)) + len(crossings(data["edges"], b))
                for a, b in model["pins"]["outputs"]}
        require({key: n for key, n in lost.items() if n != 6} ==
                {f"t{gate}": 5 for gate in (1201, 1205, 1209, 1213, 1217)}
                and gaps["wrong_sequences"] == {"sxor3": 5}, "wrong lost parity pulses")


def rejection(data, kind, profile, period, offset, *, gate=None, misses=None, residual=None,
              q_guards=None, errors=None, corner="tt", shift=0, runt=None):
    from surfing.lean import connected
    from surfing.optimized.run import graph_hash

    model = connected.circuit(kind, period, corner)
    if offset is not None:
        model = connected.design.drive(model, offset)
    model["cell_text"] = connected.files(model, profile)
    check_model(data, model)
    graph, pins = model["graph"], model["pins"]
    require(data["deck_sha256"] == sha256(model["deck"].encode()).hexdigest()
            and data["graph_sha256"] == graph_hash(graph) and data["variant"] == kind
            and data["profile"] == profile and data["settings"] == connected.family.PROFILES[profile]
            and data["data_offset_ps"] == offset and data["read_cycles"] == 3 and data["read_shift_ps"] == shift
            and data["passed"] is False and data["accepted"] is False, "changed lean negative control")
    levels = {g["id"]: g["level"] for g in graph["nodes"]}
    stages = [levels[i] for i in graph["outputs"]]
    tx = check_chain(model["deck"], pins, groups=model["groups"], output_levels=stages)
    anchors = transmitter_anchors(data, tx, model["groups"])
    source, edges = data["source"], data["edges"]
    root = crossings(edges, pins["root"])
    expected = [(source["rise_ps"]+i*period, source["rise_ps"]+(i+.5)*period)
                for i in range(len(source["words"]))]
    require(root == expected, "changed negative control clock")
    for taps in pins["spines"]:
        spine([crossings(edges, tap) for tap in taps], len(root), period, source["stop_ps"], root)
    inputs = decode("input", bank(edges, pins["inputs"]), len(pins["inputs"]), anchors[0],
                    period, source["stop_ps"], bit_anchors=anchors)
    for word, launch in zip(source["words"], inputs, strict=True):
        require(launch.value == sum((word >> bit & 1) << i for i, bit in enumerate(graph["input_bits"])),
                "wrong control input")
    first_bad = diagnostic_reads(data, model, errors or {}, shift)
    guards = launch_guards(data, model)
    require(data["launch_guard_passed"] is (guards["tx_10pct_ps"] > 0), "changed control launch guard")
    gaps, failure = data["data_gaps"], data["failure"]
    if gate is not None:
        op = next(n["op"] for n in graph["nodes"] if n["id"] == gate)
        pair = [f"t{gate}", f"n{gate}"]
        transitions = sorted(pulse for pin in pair for pulse in crossings(edges, pin))
        gap = gaps["worst_by_cell"][op]
        index = gap["launch"]
        require(failure["kind"] == "reset" and failure["nodes"] == gap["pair"] == pair
                and gap["gate"] == gate and index == 2
                and transitions[index-1][1] == gap["fall_ps"] < gap["time_ps"]
                < gap["next_rise_ps"] == transitions[index][0]
                and gap["residual_v"] == residual >= .1*model["supply_v"]
                and gaps["missed_reset"] == {op: misses}, "wrong reset witness")
        merged = [(a, b, len(crossings(edges, a)) + len(crossings(edges, b)))
                  for a, b in pins["outputs"]
                  if len(crossings(edges, a)) + len(crossings(edges, b)) != len(root)]
        require(gaps["wrong_sequences"] == ({"sbuf": 1} if gate == 302 else {})
                and merged == ([("t313", "n313", 4)] if gate == 302 else []),
                "wrong merged result pulse witness")
    elif runt:
        weak_leaf(data, model, *runt)
        require(not gaps["missed_reset"], "unexpected internal reset failure")
    elif first_bad is not None:
        require(failure["kind"] == "storage" and failure["nodes"] == [first_bad]
                and not gaps["missed_reset"] and not gaps["wrong_sequences"],
                "wrong failed storage witness")
    else:
        guards.update(read_guards(data))
        require(failure["kind"] == "guard" and not gaps["missed_reset"] and not gaps["wrong_sequences"]
                and data["guard_ps"] == [guards["q_before_ps"], guards["q_after_ps"]] == q_guards
                and 0 < min(q_guards) < 20, "wrong failed receiver guard")
    return dict(failure=failure, sampled_bits=len(root)*len(pins["q"]), guards=guards,
                missed_reset=gaps["missed_reset"], residual_v=residual, samples_sha256=data["samples_sha256"])
