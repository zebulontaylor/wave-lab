"""Connect the archived csa1 Verilog pins to their OpenRCX wire segments."""

from collections import defaultdict
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
PREFIX = "sky130_fd_sc_hd__"
OPEN_OUTPUTS = ("clkload0:X", "clkload1:Y", "clkload2:Y")
PF = Decimal("1e-12")


def inputs():
    with gzip.open(HERE / "circuit_inputs.json.gz", "rt") as f:
        files = json.load(f)
    layouts = json.loads((HERE / "../../arithmetic/results.json").read_text())["layouts"]
    for name in ("routed.v", "routed.spef"):
        if sha256(files[name].encode()).hexdigest() != layouts["csa"]["sha256"][name]:
            raise ValueError(f"{name} differs from the archived csa layout")
    return files["routed.v"], files["routed.spef"]


def inventory(verilog):
    """Read the scalar named connections in OpenROAD's routed.v."""
    cells = {}
    for kind, inst, body in re.findall(rf"{PREFIX}(\w+)\s+(\w+)\s*\(([^;]*)\);", verilog):
        pins = {}
        for field in body.split(","):
            match = re.fullmatch(r"\s*\.(\w+)\(([^()]+)\)\s*", field)
            if not match or match[1] in pins:
                raise ValueError(f"unexpected connection at {inst}: {field}")
            pins[match[1]] = match[2].strip()
        cells[inst] = kind, pins
    if not cells or len(cells) != verilog.count(PREFIX):
        raise ValueError("missing or duplicate Verilog cell")
    return cells


def _resistors(net, terminals, rows, resolve, owners):
    """Check that every terminal belongs to one connected wire on this net."""
    graph = defaultdict(set)
    for row in rows.splitlines():
        _, left, right, value = row.split()
        a, b = resolve(left), resolve(right)
        ohms = Decimal(value)
        if not ohms.is_finite() or ohms <= 0 or a == b:
            raise ValueError(f"invalid resistor on {net}: {row}")
        graph[a].add(b)
        graph[b].add(a)
        yield a, b, value
    if not terminals <= graph.keys():
        raise ValueError(f"pin missing from resistor graph on {net}")
    todo = [next(iter(graph))]
    while todo:
        node = todo.pop()
        if node in graph:
            todo.extend(graph.pop(node))
            if node in owners:
                raise ValueError(f"wire node shared across nets: {node}")
            owners[node] = net
    if graph:
        raise ValueError(f"disconnected resistor graph on {net}")


def network(cells, spef):
    """Check the OpenRCX records and emit one floating cap per coupled node pair."""
    head, *sections = spef.split("\n*D_NET ")
    if not {"*C_UNIT 1 PF", "*R_UNIT 1 OHM"} <= set(head.splitlines()) or '"PIN_CAP NONE"' not in head:
        raise ValueError("expected ohms and pF with cell pin capacitance excluded")
    aliases, ports = head.split("*NAME_MAP\n")[1].split("*PORTS\n")
    lookup = dict(row.split() for row in aliases.strip().splitlines())

    def resolve(token):
        key, sep, suffix = token.partition(":")
        return lookup.get(key, key).replace("\\", "") + sep + suffix

    # Verilog escapes the whole identifier (\a_q[0]), SPEF escapes the brackets.
    expected = defaultdict(dict)
    for inst, (kind, pins) in cells.items():
        for pin, net in pins.items():
            direction = "O" if pin in ("X", "Y", "Q") else "I"
            expected[net.removeprefix("\\")][f"{inst}:{pin}"] = [direction, "*D", PREFIX + kind]
    for row in ports.strip().splitlines():
        port, direction = row.split()
        expected[port][port] = [direction]

    owners, resistors, ground = {}, [], {}
    mutual = defaultdict(list)
    for section in sections:
        first, body = section.split("\n*CONN\n")
        key, total = first.split()
        net = resolve(key)
        conn, body = body.split("\n*CAP\n")
        cap, res = body.rstrip().removesuffix("\n*END").split("\n*RES\n")
        pins = expected.pop(net)
        terminals = set(pins)
        for row in conn.splitlines():
            tag, token, *info = row.split()
            pin = resolve(token)
            if tag != ("*P" if pin == net else "*I") or pins.get(pin) != info:
                raise ValueError(f"Verilog and SPEF disagree at {pin} on {net}")
            del pins[pin]
        if pins:
            raise ValueError(f"missing SPEF pins on {net}: {sorted(pins)}")

        resistors.extend(_resistors(net, terminals, res, resolve, owners))
        pf = Decimal(0)
        for row in cap.splitlines():
            _, *nodes, value = row.split()
            c = Decimal(value)
            if not c.is_finite() or c < 0:
                raise ValueError(f"invalid capacitance on {net}: {row}")
            pf += c
            if len(nodes) == 1:
                node = resolve(nodes[0])
                if owners.get(node) != net or node in ground:
                    raise ValueError(f"disconnected or repeated ground cap at {node}")
                ground[node] = c
            else:
                a, b = sorted(map(resolve, nodes))
                mutual[a, b, c].append(net)
        # The extractor rounds each *D_NET total and each component to six figures.
        if not isclose(pf, Decimal(total), rel_tol=6e-6):
            raise ValueError(f"SPEF capacitance total disagrees on {net}")
    if expected or ground.keys() != owners.keys():
        raise ValueError("incomplete SPEF annotation")

    names = {pin: f"w{i}" for i, pin in enumerate([*ground, *OPEN_OUTPUTS])}
    lines = [f"Rrc{i} {names[a]} {names[b]} {r}" for i, (a, b, r) in enumerate(resistors)]
    for i, (node, c) in enumerate(ground.items()):
        if c:
            lines.append(f"Cgnd{i} {names[node]} 0 {c * PF}")
    for i, ((a, b, c), records) in enumerate(mutual.items()):
        if len(records) != 2 or len(set(records)) != 2 or set(records) != {owners.get(a), owners.get(b)}:
            raise ValueError(f"mismatched coupling records between {a} and {b}")
        if c:
            lines.append(f"Cmut{i} {names[a]} {names[b]} {c * PF}")
    return names, lines


def circuit():
    """Return cell types and pins, SPICE node names, and passive elements in Ω and F."""
    verilog, spef = inputs()
    cells = inventory(verilog)
    names, lines = network(cells, spef)
    return cells, names, lines
