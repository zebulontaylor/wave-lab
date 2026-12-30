"""Directed transitions for the csa1 carry fork."""

import csv
from pathlib import Path


HERE = Path(__file__).resolve().parent
UPSTREAM = (397, 398, 399, 400, 401, 402, 405, 406, 407, 427, 443, 446, 447,
            448, 449, 454, 456, 457, 458, 459, 460, 462, 473, 474, 475, 476,
            477, 478, 479, 480, 481, 483, 486, 488)
JOINS = (491, 492, 493, 494, 495, 496, 497, 498, 501)


def words():
    """Return consecutive launches with a in bits 0–15 and b in bits 16–31."""
    return (
        0, 0xffffffff, 0,
        0xde5fdfa4, 0xde5fdfac, 0xde5fdfa4,  # a[3], _475_, both receivers
        0xc658a895, 0xc658a89d,              # a[3], _475_, bit 8
        0x78da9c4a, 0x78da944a,              # a[11], _457_, bit 8
        0xff7b7f7e, 0xff7b777e, 0xff7b7f7e,  # a[11], _457_, both receivers
        0xefebdc6d, 0xefe3dc6d, 0xefebdc6d,  # b[3], _477_
        0x9ae6c7ff, 0x9aeec7ff, 0x9ae6c7ff,  # b[3], _476_
        0x89d165c0, 0x89d1e5c0, 0x89d165c0,  # a[15], _492_ only
        0x8e894edd, 0x8e89cedd,              # a[15], _491_ only
        0xfe58f6e6, 0xfe58f6ee,              # a[3], _492_ and _493_
        0xea48ffc7, 0xea48ffcf,              # a[3], _491_, _492_ and _493_
        0x5d18e819, 0x1389ff89, 0x4e4c2e36, 0x09c9fbea,
    )


def gate(kind, inputs):
    """Evaluate the combinational cells used by csa1 on Boolean inputs."""
    bits = [inputs[pin] ^ pin.endswith("_N") for pin in sorted(inputs)]
    name = kind.split("_")[0]
    if name == "clkinv":
        return not bits[0]
    if name == "maj3":
        return sum(bits) >= 2
    if name.startswith(("and", "nand")):
        return all(bits) ^ name.startswith("n")
    if name.startswith(("or", "nor")):
        return any(bits) ^ name.startswith("n")
    if name.startswith(("xor", "xnor")):
        return (sum(bits) % 2 == 1) ^ name.startswith("xn")

    a, b, c, *rest = bits
    if name == "a21oi":
        return not (a and b or c)
    if name == "a22oi":
        return not (a and b or c and rest[0])
    if name == "a31oi":
        return not (a and b and c or rest[0])
    if name == "o21ai":
        return not ((a or b) and c)
    if name == "o211ai":
        return not ((a or b) and c and rest[0])
    if name == "o22a":
        return (a or b) and (c or rest[0])
    if name == "o32ai":
        return not ((a or b or c) and any(rest))
    raise ValueError(f"unknown csa1 cell {kind}")


def settled(cells, word):
    """Evaluate every data net and check all ten receiver D pins."""
    nets = {}
    for kind, pins in cells.values():
        if kind == "dfxtp_1" and pins["D"].startswith(("a[", "b[")):
            port = pins["D"]
            index = int(port[2:-1]) + 16 * (port[0] == "b")
            nets[pins["Q"]] = (word >> index) & 1

    # The archived route lists its 252 data gates in dependency order.
    for inst, (kind, pins) in cells.items():
        if not inst.startswith("_") or kind == "dfxtp_1":
            continue
        output, = pins.keys() & {"X", "Y"}
        inputs = {pin: nets[net] for pin, net in pins.items() if pin != output}
        nets[pins[output]] = int(gate(kind, inputs))

    total = sum(((word >> i) & 15) * ((word >> (i + 16)) & 15) for i in range(0, 16, 4))
    received = sum(nets[cells[f"_{502 + i}_"][1]["D"]] << i for i in range(10))
    if received != total:
        raise ValueError(f"{word:08x} gives {received} at the receivers, expected {total}")
    return nets, total


def reference(cells, word):
    """Select the internal pins that distinguish the directed transitions."""
    nets, total = settled(cells, word)
    row = {"word": f"{word:08x}", "sum": total}
    for number in UPSTREAM + JOINS:
        inst = f"_{number}_"
        for pin, net in cells[inst][1].items():
            if number in JOINS or pin in ("X", "Y"):
                row[f"{inst}/{pin}"] = nets[net]
    for inst in ("_510_", "_511_"):
        row[f"{inst}/D"] = nets[cells[inst][1]["D"]]
    return row


def rows():
    import wiring

    verilog, _ = wiring.inputs()
    cells = wiring.inventory(verilog)
    return [dict(launch=i, **reference(cells, word)) for i, word in enumerate(words())]


if __name__ == "__main__":
    records = rows()
    with (HERE / "vectors.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=records[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
