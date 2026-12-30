"""Compare the six long INT8 output routes and prepare two fixed-schedule PE1 cuts."""

import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import math
from pathlib import Path
import re
import shutil
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
INT8 = HERE.parent / "int8"
sys.path.insert(0, str(INT8))
import array_pe
from analyze import ARCHIVE, ARCHIVE_SHA256, require
from array_pe import BUILD, digest, read, write

BASE = BUILD / "dispersion-int8-rb7vgkr3"
BITS = range(6)
VARIANTS = ("c", "rc")


def archived():
    """Verify the routed inputs and recover the exact SPEF and DEF wire sections."""
    evidence = read(INT8 / "array_evidence.json")
    require(digest(ARCHIVE) == ARCHIVE_SHA256, "changed archive")
    with tarfile.open(ARCHIVE) as archive:
        data = {name: archive.extractfile("surf/" + name).read()
                for name in ("routed.v", "routed.spef", "routed.def")}
    for name in ("routed.v", "routed.spef"):
        require(sha256(data[name]).hexdigest() == evidence["route_sha256"][name], name)
    verilog, spef, layout = (data[name].decode() for name in data)
    header, *sections = spef.split("\n*D_NET ")
    require('"PIN_CAP NONE"' in header and "*C_UNIT 1 PF" in header and "*R_UNIT 1 OHM" in header,
            "unexpected SPEF units")
    names = dict(re.findall(r"^(\*\d+) (\w+)$", header, re.M))
    nets = {names[s.split()[0]]: s for s in sections if s.split()[0] in names}
    dbu, = re.findall(r"UNITS DISTANCE MICRONS (\d+)", layout)
    return verilog, nets, names, layout, int(dbu)


def inventory():
    """Check every driver, load and geometric segment against the frozen array."""
    verilog, nets, names, layout, dbu = archived()
    with (INT8 / "relays.csv").open() as stream:
        relays = {r["relay"]: r for r in csv.DictReader(stream)}
    for pe in (1, 3):
        for bit in BITS:
            relay = f"pe{pe}_l1_{18 + bit}"
            net, = re.findall(r"pulse_relay " + relay + r" \(.*?\.X\((\w+)\)", verilog, re.S)
            sink, = re.findall(r"dfxtp_1 (\w+) \(\.D\(" + net + r"\)", verilog)
            section = nets[net]
            terminals = {(names[token], pin, direction)
                         for token, pin, direction in re.findall(r"^\*I (\*\d+):(\w+) ([IO]) ", section, re.M)}
            diodes = {p for p in terminals if p[1] == "DIODE"}
            require(terminals - diodes == {(relay, "X", "O"), (sink, "D", "I")}, net)
            caps, resistors = section.split("\n*CAP\n")[1].split("\n*RES\n")
            fields = [line.split() for line in caps.splitlines()]
            ground = sum(float(f[-1]) * 1000 for f in fields if len(f) == 3)
            coupled = sum(float(f[-1]) * 1000 for f in fields if len(f) == 4)
            resistance = sum(float(l.split()[-1]) for l in resistors.split("\n*END")[0].splitlines())
            wire = ground + coupled
            require(abs(wire - 1000 * float(section.split()[1])) < .0001, net)
            load = float(relays[relay]["load_ff"])
            require(abs(wire + 1.681 + .893 * len(diodes) - load) < .0001, net)
            block, = re.findall(r"^    - " + net + r" .*? ;", layout, re.M | re.S)
            length = 0
            for x, y, x2, y2 in re.findall(
                    r"\( (\d+) (\d+)(?: \d+)? \) \( (\*|\d+) (\*|\d+)(?: \d+)? \)", block):
                length += abs(int(x) - int(x2)) if x2 != "*" else 0
                length += abs(int(y) - int(y2)) if y2 != "*" else 0
            yield dict(pe=pe, bit=bit, net=net, relay=relay, receiver=sink,
                       length_um=length / dbu, resistance_ohm=round(resistance, 7),
                       ground_ff=round(ground, 8), coupled_ff=round(coupled, 8),
                       wire_ff=round(wire, 8), dff_ff=1.681, diode_count=len(diodes),
                       liberty_diode_ff=.893 * len(diodes), spice_diode_ff=.68 * len(diodes),
                       total_sta_ff=load)


def deck_network(text):
    """Trace each wire from X through its resistors to D, including the diode tap."""
    graph = defaultdict(set)
    resistors, caps = {}, {}
    for line in text.splitlines():
        if line.startswith(("Rrc", "Crc")):
            name, a, b, value = line.split()
            if name.startswith("R"):
                graph[a].add(b)
                graph[b].add(a)
                resistors[name] = a, b, float(value)
            else:
                caps[name] = a, b, float(value.removesuffix("f"))
    owner = {}
    for bit in BITS:
        start = f"pin_l1_{18 + bit}_x"
        seen, todo = set(), {start}
        while todo:
            node = todo.pop()
            seen.add(node)
            todo.update(graph[node] - seen)
        require(f"o{bit}" in seen and not seen.intersection(owner), start)
        owner.update({node: bit for node in seen})
    return owner, resistors, caps


