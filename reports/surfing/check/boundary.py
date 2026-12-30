"""Check held inputs and stored results against the measured register clocks."""

from hashlib import sha256
import json
from pathlib import Path

from .decode import check, finite, require, result, spine, train
from .spice import bank, check_chain, check_levels, check_model, crossings, transactions


def stable(trace, pin, threshold, stop, windows, clocks=None):
    """Consume each edge and check that the required value spans every window."""
    changes = sorted((t, value) for value, key in enumerate(("fall_ps", "rise_ps"))
                     for t in trace[key])
    require(finite(trace["start_v"]) and finite(trace["end_v"]), f"invalid voltage at {pin}")
    state = int(trace["start_v"] >= threshold)
    index, previous = 0, 0
    for i, (start, end, target) in enumerate(windows):
        n = index
        while index < len(changes) and changes[index][0] < start:
            t, value = changes[index]
            require(finite(t) and previous < t and state != value, f"invalid {pin} crossing at {t}")
            index += 1
            state, previous = value, t
        # An unreset output register may change before its first valid read.
        require(i == 0 or index-n <= 1, f"extra change on {pin} before cycle {i}")
        if clocks is not None and i and index != n:
            require(previous > clocks[i], f"{pin} changed before its clock in cycle {i}")
        require(state == target and (index == len(changes) or changes[index][0] > end),
                f"{pin} unstable or wrong at cycle {i} in [{start:g}, {end:g}] ps")
    require(index == len(changes) and previous < stop and int(trace["end_v"] >= threshold) == state,
            f"{pin} changed after its last read")


def registers(data, root, outputs, limits):
    from surfing.sync.check import budgets

    period = data["source"]["period_ps"]
    words = data["source"]["words"]
    clock, edges = data["clock"], data["edges"]
    reads = [t + .9*period for t, _ in root]
    expected = [result(data["name"], word) for word in words[:-2]]
    checks = budgets(period, limits)
    require(data["budget_ps"] == checks and data["limits"] == limits, "changed register requirements")
    for key, budget in checks.items():
        slack = round(data["measured_ps"][key][0] - budget, 3)
        require(slack >= 0 and data["worst_slack_ps"][key] == slack, f"wrong {key} slack")
    for kind in ("clock", "data"):
        low, high = data["measured_ps"][kind + "_slew"]
        require(limits["min_slew_ps"] <= low <= high <= limits[f"max_{kind}_slew_ps"],
                f"{kind} slew outside register timing table")

    def sample(pin, windows, clocks=None):
        stable(edges[pin], pin, data["supply_v"]/2, data["source"]["stop_ps"], windows, clocks)

    for group, d, q, values in (("launch", "ext", "d", words),
                                ("capture", "q", "out", [0, 0, *expected])):
        for bit, node in enumerate(clock[group]):
            levels = [word >> bit & 1 for word in values]
            times = edges[node]["rise_ps"]
            prefix = "input_" if group == "launch" else ""
            setup, hold = checks[prefix+"setup"], checks[prefix+"hold"]
            windows = [(t-setup, t+hold, value) for t, value in zip(times, levels, strict=True)]
            if group == "launch":
                lead = period//5 if clock["cells_and_wires"] else period//2
                for value, key in enumerate(("fall_ps", "rise_ps")):
                    want = [root[i][0]-lead for i in range(1, len(words))
                            if levels[i] == value != levels[i-1]]
                    require(edges[f"ext{bit}"][key] == want, f"wrong input schedule on ext{bit}")
                tx = crossings(edges, f"f{bit}")
                train(f"TX {bit}", tx, data["source"]["stop_ps"], len(words))
                held = [(r-checks["tx_lead"], f+checks["tx_trail"], v)
                        for (r, f), v in zip(tx, levels)]
            else:
                # A latch cannot receive the new value before its data rail rises.
                require(edges[f"q{bit}"]["start_v"] <= .1*data["supply_v"],
                        f"Q bit {bit} was not cleared")
                starts = sorted(r for rail in outputs[bit] for r, _ in rail)
                held = [(t, t, value) for t, value in zip(reads, levels)]
                for i in range(2, len(levels)):
                    if levels[i] != levels[i-1]:
                        key = "rise_ps" if levels[i] else "fall_ps"
                        require(any(starts[i-2] < t < windows[i][0] for t in edges[f"q{bit}"][key]),
                                f"Q bit {bit} did not follow pulse {i-2}")
            sample(f"{d}{bit}", windows)
            sample(f"{q}{bit}", held, times)

    for i, (row, value) in enumerate(zip(data["capture"], expected, strict=True)):
        require(row["launch"] == i and row["launch_root_ps"] == root[i][0]
                and row["capture_root_ps"] == root[i+2][0] and row["q_read_ps"] == reads[i+2]
                and row["actual"] == value, f"wrong stored word or edge for launch {i}")


