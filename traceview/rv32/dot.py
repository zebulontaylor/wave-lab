"""Join one timed DOT8 instruction to the CPU log, routed DOT4 and kernel counts."""
from hashlib import sha256
import json
import sys

if __package__:
    from .evidence import LAB, RV, require
else:
    from evidence import LAB, RV, require


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def compare():
    measured = read(RV/"timing/dot8/serial.json")
    control = read(RV/"timing/dot8/parallel.json")
    for doc in (measured, control):
        require(all(digest(RV/k) == v for k,v in doc["sources"].items()), "DOT8 mapping changed")
    serial, parallel = measured["core"], control["core"]
    tt = "tt_025C_1v80"
    cost = serial["corners"][tt]["paths"]["registers"]["setup_ps"]
    other = parallel["corners"][tt]["paths"]
    require(serial["mapped_sha256"] == parallel["controller_sha256"] and
            measured["settings"] == control["settings"] and
            cost == other["registers"]["setup_ps"], "unmatched DOT8 controller")
    return dict(cpu=measured["settings"]["period_ps"], controller=cost,
                reduction=other["parallel"]["setup_ps"])


def collect():
    folder = RV/"surfing/dot8"
    sys.path.insert(0, str(folder))
    from witness import bank
    from emit import START, CPU
    from rv32_surf_dot8 import verify

    suite = read(RV/"tb/rv32_surf_dot8.json")
    verify(suite)
    log = read(folder/"witness.json")
    hashes = log["sha256"]
    require(hashes["dot.hex"] == suite["image_sha256"] and
            hashes["rv32_surf_1.log"] == suite["programs_sha256"] and
            all(hashes[k] == digest(folder/k) for k in ("dot4.json", "timing.json", "emit.py",
                                                        "rv32_surf_dot_pulses.sv")),
            "DOT8 capture or source mismatch")
    timing = read(folder/"timing.json")
    root = LAB.parent/"wave-physical/surfing/root_drive/dot.json"
    drive = read(root)
    period = timing["period_ps"]
    require(digest(root) == timing["report_sha256"] and drive["passed"] and
            drive["source"]["period_ps"] == period and drive["samples_sha256"] == timing["samples_sha256"],
            "different registered DOT4 reference")

    # Probe time and both reads come from the same request, relative to its issue.
    event = log["witness"]
    probe = event["probe"]
    sample = int(probe["time_ps"]) - event["edge_ps"]
    graph = read(folder/"dot4.json")
    windows = [x["pulse_ps"] for x in timing["levels"]]
    first = min(windows[graph["nodes"][x-64]["level"]][0] for x in graph["outputs"])
    require(first + START - sample == event["pre_rx_ps"] > 0 and probe["words"] == "2",
            "probe no longer precedes the first receiver")
    hands = []
    for i, (kind, raw, pins, level) in enumerate(zip(
            ("lo","hi"), ("lo","tx"), ("old","products"), map(int,probe["levels"].split(",")), strict=True)):
        a, b = [(int(event[x],16) >> (16*i)) & 65535 for x in ("a","b")]
        packed = a | (b << 16)
        lanes = [[(v >> shift) & 15 for v in (a,b)] for shift in (0,4,8,12)]
        partial = sum(x*y for x,y in lanes)
        launch = START + period*i
        capture = int(event["capture"][kind+"_ps"]) - event["edge_ps"]
        start, end = windows[level]
        require(int(probe[raw],16) == packed and start < sample-launch < end and
                bank(graph, packed, level) == int(probe[pins],16) and
                capture == launch + timing["read_ps"] and
                int(event["capture"][kind],16) == event[kind] == partial,
                "DOT8 level, launch or partial mismatch")
        hands.append(dict(level=level, gates=sum(n["level"] == level for n in graph["nodes"]),
                          lanes=lanes, partial=partial, launch=launch, capture=capture))
    value = int(event["q"],16)
    screen = compare()
    require(value == sum(row["partial"] for row in hands) and
            hands[-1]["capture"] < screen["cpu"] == CPU, "DOT8 writeback mismatch")
    return dict(test=event["program"], cycle=event["cycle"], a=event["a"], b=event["b"],
                reg=int(event["rd"],16), value=value, hands=hands, time=sample,
                early=event["pre_rx_ps"], windows=windows, period=period, screen=screen,
                programs=suite["programs"])
