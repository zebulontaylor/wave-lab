"""Recover failed TT bit 8 from two independent four-word replay windows."""

from hashlib import sha256
import json

from .decode import decode, require, result, spine
from .spice import bank, check_chain, check_model, crossings, resized_spine, verify_spice, xor_inputs


def verify_witness(data):
    from surfing.native import words
    from surfing.tile.witness import circuit

    model = circuit("dot4", "tt")
    check_model(data, model)
    pins, edges = model["pins"], data["edges"]
    require(data["deck_sha256"] == sha256(model["deck"].encode()).hexdigest(),
            "different directed deck")
    check_chain(model["deck"], pins)
    history = words(model["graph"], 3554, 0xd1b54a32d192ed03)
    inputs = [*history[102:106], *history[3550:3554]]
    src = model["source"]
    period, stop = src["period_ps"], src["stop_ps"]
    root = crossings(edges, "clk")
    require(inputs == src["words"] and root == [(200+i*1000, 700+i*1000) for i in range(8)],
            "changed TT replay windows or timing")
    taps = [crossings(edges, key) for key in pins["taps"]]
    spine(taps, 8, period, stop, root)
    launches = decode("TT input", bank(edges, pins["inputs"]), 32, [r for r, _ in taps[0]], period, stop)
    require([w.value for w in launches] == inputs, "wrong TT launch history")
    fault = data["failure"]
    require(fault["kind"] == "rail" and fault["nodes"] == pins["outputs"][8] == ["t474", "n474"],
            "wrong TT failure location")
    missed = (2, 6)
    expected = [result("dot4", w) for w in inputs]
    actual = [0]*len(inputs)
    for bit, (pair, pin) in enumerate(zip(pins["outputs"], pins["q"], strict=True)):
        lost = missed if bit == 8 else ()
        valid = [i for i in range(8) if i not in lost]
        pulses = decode(pin, bank(edges, [pair]), 1, [taps[-1][i][0] for i in valid], period, stop)
        events = dict(zip(valid, pulses, strict=True))
        # A missing XOR pulse leaves this receiver at its previous value.
        state = 0
        transitions = iter(sorted((t, v) for v, key in enumerate(("fall_ps", "rise_ps"))
                                  for t in edges[pin][key]))
        for i, value in enumerate(expected):
            if i in events:
                pulse = events[i]
                require(pulse.value == (value >> bit & 1), f"wrong rail on bit {bit} at {i}")
                if pulse.value != state:
                    t, state = next(transitions, (0, None))
                    require(state == pulse.value and pulse.first_rise < t < root[i][0]+2*period
                            and (i == 0 or t > root[i-1][0]+2*period),
                            f"wrong Q transition at {i}, bit {bit}")
            actual[i] |= state << bit
        require(next(transitions, None) is None, f"extra Q edge on bit {bit}")
    require(actual == fault["stored_words"] and expected == fault["expected_words"]
            and [a ^ b for a, b in zip(actual, expected)] == [0, 0, 256, 0, 0, 0, 256, 0],
            "changed directed TT failure pattern")
    overlap = xor_inputs(data, model["graph"], missed)
    require(overlap == fault["input_overlap_ps"], "wrong TT XOR overlap")
    for i, launch, record in zip(missed, (104, 3552), data["witnesses"], strict=True):
        require(record["launch"] == i and record["replay_launch"] == launch
                and record["gate"] == 474 and record["args"] == [464, 466]
                and record["q"] == "q8" and record["fast"] == "f474"
                and max(fault["peak_v"][p][i] for p in fault["nodes"]) < data["supply_v"]/2,
                f"wrong witness for launch {launch}")
        probes = ("t464", "n464", "t466", "n466", "t474", "n474", "f474", "q8")
        for pin in probes:
            for key in ("rise_ps", "fall_ps", "peak_v"):
                require(record["edges"][pin][key] == edges[pin][key], f"wrong witness edge on {pin}")
    return dict(period_ps=period, expected=expected, actual=actual, failed_bit=8,
                replay_launches=[104, 3552], input_overlap_ps=[overlap[i] for i in missed],
                peak_v=[fault["peak_v"]["n474"][i] for i in missed])


def verify_witness_repair(data):
    """Compare both missing XOR pulses against the repaired eight-word trace."""
    from surfing.tile.run import HERE
    from surfing.tile.witness import circuit

    old = json.loads((HERE / "witness/dot4_tt.json").read_bytes())
    failed = verify_witness(old)
    summary = verify_spice(data, "dot4", "tt", rev="witness_repair")
    model = circuit("dot4", "tt", repair=True)
    resized_spine(old, circuit("dot4"), data, model)
    require([q["word"] for q in data["q"]] == failed["expected"], "different repaired TT samples")
    edges = data["edges"]
    overlaps = xor_inputs(data, model["graph"])
    inputs = bank(edges, [["t464", "n464"], ["t466", "n466"]])
    starts = [sorted(r for rail in pair for r, _ in rail) for pair in inputs]
    widths = []
    for previous, record in zip(old["witnesses"], data["witnesses"], strict=True):
        require(all(record[k] == v for k, v in previous.items() if k != "edges")
                and record["edges"] == {pin: edges[pin] for pin in previous["edges"]},
                "changed directed TT probes")
        i = record["launch"]
        rise = data["outputs"][i]["rise_ps"][8]
        width = data["outputs"][i]["width_ps"][8]
        delay = round(rise-max(row[i] for row in starts), 3)
        require(record["input_overlap_ps"] == overlaps[i] and record["output_width_ps"] == width
                and record["output_bit"] == 0 and record["gate_delay_ps"] == delay > 0,
                f"wrong repaired XOR measurement for launch {i}")
        widths.append(width)
    return summary | dict(replay_launches=failed["replay_launches"], output_width_ps=widths,
                          input_overlap_ps=[overlaps[2], overlaps[6]])
