"""Verify each extracted adder's terminals against its generated layout."""

from functools import lru_cache
from hashlib import sha256
import json

from .decode import check, decode, require, result, spine, train
from .spice import adder, bank, check_chain, crossings, receivers


@lru_cache(maxsize=2)
def drawing(links=2):
    from surfing.macro.run import Adder

    return Adder(links=links)


def verify_macro(data, corner, *, eight=False):
    from surfing.macro import run

    model = adder(data, corner, True, True, extracted=True, eight=eight)
    pins, src, edges = model["pins"], model["source"], data["edges"]
    layout = drawing(model["links"])
    filename = "eight.json" if eight else "results.json"
    report = json.loads((run.HERE / filename).read_bytes())
    geom = report["geometry"]
    trial, = [r for r in report["runs"] if r["name"] == data["deck_args"]["name"]]
    require(data["name"] == "add2" and data["pins"] == pins and data["source"] == src
            and data["controls"] == dict(assisted=True, shift_mv=0)
            and trial["passed"] and trial["deck_sha256"] == data["deck_sha256"],
            "different extracted experiment")
    require(geom["drawing_sha256"] == sha256(layout.script().encode()).hexdigest()
            and geom["rc_graph_match"] and geom["mos_graph_match"] and geom["gds_roundtrip"]
            and geom["klayout_drc_items"] == geom["magic_drc_errors"] == 0
            and edges.keys() == layout.terminals.keys() and geom["signal_probes"] == len(edges),
            "different extracted layout or probe list")
    check_chain(model["deck"], pins)
    words, period, stop = src["words"], src["period_ps"], src["stop_ps"]
    root = crossings(edges, "clk")
    times = [src["rise_ps"] + i*period for i in range(len(words))]
    require(root == [(t, t+period/2) for t in times]
            and edges["clear"] == {"rise_ps": [], "fall_ps": [115]}, "wrong root or reset")
    for bit in range(4):
        values = [w >> bit & 1 for w in words]
        for value, key in enumerate(("fall_ps", "rise_ps")):
            want = [times[i]-period/4 for i in range(1, len(words)) if values[i] == value != values[i-1]]
            require(edges[f"d{bit}"][key] == want, f"wrong static input d{bit}")
    for name, (cell, hookup, _) in layout.instances.items():
        if not cell.name.startswith("inv"):
            continue
        source, target = edges[hookup["in"]], edges[hookup["out"]]
        a, b = ("fall_ps", "rise_ps") if hookup["in"].startswith(("clk", "fclk")) else ("rise_ps", "fall_ps")
        train(name, list(zip(target[a], target[b], strict=True)), stop, len(words))
        for start, end in ((source[b], target[a]), (source[a], target[b])):
            require(all(0 < t-r < period/2 for r, t in zip(start, end, strict=True)),
                    f"bad inverter delay at {name}")
    inputs, outputs = (bank(edges, pins[k]) for k in ("inputs", "outputs"))
    taps = [crossings(edges, key) for key in pins["taps"]]
    summary = check("add2", "extracted", corner, period, stop, words, inputs, outputs, taps,
                    root=root, links=model["links"], require_two=eight)
    # A later falling edge can overlap the next launch after every result
    # bit has risen. Check this ordering independently of the aperture.
    def spans(bus):
        bit_rises = [sorted(t for rail in pair for t, _ in rail) for pair in bus]
        return [(min(row), max(row)) for row in zip(*bit_rises, strict=True)]

    new, old = spans(inputs)[1:], spans(outputs)[:-1]
    lead = [round(b-a, 4) for (_, a), (b, _) in zip(new, old, strict=True)]
    require(lead == trial["before_first_old_output_ps"], "different extracted output lead")
    if eight:
        require(min(lead) > 0, "new launch missed the old result front")
        active = [[] for _ in new]
        for gate in ("lo", "cy", "prop", "gen", "s1"):
            pulses = sorted((r, f, pin) for pin in (gate+"t", gate+"f") for r, f in crossings(edges, pin))
            for i, (lo, hi) in enumerate(new):
                r, f, pin = pulses[i]
                if r < lo and f > hi:
                    active[i].append(pin)
        require(active == trial["old_arithmetic_high"] and all(active),
                "missing old arithmetic activity at launch")
        summary.update(min_lead_ps=min(lead), min_old_arithmetic_high=min(map(len, active)))
    else:
        require(all(b < a for (_, a), (_, b) in zip(new, old, strict=True)),
                "incomplete result at next extracted input")
    receivers(data, outputs, root, guard=20)
    require(trial["launches"] == len(words) and trial["period_ps"] == period
            and trial["output_words"] == [result("add2", w) for w in words]
            and trial["q_sample_ps"] == 2*period and trial["q_guard_ps"] == 20
            and trial["q_window_ps"][0] <= 2*period-20 < 2*period+20 <= trial["q_window_ps"][1],
            "wrong extracted result or capture window")
    raw = (json.dumps(data, indent=2, allow_nan=False)+"\n").encode()
    require(sha256(raw).hexdigest() == trial["trace_sha256"], "changed extracted pulse trace")
    return summary | dict(ports=True, min_stage_overlap_ps=model["overlap_ps"])


