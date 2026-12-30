"""Export a compact, replayable view of one complete routed ngspice burst."""

from bisect import bisect_left
import gzip
from hashlib import sha256
import json
from pathlib import Path

from reports.surfing.check.decode import require, result
from surfing.tile.trace import edges, events, payload_sha256, read_raw


def export(run, path):
    """The route and raw file are needed only to regenerate this local asset."""
    from surfing.compact_rc.dot import BUILD, ROUTE, dot_design, handoffs

    src, net = run["source"], run["annotation"]
    layout = ROUTE.parent/net["route"]
    model = dot_design(layout, src["period_ps"], run["data_offset_ps"], (), coupled=True)
    graph = (layout/"graph.json").read_bytes()
    raw = BUILD/path.stem/"trace.raw"
    require(sha256(model["deck"].encode()).hexdigest() == run["deck_sha256"] and
            sha256(graph).hexdigest() == net["graph_sha256"] and
            payload_sha256(raw) == run["samples_sha256"], "different circuit or transient")
    time, signals = read_raw(raw, src["stop_ps"])
    traces = {k: edges(time, v, run["supply_v"]/2) for k, v in signals.items()}
    require(handoffs(model, traces) == run["handoffs"], "different receiver handoffs")

    def train(pin):
        t = traces[pin]
        return list(zip(t["rise_ps"], t["fall_ps"], strict=True))

    def rails(pair):
        return [[rise, round(rise+width, 3), bit] for rise, width, bit in events(pair, traces)]

    pins, cells = model["pins"], json.loads(graph)["cells"]
    monitors, stages, assists = [], [], []
    for bit, node in enumerate(model["graph"]["outputs"]):
        driver = cells[f"xg{node}"][1]
        stage, = [i for i, nodes in enumerate(pins["leaves"]) if f"f{node}" in nodes]
        require(driver["fast"].startswith(f"p{bit//10}_{stage}_"), "unexpected distribution branch")
        monitors.append([bit//10, [f"f{node}", f"pin_xrx{bit}_one", f"pin_xrx{bit}_zero", f"q{bit}"]])
        stages.append(stage)
        assists.append(train(f"f{node}"))

    def shape(pin):
        tap = cells["x"+pin][1]
        current = tap["b"]
        span = None
        steps = 0
        while current != "clk":
            if current == tap["a"]:
                span = steps
            current = cells["x"+current][1]["in"]
            steps += 1
            require(steps < 64, "cyclic clock spine")
        span = steps if tap["a"] == "clk" else span
        require(steps % 2 and span and span % 2, "unexpected shaper polarity")
        return [pin, (steps-span)//2, span]

    uv = {p: [round(v*1e6) for v in signals[p]] for _, names in monitors for p in names}
    return dict(payload=run["samples_sha256"], root=train("clk"),
                spines=[[train(p) for p in row] for row in pins["spines"]],
                shapers=[[shape(p) for p in row] for row in pins["spines"]],
                mapping=model["graph"]["input_bits"], inputs=[rails(pair) for pair in pins["inputs"]],
                drivers=[rails(pair) for pair in pins["outputs"]],
                outputs=[rails(names[1:3]) for _, names in monitors], assists=assists,
                monitors=monitors, output_taps=stages, analog=dict(time=[round(x, 6) for x in time], uv=uv))


def view(run, path, save):
    """Decode receiver pulses independently and check the sampled register-free read."""
    src, net = run["source"], run["annotation"]
    record = Path(__file__).with_name("samples")/(run["deck_sha256"][:16]+".json.gz")
    if save:
        sample = export(run, path)
        raw = json.dumps(sample, allow_nan=False, separators=(",", ":")).encode()
    else:
        raw = gzip.decompress(record.read_bytes())
    data = json.loads(raw)
    require(data.pop("payload") == run["samples_sha256"] and run["verdict"] == "pass" and
            not run["errors"] and not run["launch"]["failures"] and
            min(run["launch"]["min_setup_ps"], run["launch"]["min_hold_ps"]) > 0 and
            net["coupled"] and run["coverage"]["receivers"] == 40,
            "not a matching coupled tile pass")
    time, uv = data["analog"]["time"], data["analog"]["uv"]
    guided = net["route"] == "cut2_guide"
    read, vdd = (1920 if guided else 1950), run["supply_v"]
    require(read in run["guarded_read_ps"] and len(time) == run["samples"] and
            all(x < y for x, y in zip(time, time[1:])) and
            all(len(train) == len(time) for train in uv.values()), "missing guarded sample")
    words, tx, mapping = [], data["inputs"], data.pop("mapping")
    require(len(tx) == 256 and len(data["outputs"]) == 40 and len(data["root"]) == 6,
            "incorrect tile width or launch count")
    require(len(src["words"]) == 6 and len(run["handoffs"]) == 5 and
            all(len(pair) == 6 for pair in tx + data["outputs"] + data["drivers"]),
            "incomplete rail trains")
    for i, value in enumerate(src["words"]):
        rises = [pin[i][0] for pin in tx]
        require(all(pin[i][2] == value >> j & 1 for pin, j in zip(tx, mapping, strict=True)),
                "wrong input copy")
        expected = result("tile", value)
        rx = [pin[i] for pin in data["outputs"]]
        stamp = data["root"][i][0]+read
        for j, (_, _, bit) in enumerate(rx):
            require(bit == data["drivers"][j][i][2] == expected >> j & 1, "incorrect output pulse")
            for when in (stamp-20, stamp, stamp+20):
                a = bisect_left(time, when)
                require(0 < a < len(time), "sample outside saved interval")
                for u in uv[f"q{j}"][a-1:a+1]:
                    require(u >= .9*vdd*1e6 if bit else u <= .1*vdd*1e6, "unsettled held output")
        words.append(dict(read=stamp, start=min(rises), ready=max(rises),
                          tx_end=min(pin[i][1] for pin in tx), first=min(r[0] for r in rx),
                          valid=max(r[0] for r in rx), end=min(r[1] for r in rx),
                          operands=[(value >> j) & 15 for j in range(0, 64, 4)],
                          results=[(expected >> j) & 1023 for j in range(0, 40, 10)]))
    for i, hand in enumerate(run["handoffs"], 1):
        old, new = words[i-1], words[i]
        require([old["first"], old["valid"]] == hand["old_rx_ps"] and
                [new["start"], new["ready"]] == hand["tx"]["rise_ps"] and
                0 < old["first"]-new["ready"] < src["period_ps"], "receiver overlap mismatch")
    data["inputs"] = [tx[mapping.index(i)] for i in range(64)]
    fast = {}
    for j, (_, names) in enumerate(data["monitors"]):
        volts = {n: edges(time, uv[n], vdd*500000) for n in names}
        fast[names[0]] = volts[names[0]]["rise_ps"]
        for t, (rise, _) in zip(fast[names[0]], data["assists"][j], strict=True):
            require(abs(t-rise) <= .003, "different fast pulse")
        for (t, w, b), (r, f, value) in zip(events(names[1:3], volts), data["outputs"][j], strict=True):
            require(abs(t-r) <= .003 and abs(t+w-f) <= .003 and b == value, "different receiver pulse")
    data["analog"]["fast"] = fast
    summary = dict(operation="tile", kind="routed", route=net["route"],
                   revision="tx2_guide" if guided else "tx2_rc",
                   width=40, tx_pairs=256,
                   corner=run["corner"], period_ps=src["period_ps"], launches=len(words),
                   capture_cycles=3, capture_shift_ps=read-3*src["period_ps"], links=0,
                   peak_inflight=2, data_center_ps=run["data_offset_ps"], launch_guard_passed=True,
                   setup=run["launch"]["min_setup_ps"], hold=run["launch"]["min_hold_ps"])
    if save:
        record.write_bytes(gzip.compress(raw, mtime=0))
    return dict(**data, summary=summary, words=words, stop=src["stop_ps"], vdd=vdd,
                temperature=run["temperature_c"], deck=run["deck_sha256"], overlap=run["half_supply"]["tx"])