def verify_sync(data, name, corner, *, split=False):
    from surfing.sync import registered

    require(not split or (name, corner) == ("tile", "tt"), "unknown split clock trial")
    model = registered.design(name, corner, 1000 if split else None, split=split)
    pins, source, clock = model["pins"], model["source"], model["clock"]
    check_model(data, model)
    require("failure" not in data and data["clock"] == clock and data["useful"] == model["useful"]
            and data["capture_cycles"] == 2, "wrong registered experiment")
    require(sha256(model["deck"].encode()).hexdigest() == data["deck_sha256"], "stale deck")
    check_chain(model["deck"], pins, clock, split=split)
    edges, period, stop = data["edges"], source["period_ps"], source["stop_ps"]
    count = len(source["words"])
    require(count == data["useful"]+2 and source["words"][-2:] == [source["words"][-3]]*2,
            "expected two drain clocks holding the final input")
    require(edges["clear"]["fall_ps"] == [115] and not edges["clear"]["rise_ps"]
            and edges["clear"]["start_v"] >= .9*data["supply_v"]
            and edges["clear"]["end_v"] <= .1*data["supply_v"],
            "wrong reset sequence")
    root = crossings(edges, pins["root"])
    require(root == [(i*period, (i+.5)*period) for i in range(1, count+1)], "wrong root schedule")
    widths = {"clock_high": [], "clock_low": []}
    for node in clock["leaves"]:
        local = crossings(edges, node)
        train(node, local, stop, count)
        require(all(r <= t < r + .9*period for (t, _), (r, _) in zip(local, root)),
                f"wrong clock latency at {node}")
        widths["clock_high"].extend(f-r for r, f in local)
        widths["clock_low"].extend(r-f for (_, f), (r, _) in zip(local, local[1:]))
    for key, values in widths.items():
        require(data["measured_ps"][key] == [round(min(values), 3), round(max(values), 3)],
                f"{key} disagrees with clock edges")
    for k, (node, row) in enumerate(zip(clock["drivers"], pins["spines"], strict=True)):
        buffered = crossings(edges, f"b{k}_src")
        taps = [crossings(edges, tap) for tap in row]
        spine(taps, count, period, stop, buffered)
        require(all(0 < t-r < period for (t, _), r in zip(buffered, edges[node]["rise_ps"])),
                f"wrong clock source at spine {k}")

    inputs, outputs = bank(edges, pins["inputs"]), bank(edges, pins["outputs"])
    taps = [crossings(edges, key) for key in pins["taps"]]
    summary = check(name, "sync", corner, period, stop, source["words"], inputs, outputs, taps,
                    require_two=True if split else None)
    check_levels(data, corner, root)
    transactions(data, inputs, outputs)
    key = corner + ("_tree" if clock["cells_and_wires"] else "")
    limits = json.loads((Path(registered.__file__).parent / "limits.json").read_bytes())[key]
    registers(data, root, outputs, limits)
    if split:
        leads = [min(edges[n]["rise_ps"][i] for n in clock["capture"])
                 - max(edges[n]["rise_ps"][i] for n in clock["launch"])
                 for i in range(count)]
        require(min(leads) > 0, "capture clock did not rise after all launch clocks")
        summary.update(split=True, min_capture_skew_ps=round(min(leads), 3))
    return summary | dict(launches=data["useful"], drain_clocks=2)