def totals(owner, resistors, caps):
    rows = {bit: dict(r=0., ground=0., live=0.) for bit in BITS}
    for a, b, value in resistors.values():
        if a in owner:
            require(owner[a] == owner[b], a)
            rows[owner[a]]["r"] += value
    for a, b, value in caps.values():
        if b == "0" and a in owner:
            rows[owner[a]]["ground"] += value
        elif b != "0":
            for node in (a, b):
                if node in owner:
                    rows[owner[node]]["live"] += value
    return rows


def changes(text, targets):
    """Use PE3's total wire C and R with PE1's distributed topology."""
    owner, resistors, caps = deck_network(text)
    old = totals(owner, resistors, caps)
    scale = {i: targets[3, i]["wire_ff"] / (old[i]["ground"] + old[i]["live"]) for i in BITS}
    new_caps = caps.copy()
    for name, (a, b, value) in caps.items():
        if a in owner and b in owner:
            # A mutual capacitor is one physical element. Both nets see its
            # full value, and a symmetric factor avoids a second scaling pass.
            factor = math.sqrt(scale[owner[a]] * scale[owner[b]])
            new_caps[name] = a, b, value * factor
    live = totals(owner, resistors, new_caps)
    ground = {i: (targets[3, i]["wire_ff"] - live[i]["live"]) / old[i]["ground"] for i in BITS}
    require(all(0 < x < 1 for x in ground.values()), "insufficient grounded C")
    for name, (a, b, value) in caps.items():
        if b == "0" and a in owner:
            new_caps[name] = a, b, value * ground[owner[a]]
    new_r = {name: (a, b, value * targets[3, owner[a]]["resistance_ohm"] / old[owner[a]]["r"])
             for name, (a, b, value) in resistors.items() if a in owner}
    new_c = {name: record for name, record in new_caps.items() if record != caps[name]}
    return new_c, new_r


def alter(text, modifications):
    """Change only the numerical value of selected distributed SPEF elements."""
    lines = []
    for line in text.splitlines(keepends=True):
        name = line.split()[0] if line.strip() else ""
        if name in modifications:
            a, b, value = modifications[name]
            suffix = "f" if name.startswith("C") else ""
            require(line.split()[1:3] == [a, b], name)
            line = f"{name} {a} {b} {value:.12g}{suffix}\n"
        lines.append(line)
    return "".join(lines)


def inspect():
    rows = list(inventory())
    targets = {(r["pe"], r["bit"]): r for r in rows}
    for pe in (1, 3):
        folder, meta = array_pe.verified(BASE, pe)
        text = (folder / "run.sp").read_text()
        owner, resistors, caps = deck_network(text)
        values = totals(owner, resistors, caps)
        for bit in BITS:
            data = targets[pe, bit]
            original = values[bit]
            require(abs(original["r"] - data["resistance_ohm"]) < .0001, data["net"])
            require(abs(original["ground"] + original["live"] - data["wire_ff"]) < .0001, data["net"])
            require(meta["output_load_ff"][f"o{bit}"] == data["dff_ff"], data["net"])
            data["live_coupling_ff"] = round(original["live"], 8)
            data["deck_ground_ff"] = round(original["ground"], 8)
    return rows, targets


def prepare():
    rows, targets = inspect()
    source, meta = array_pe.verified(BASE, 1)
    text = (source / "run.sp").read_text()
    caps, resistors = changes(text, targets)
    root = Path(tempfile.mkdtemp(prefix="dispersion-int8-wires-", dir=BUILD))
    print(root, flush=True)
    for variant in VARIANTS:
        folder = root / variant
        folder.mkdir()
        selected = caps if variant == "c" else caps | resistors
        edited = alter(text, selected)
        for name in meta["sha256"]:
            if name != "run.sp":
                shutil.copyfile(source / name, folder / name)
        deck = folder / "run.sp"
        deck.write_text(edited)
        owner, rs, cs = deck_network(edited)
        values = totals(owner, rs, cs)
        for bit in BITS:
            target = targets[3, bit]
            now = values[bit]
            require(abs(now["ground"] + now["live"] - target["wire_ff"]) < .000001, bit)
            expected_r = targets[1 if variant == "c" else 3, bit]["resistance_ohm"]
            require(abs(now["r"] - expected_r) < .000001, bit)
        changed = dict(meta, sha256={**meta["sha256"], "run.sp": digest(deck)},
                       variant=variant, original_deck_sha256=meta["sha256"]["run.sp"],
                       changed_elements=sorted(selected))
        array_pe.check_meta(changed)
        write(folder / "meta.json", changed)
        print(variant, "edited", len(selected), "wire elements", digest(deck))
    write(root / "manifest.json", {v: digest(root / v / "meta.json") for v in VARIANTS})
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "inventory"))
    args = parser.parse_args()
    if args.action == "prepare":
        prepare()
    else:
        rows, _ = inspect()
        with (HERE / "wires.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