def verify_controls(report):
    """Compare early and late TX perturbations with assist enabled and grounded."""
    from surfing.arithmetic import add2
    from surfing.macro import run

    geometry = report["geometry"]
    require(geometry["drawing_sha256"] == sha256(drawing().script().encode()).hexdigest(),
            "different control drawing")
    nominal, = [r for r in report["runs"] if r["name"] == "tt"]
    pins = json.loads((run.HERE / "traces/tt.json").read_bytes())["pins"]
    groups = [add2.INPUTS] + [[gate[0] for gate in row] for row in add2.stages(2)]
    expected = add2.expected(7, 2)
    times = {}
    for mode in ("on", "off"):
        for label, shift in (("early", -50), ("late", 50)):
            name = f"{mode}_{label}"
            trial, = [r for r in report["runs"] if r["name"] == name]
            raw = (run.HERE / "traces" / f"{name}.json").read_bytes()
            trace = json.loads(raw)
            args = run.settings("tt", name=name, words=[7]*4, step=4)
            _, stop = add2.deck(**args)
            controls = dict(assisted=mode == "on", shift_mv=shift)
            require(trial["passed"] and trial["output_words"] == [4]*4
                    and trial["models_sha256"] == nominal["models_sha256"]
                    and trial["deck_sha256"] == trace["deck_sha256"]
                    and trial["trace_sha256"] == sha256(raw).hexdigest()
                    and trace["controls"] == controls and all(trial[k] == v for k, v in controls.items())
                    and trace["pins"] == pins and trace["deck_args"] == args
                    and trace["source"] == dict(words=[7]*4, period_ps=680, rise_ps=500,
                                                data_rise_ps=None, stop_ps=stop),
                    f"unmatched {name} control")
            edges = trace["edges"]
            root = crossings(edges, "clk")
            taps = [crossings(edges, f"f{j}") for j in range(6)]
            require(root == [(500+680*i, 840+680*i) for i in range(4)], "changed control schedule")
            spine(taps, 4, 680, stop, root)
            rows = []
            for group, tap in zip(groups, taps, strict=True):
                bus = bank(edges, [add2.rails(key) for key in group])
                values = decode(name, bus, len(group), [r for r, _ in tap], 680, stop)
                target = sum(expected[key] << j for j, key in enumerate(group))
                require(all(v.value == target for v in values), f"wrong control word at {group}")
                rows.append([(r, r-t) for key, rails in zip(group, bus)
                             for (r, _), (t, _) in zip(rails[expected[key]], tap, strict=True)])
            receivers(trace, bank(edges, pins["outputs"]), root, guard=20)
            times[mode, shift] = rows
    for field, index in (("stage_spread_ps", 0), ("stage_relative_spread_ps", 1)):
        for mode in ("on", "off"):
            spread = [round(max(abs(a[index]-b[index]) for a, b in zip(early, late, strict=True)), 4)
                      for early, late in zip(times[mode, -50], times[mode, 50], strict=True)]
            require(spread == report[field][mode], f"incorrect {mode} {field}")
    return report["stage_relative_spread_ps"]
