"""Measure launch sensitivity on the dot4 graph with aligned nominal arrivals."""

import argparse
from collections import Counter
import csv
from io import StringIO
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "wave-array/surfing"))
import graph
import patterns


DOT = graph.build("dot4")
GATE = {node["id"]: node for node in DOT["nodes"]}
OUTPUT = DOT["outputs"][8]
WITNESS = 0x4E4C2E36
A = {426, 428, 429, 430, 431, 455, 456}
B = (A - {430}) | {433}


def paths(mask):
    """Count structural paths to bit 8 by input ID and number of assists."""
    counts = {i: Counter({(i, 0): 1}) for i in DOT["inputs"]}
    for node, gate in GATE.items():
        result = Counter()
        for pin in gate["args"]:
            for (source, assists), count in counts[pin].items():
                result[source, assists + (node in mask)] += count
        counts[node] = result
    return counts[OUTPUT]


def settle(word):
    """Choose the active rail at each gate before applying timing shifts."""
    bits = [(word >> i) & 1 for i in DOT["inputs"]]
    for gate in DOT["nodes"]:
        values = [bits[i] for i in gate["args"]]
        match gate["op"]:
            case "sbuf":
                value, = values
            case "sand":
                value = min(values)
            case "sxor":
                value = sum(values) % 2
            case "smaj":
                value = int(sum(values) >= 2)
            case _:
                raise ValueError(gate["op"])
        bits.append(value)
    result = sum(bits[i] << n for n, i in enumerate(DOT["outputs"]))
    if result != graph.reference("dot4", word):
        raise ValueError(f"Incorrect result for {word:08x}")
    return bits


def shifts(bits, mask, launch, gain):
    """Propagate signed offsets. A fork sends the same event to both loads."""
    times = list(launch)
    for node, gate in GATE.items():
        if gate["op"] == "smaj":
            agreeing = [times[i] for i in gate["args"] if bits[i] == bits[node]]
            trigger = sorted(agreeing)[1]
        else:
            # Both rails of the dual-rail AND require both operands.
            trigger = max(times[i] for i in gate["args"])
        times.append(trigger * gain if node in mask else trigger)
    return times


def cases():
    output = StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("word", "sum", "inputs_453", "mask", "launch", "gain",
                     "shift_464", "shift_466", "skew_466_minus_464", "shift_474"))
    for word in [WITNESS, *patterns.directed("dot4")]:
        bits = settle(word)
        vote = "".join(str(bits[i]) for i in GATE[453]["args"])
        launches = {"early": [-1] * 32, "late": [1] * 32}
        if word == WITNESS:
            launches["bit2_late"] = [1 if i == 2 else -1 for i in DOT["inputs"]]
        for label, mask in (("A", A), ("B", B)):
            for launch, offsets in launches.items():
                t = shifts(bits, mask, offsets, 0.5)
                writer.writerow((f"0x{word:08x}", graph.reference("dot4", word), vote,
                                 label, launch, 0.5, t[464], t[466], t[466] - t[464], t[OUTPUT]))
    return output.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate cases.csv")
    args = parser.parse_args()
    for label, mask in (("A", A), ("B", B)):
        counts = Counter()
        for (_, k), count in paths(mask).items():
            counts[k] += count
        print(label, "paths with 0, 1, 2 assists", counts[0], counts[1], counts[2])
    archive = HERE / "cases.csv"
    data = cases()
    if args.write:
        archive.write_text(data)
    elif archive.read_text() != data:
        raise SystemExit("cases.csv differs from the graph calculation")
    print(len(data.splitlines()) - 1, "cases")
