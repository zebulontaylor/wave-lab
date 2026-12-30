"""Check voltage guard measurements against complete launch and read histories."""

from .decode import require, train


def launch_guards(data, model):
    """Measure both sides of every changing input ramp at two pulse thresholds."""
    source = model["source"]
    words, period = source["words"], source["period_ps"]
    center = model.get("data_offset_ps", -(period//5))
    pins = model["pins"]["leaves"][0]
    records = data["tx_low"], data["tx_timing"]
    require(set(pins) == records[0].keys() == records[1].keys(), "incomplete TX threshold crossings")
    ramps = data["input_margins"]
    require(ramps["data_center_ps"] == center and ramps["ramp_ps"] == 30, "wrong input ramp schedule")
    guards = {}
    for pct, edges in zip((10, 50), records):
        starts, stops, holds, setups = [], [], [], []
        for bit, pin in enumerate(pins):
            row = edges[pin]
            pulses = list(zip(row["rise_ps"], row["fall_ps"], strict=True))
            train(f"{pin} {pct}%", pulses, source["stop_ps"], len(words))
            if pct == 10:
                half = records[1][pin]
                require(row["peak_v"] == half["peak_v"]
                        and all(a < r < f < b for (a, b), r, f in
                                zip(pulses, half["rise_ps"], half["fall_ps"], strict=True)),
                        f"inconsistent TX thresholds on {pin}")
            for i, (start, stop) in enumerate(pulses):
                root = source["rise_ps"] + period*i
                starts.append(start-root)
                stops.append(stop-root)
                if i and (words[i] ^ words[i-1]) >> bit & 1:
                    holds.append((root+center-15-pulses[i-1][1], bit, i))
                    setups.append((start-(root+center+15), bit, i))
        measured = ramps[f"tx_{pct}pct"]
        require(measured["rising_ps"] == [round(min(starts), 3), round(max(starts), 3)]
                and measured["falling_ps"] == [round(min(stops), 3), round(max(stops), 3)]
                and measured["changed_bits"] == len(holds), f"wrong TX {pct}% timing range")
        for name, values in (("ramp_end_to_rise", setups), ("fall_to_next_ramp", holds)):
            guard, bit, launch = min(values)
            require(measured[name] == dict(ps=round(guard, 3), bit=bit, new_word=launch),
                    f"wrong TX {pct}% {name} witness")
        guards[f"tx_{pct}pct_ps"] = round(min(holds + setups)[0], 3)
    return guards


def read_guards(data):
    """Bound each reported stable interval by the surrounding Q transitions."""
    windows = data["q"]
    if "q_thresholds" in data:
        pins = data["pins"]["q"]
        require(data["q_thresholds"].keys() == set(pins), "missing Q thresholds")
        for bit, pin in enumerate(pins):
            thresholds = data["q_thresholds"][pin]
            low, high = thresholds["10"], thresholds["90"]
            half = data["edges"][pin]
            for key, a, b in (("rise_ps", low, high), ("fall_ps", high, low)):
                require(all(x < y < z for x, y, z in zip(a[key], half[key], b[key], strict=True)),
                        f"unmatched Q thresholds at {pin}")
            for i, row in enumerate(windows):
                lo, hi = row["stable_ps"]
                value = row["word"] >> bit & 1
                record = high if value else low
                rises, falls = record["rise_ps"], record["fall_ps"]
                state = sum(t <= lo for t in rises) - sum(t <= lo for t in falls)
                require(state == value and not any(lo < t < hi for t in rises + falls),
                        f"Q {pin} outside stable window at launch {i}")
    before = min(q["time_ps"]-q["stable_ps"][0] for q in windows)
    after = min(q["stable_ps"][1]-q["time_ps"] for q in windows)
    return dict(q_before_ps=round(before, 3), q_after_ps=round(after, 3))


def data_gaps(data, model):
    """Reject a failed internal reset even when all the receiver samples agree."""
    gaps, graph = data["data_gaps"], model["graph"]
    ops = {i: "surf_tx4" for i in graph["inputs"]}
    ops.update({node["id"]: node["op"] for node in graph["nodes"]})
    by_cell = gaps["worst_by_cell"]
    require(by_cell.keys() == set(ops.values()) and not gaps["wrong_sequences"]
            and not gaps["missed_reset"], "missing or failed data resets")
    for op, event in by_cell.items():
        gate, index = event["gate"], event["launch"]
        require(ops[gate] == op and event["pair"] == [f"t{gate}", f"n{gate}"]
                and 1 <= index < len(model["source"]["words"])
                and event["fall_ps"] < event["time_ps"] < event["next_rise_ps"]
                and event["residual_v"] < .1*model["supply_v"], f"bad reset witness for {op}")


def older_words(data, graph):
    """Count strict leads over two older words from endpoint crossings."""
    from surfing.tile.measure import expected

    arithmetic = {g["id"]: g for g in graph["nodes"] if g["op"] != "sbuf"}
    earliest = [min(row["rise_ps"]) for row in data["outputs"]]
    words = data["source"]["words"]
    launches = range(2, len(words))
    for i, span in zip(launches, data["three_words"], strict=True):
        start, end = span["input_span_ps"]
        require(span["launch"] == i and span["input_span_ps"] == data["overlap"][i-1]["input_span_ps"],
                "wrong third-wave input span")
        for j, row in zip((i-2, i-1), span["older"], strict=True):
            lead = round(earliest[j]-end, 3)
            high, pending = row["old_arithmetic_high"], row["old_arithmetic_pending"]
            require(row["launch"] == j and row["before_first_old_output_ps"] == lead
                    and 0 <= high <= high+pending <= len(arithmetic)
                    and ("witness" in row) == (high > 0), f"wrong old arithmetic at launches {j}, {i}")
            if not high:
                continue
            witness = row["witness"]
            gate = witness["gate"]
            stage = data["levels"][arithmetic[gate]["level"]]
            t, u = witness["rise_ps"], witness["fall_ps"]
            delay = round(t-data["edges"]["clk"]["rise_ps"][j], 3)
            lo, hi = stage["data_delay_ps"]
            short, long = stage["data_width_ps"]
            require(t < start <= end < u and lo <= delay <= hi and short <= round(u-t, 3) <= long
                    and witness["bit"] == expected(graph, words[j])[gate],
                    f"wrong old gate witness on launch {j}")
