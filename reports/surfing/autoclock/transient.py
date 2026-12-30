"""Drive the registered sums[0] cone from two CAE-calibrated, gated bursts."""

import argparse
import json
import sys
from pathlib import Path

if __package__:
    from . import check, stage
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from autoclock import check, stage

from clocking import burst
from surfing.sync import cone, registered
from surfing.tile import run


def operands(index, count):
    """Start with the same directed words as the synchronous tile."""
    words = list(registered.WORDS["tile"])
    x = 0x6130_2b00 + index
    while len(words) < count:
        x = (x * 6364136223846793005 + 1442695040888963407) % (1 << 64)
        words.append(x)
    # Force an observable change across restart, after three held tail words.
    words[count-1] = 0 if index else (1 << 32) | 1
    return words[:count]


def schedule(epochs):
    """Translate complete active windows without changing their relative edge times."""
    first, second = epochs
    period = first["period_ps"]
    raw, launch, changes, words = [], [], [], []
    offset = 0
    for i, row in enumerate(epochs):
        t = period*1000
        # Preserve two blocked pulses on either side of each gated burst.
        start, stop = row["first_launch_fs"] - 2*t, row["drain_fs"] + 2*t
        source = [row["first_raw_fs"] + j*t for j in range(row["raw_count"])]
        if start not in source or stop not in source or (row["period_ps"], row["high_ps"]) != (
                period, first["high_ps"]):
            raise ValueError("incomplete or inconsistent raw clock window")
        shift = offset + period - start//1000
        pulses = [v//1000 + shift for v in source if start <= v <= stop]
        raw.extend(pulses)
        launch.extend(pulses[2:-2])
        changes.extend([[v//1000+shift, a, b] for v, a, b in row["bridge_changes"]])
        stream = operands(i, row["launches"])
        words.extend(stream + [stream[-1]]*3)
        offset = launch[-1] + 4*period
    if len(launch) != len(words):
        raise ValueError("bridge drain does not match the three tail words")
    gap = second["first_launch_fs"] - first["drain_fs"]
    return dict(period_ps=period, high_ps=first["high_ps"], words=words, raw_ps=raw,
                launch_ps=launch, changes=changes, useful=[b["launches"] for b in epochs],
                source_gap_ps=gap//1000, replay_gap_ps=launch[first["launches"]+3]-launch[first["launches"]+2],
                stop_ps=offset)


def ramp(pin, initial, transitions, limits, vdd):
    # STA reports 20–80% slew. Center each full ramp on its latest arrival.
    delay, half = limits["arrival_ps"], limits["slew_ps"] / 1.2
    values = [f"0 {vdd*initial}"]
    for time, value in transitions:
        if value == initial:
            continue
        center = time + delay
        values.append(f"{center-half}p {vdd*initial} {center+half}p {vdd*value}")
        initial = value
    return f"V{pin} {pin} 0 pwl({' '.join(values)})"


def design(tag, epochs):
    plan = schedule(epochs)
    period, high, words = plan["period_ps"], plan["high_ps"], plan["words"]
    point = stage.screen.read(stage.screen.HERE/"gate.json")["ss_trim" if tag == "ss" else tag]
    if (period, high) != (point["period_ps"], point["period_ps"]//2+point["high_bias_ps"]):
        raise ValueError("missing STA at selected period and duty")
    # The cone fixture appends two held words. Its physical banks, spines,
    # launch network and arithmetic are unchanged. Replace only the sources.
    d = cone.circuit(tag, period, direct=False, words=words[:-2])
    vdd = d["supply_v"]
    lines = ['.include "gate.spice"', *burst.GATE_LINES,
             run.sweep.source("raw", "raw 0", plan["raw_ps"], high, [vdd]*len(plan["raw_ps"])),
             ".save v(raw) v(permit) v(launch_enable) v(drained)"]
    for i, pin in enumerate(("launch_enable", "drained")):
        changes = [(entry[0], entry[i+1]) for entry in plan["changes"]]
        lines.append(ramp(pin, i, changes, point["sta"][pin], vdd))
    deck = d["deck"]
    current = d["source"]
    if current["words"] != words:
        raise ValueError("unexpected receiver flush sequence")
    old = run.stimuli(range(64), words, [period*(j+1) for j in range(len(words))], period, vdd)
    new = run.stimuli(range(64), words, plan["launch_ps"], period, vdd)
    edits = [(old[0], "\n".join(lines)), (f" {current['stop_ps']}p 0 ", f" {plan['stop_ps']}p 0 ")]
    for bit, (a,b) in enumerate(zip(old[2:], new[2:], strict=True)):
        edits.append(tuple(x.replace(f" d{bit} 0 ", f" ext{bit} 0 ") for x in (a,b)))
    for start, replacement in edits:
        if deck.count(start) != 1:
            raise ValueError(f"missing or ambiguous source {start[:50]}")
        deck = deck.replace(start, replacement)
    d.update(deck=deck, source=plan, useful=sum(plan["useful"]))
    return d


def from_cae(logs):
    name = json.loads((logs / "manifest.json").read_text())["name"]
    measured = check.check(stage.LAB/"build/autoclock"/name, logs)
    if (measured != json.loads((logs/"autoclock.json").read_text())
            or not (logs/"summary.log").read_text().endswith("Log transfer exit code 0, validation exit code 0\n")):
        raise ValueError("run needs a clean CAE validation and unchanged controller trace")
    return measured


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", choices=stage.TAGS)
    parser.add_argument("logs", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    case = from_cae(args.logs)["cases"][args.tag]
    d = design(args.tag, case["bursts"])
    args.out.mkdir(parents=True)
    (args.out / "schedule.json").write_text(json.dumps(d["source"], indent=2)+"\n")
    burst.stage(args.out)
    print(args.out, d["source"]["useful"], "useful words", flush=True)
    registered.simulate(d, args.out)
