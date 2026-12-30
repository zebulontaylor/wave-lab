"""Check the two dense placements against the fitted TT pulse model."""

import argparse
import csv
from io import StringIO
import sys

from joins import A, B, GATE, HERE, OUTPUT, WITNESS, graph

sys.path.insert(0, str(HERE.parent / "tree_replay"))
from replay import Design, OFFSETS, PERIOD, Replay


WORDS = [0, 0xFFFFFFFF, 0xDBFAFFBD, WITNESS, 0, 0xFFFFFFFF, 0xF7FF02E7, 0xB7CE99FF]
BRANCHES = (386, 388, 387, 404, 406, 417, 420, 430, 433, 442, 443, 440, 445,
            453, 455, 456, 464, 466, 474)


def dense(mask):
    """Add a common prefix through level 10 and assist every unrelated gate."""
    cone = {OUTPUT}
    for node, gate in reversed(GATE.items()):
        if node in cone and gate["level"] > 11:
            cone.update(gate["args"])
    return frozenset(set(GATE) - cone | mask)


def rows():
    for name, mask in (("A", A), ("B", B)):
        design = Design(name, dense(mask))
        for offset in OFFSETS:
            run = Replay(WORDS, design, offset)
            if run.bad.any() or run.outside.any():
                raise ValueError(f"{name} {offset} ps failed a guard or left the fitted phase range")
            for i, word in enumerate(WORDS):
                pulse = run.witness(OUTPUT, i)
                rise = run.rise[:, i]
                width = run.width[:, i]
                yield dict(mask=name, offset_ps=offset, launch=i, word=f"0x{word:08x}",
                           expected=graph.reference("dot4", word),
                           inputs_453=run.witness(453, i)["pattern"], inputs_474=pulse["pattern"],
                           clipped_nodes=" ".join(str(j) for j in GATE if run.clipped[j, i]),
                           tx_ps=rise[0],
                           **{f"rise_{j}_ps": rise[j] for j in BRANCHES},
                           width_464_ps=width[464], width_466_ps=width[466], width_474_ps=width[474],
                           skew_466_minus_464_ps=rise[466] - rise[464],
                           overlap_474_ps=pulse["overlap_ps"], margin_474_ps=pulse["margin_ps"],
                           delay_474_ps=rise[OUTPUT] - max(rise[464], rise[466]),
                           flight_474_ps=rise[OUTPUT] - rise[0])


def table():
    output = StringIO()
    data = list(rows())
    writer = csv.DictWriter(output, fieldnames=data[0], lineterminator="\n")
    writer.writeheader()
    for row in data:
        writer.writerow({k: f"{v:.6f}" if k.endswith("_ps") else v for k, v in row.items()})
    return output.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate fitted.csv")
    args = parser.parse_args()
    archive = HERE / "fitted.csv"
    data = table()
    if args.write:
        archive.write_text(data)
    elif archive.read_text() != data:
        raise SystemExit("fitted.csv differs from the fitted pulse model")
    print(len(data.splitlines()) - 1, "predictions at", PERIOD, "ps spacing")
