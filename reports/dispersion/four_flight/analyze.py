"""Measure four-wave arrival windows from the saved TT 1500 ps gate runs."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PHYS = HERE.parents[3] / "wave-physical"
VCS = PHYS / "build/vcs"
REPORT = HERE.parents[1] / "four_wave/data"
COMPILER = HERE.parent / "compiler"
sys.path.insert(0, str(PHYS / "pareto/gate"))
from check_depth import filled, intermediates, pins, stimulus_hash
from gate import trial
from gate.elastic.prepare import clock_to_q
from preflight import digest, require

CASE = "tt_1500"
T = 1_500_000
FIRST = pins.FIRST_SOURCE_FS
WORDS = 10_000
DOTS = ("00", "01", "10", "11")


def graph():
    """Associate each midpoint register with its driver in the uncut dot."""
    with (COMPILER / "nodes.csv").open() as f:
        nodes = {n["node"]: n for n in csv.DictReader(f)}
    with (COMPILER / "assignments.csv").open() as f:
        cut = {r["registers"]: r["node"] for r in csv.DictReader(f)
               if r["variant"] == "pipe2d" and r["registers"]}
    require(set(cut) == {f"m1_{i}" for i in range(21)}, "unexpected compiler cut")
    return nodes, cut


def mapping(info, cells, nodes, cut):
    """Keep the physical pin net and the signal before any inserted delay chain."""
    actual = trial.interface(info["top"], cells)
    for bank in ("launches", "middles", "captures"):
        require(actual[bank] == info[bank], f"changed {bank} order")
    drivers = {net: name for name, (_, ports) in cells.items()
               for port, net in ports.items() if port in ("Q", "X", "Y")}
    result = {}
    for i, name in enumerate(info["launches"]):
        ports = cells[name][1]
        group = i // 16
        dots = DOTS[2 * group:2 * group + 2] if group < 2 else DOTS[group - 2::2]
        result[name] = dict(bank="launch_q", dot=" ".join(dots), bit=i, global_bit=i,
                            pin=name + "/Q", net=ports["Q"], source_net=ports["Q"],
                            signal=ports["D"], depth=0, edge=0)
    for bank, width, edge in (("middles", 21, 2), ("captures", 10, 4)):
        for i, name in enumerate(info[bank]):
            # MID indexes the manifest's lexicographic order, not the numeric suffix.
            index = int(name.split("_")[1]) if bank == "middles" else i
            dot, bit = DOTS[index // width], index % width
            ports = cells[name][1]
            net = source = ports["D"]
            while drivers[source].startswith("wp_delay_"):
                source = cells[drivers[source]][1]["A"]
            if bank == "middles":
                node = cut[f"m1_{bit}"]
                require(drivers[source] == "d" + dot + node, f"wrong driver for {name}")
                signal = nodes[node]["signal"]
            else:
                require(name.startswith("d" + dot + "_"), f"wrong capture dot for {name}")
                node = name[3:]
                signal = ports["Q"]
            result[name] = dict(bank="mid_d" if bank == "middles" else "out_d",
                                dot=dot, bit=bit, global_bit=index, pin=name + "/D",
                                net=net, source_net=source, signal=signal,
                                depth=int(nodes[node]["depth"]), edge=edge)
    require(len({r["net"] for r in result.values()}) == len(result), "repeated pin net")
    return result


def load_run(archive):
    """Recheck the staged inputs, stimulus, clocks, receiver traces and bank reports."""
    run = VCS / archive["run"]
    info = pins.read(run / "manifest.json")
    saved = pins.read(run / "pin_checks.json")[CASE]
    reference = archive[CASE]
    depth = info["depth"]
    require(saved["passed"] and saved["words"] == info["words"] == WORDS
            and saved["expected_latency"] == 4 and depth["trial"] == archive["trial"]
            and depth["phase_ps"] == archive["offset_ps"] == 0
            and depth["middle_stages"] == [2] * len(info["middles"])
            and len(info["middles"]) == (84 if archive["trial"] == "fw4_mid21" else 0)
            and ["tt", 1500, 4] in pins.read(run / "cases.json"), f"wrong case in {run}")
    require("Log transfer exit code 0, validation exit code 0" in (run / "summary.log").read_text(),
            f"failed validation in {run}")
    hashes = {name: digest(run / name) for name in reference["hashes"]}
    require(hashes == saved["sha256"] == reference["hashes"], f"changed case files in {run}")
    pins.check_hashes(run, info, hashes, [("tt", 1500, 4)])
    for name in ("routed.v", "gate_tb.sv", "cells.v"):
        require(digest(run / name) == info["sha256"][name], f"changed {name} in {run}")
    sdf = (run / "tt.sdf").read_text()
    require(digest(run / "tt.sdf") == reference["sdf"] == info["annotation"]["tt"]["sdf_sha256"],
            f"changed SDF in {run}")
    names = info["launches"] + info["middles"] + info["captures"]
    clocks = pins.clock_insertions(sdf, names)
    cq = clock_to_q(sdf)
    require(cq.keys() == clocks.keys(), f"incomplete clock-to-Q paths in {run}")
    timing = pins.read(run / "timing.json")
    corner, = [c for c in timing["corners"] if c["name"].startswith("tt_")]
    rows = {r["name"]: r for r in corner["endpoints"]}
    uncertainty = timing["uncertainty_ps"]
    check = dict(passed=True, pins={})
    pins.check_case(run, CASE, 1500, 4, info, rows, uncertainty, clocks, check)
    require(check["passed"] and check["pins"] == saved["pins"], f"changed receiver logs in {run}")
    lines = (run / f"{CASE}.log").read_text().splitlines()
    fill = filled(lines, info, clocks, T, 4)
    require(fill == saved["fill"] and fill["overlap_fs"] == reference["overlap_fs"] > 0,
            f"wrong fill witness in {run}")
    mid = intermediates(lines, info, clocks, rows, uncertainty, T)
    require(mid == saved["midpoints"] == reference["midpoint"], f"wrong bank report in {run}")
    stimulus = run / f"{CASE}_stimulus.log"
    expected_hash, mismatches = stimulus_hash(info, clocks, T)
    require(digest(stimulus) == expected_hash == saved["stimulus_sha256"]
            and mismatches == saved["other_epoch_mismatches"], f"wrong stimulus in {run}")
    words = [line.split()[3:] for line in stimulus.read_text().splitlines()]
    return run, info, clocks, cq, rows, uncertainty, lines, words


def extents(events):
    """Measure source-relative times for events in their assigned capture intervals."""
    first, last = min(events), max(events)
    return dict(kind="events", earliest_lo_fs=first[0], earliest_hi_fs=first[0],
                latest_lo_fs=last[0], latest_hi_fs=last[0], first_word=first[1],
                last_word=last[1], events=len(events))


def receiver_events(path, first_capture):
    """Keep every D transition in the open interval before a checked local edge."""
    events = []
    with path.open() as f:
        for line in f:
            if line.startswith("D "):
                time = int(line.split()[1])
                word = (time - first_capture) // T + 1
                if 0 <= word < WORDS:
                    require(time != first_capture + (word - 1) * T, f"edge collision in {path}")
                    events.append((time - FIRST - word * T, word))
    return events


def midpoint_bounds(clock, setup, hold, limits):
    """Invert the two minimal slacks with unknown winning polarities."""
    before = [m[0] for m in limits]
    after = [m[1] for m in limits]
    # The hold check measures from edge n+1, the setup check from edge n+2.
    early = clock + T + hold
    late = clock + 2 * T - setup
    require(early + min(after) <= late - min(before), "inconsistent midpoint margins")
    return dict(kind="slack_bounds", earliest_lo_fs=early + min(after),
                earliest_hi_fs=early + max(after), latest_lo_fs=late - max(before),
                latest_hi_fs=late - min(before), first_word=None, last_word=None, events=None)


def measure(archive, stream, nodes, cut):
    run, info, clocks, cq, rows, uncertainty, lines, words = load_run(archive)
    cells = trial.inventory((run / "routed.v").read_text())
    mapped = mapping(info, cells, nodes, cut)
    case = dict(layout=archive["trial"], stream=stream)
    for name, row in mapped.items():
        row.update(case, clock_fs=clocks[name], setup_slack_fs=None, hold_slack_fs=None)
    launch = {n: [] for n in info["launches"]}
    for line in lines:
        if line.startswith("FILL "):
            bit, word, time, level = map(int, line.split()[1:])
            name = info["launches"][bit]
            offset = time - FIRST - word * T
            require(offset == clocks[name] + cq[name][1 - level], f"wrong Q timing on {name}")
            launch[name].append((offset, word))
        if line.startswith("MID "):
            index, _, _, _, setup, hold = map(int, line.split()[1:])
            name = info["middles"][index]
            limits = [[1000 * max(0, rows[f"{name}/D:{edge}"][side + "_ps"] + uncertainty)
                       for side in ("setup", "hold")] for edge in ("rise", "fall")]
            mapped[name].update(midpoint_bounds(clocks[name], setup, hold, limits),
                                setup_slack_fs=setup, hold_slack_fs=hold)
    for name, events in launch.items():
        mapped[name].update(extents(events))
    output = {}
    for bit, name in enumerate(info["captures"]):
        path = run / f"{CASE}_bit{bit}_events.log"
        output[name] = receiver_events(path, FIRST + 4 * T + clocks[name])
        mapped[name].update(extents(output[name]))
    witness = []
    for word in range(4):
        origin = FIRST + word * T
        q = [(t + origin, name + "/Q") for name, events in launch.items()
             for t, n in events if n == word]
        d = [t + origin for events in output.values() for t, n in events if n == word]
        mid = [origin + 2 * T + clocks[name] for name in info["middles"]]
        out = [origin + 4 * T + clocks[name] for name in info["captures"]]
        witness.append(dict(**case, word=word, source_fs=origin, launch_q_first_fs=min(q)[0],
                            launch_q_last_fs=max(q)[0], last_q_pin=max(q)[1],
                            mid_clock_first_fs=min(mid, default=None), mid_clock_last_fs=max(mid, default=None),
                            out_d_first_fs=min(d), out_d_last_fs=max(d), out_clock_first_fs=min(out),
                            out_clock_last_fs=max(out), overlap_fs=None))
    witness[3]["overlap_fs"] = witness[0]["out_clock_first_fs"] - witness[3]["launch_q_last_fs"]
    require(witness[3]["overlap_fs"] == archive[CASE]["overlap_fs"], "wrong fill overlap")
    relaunch = []
    for name in sorted(info["middles"], key=lambda n: mapped[n]["global_bit"]):
        rise, fall = cq[name]
        row = mapped[name]
        edge = 2 * T + clocks[name]
        relaunch.append(dict(dot=row["dot"], bit=row["bit"], pin=name + "/Q", net=cells[name][1]["Q"],
                             signal=row["signal"], clock_fs=clocks[name], cq_rise_fs=rise, cq_fall_fs=fall,
                             rise_fs=edge + rise, fall_fs=edge + fall))
    ordered = sorted(mapped.values(), key=lambda r: (r["edge"], r["global_bit"]))
    return ordered, witness, relaunch, words


def summary(rows):
    """Bound the union of all pin windows, counting each shared launch once per group."""
    for bank in ("launch_q", "mid_d", "out_d"):
        selected = [r for r in rows if r["bank"] == bank]
        if not selected:
            continue
        for dot in ("all", *DOTS):
            group = [r for r in selected if dot == "all" or dot in r["dot"].split()]
            first = group[0]
            low = min(r["earliest_lo_fs"] for r in group)
            high = min(r["earliest_hi_fs"] for r in group)
            start = max(r["latest_lo_fs"] for r in group)
            end = max(r["latest_hi_fs"] for r in group)
            yield dict(layout=first["layout"], stream=first["stream"], bank=bank, dot=dot,
                       kind=first["kind"], pins=len(group), earliest_lo_fs=low, earliest_hi_fs=high,
                       latest_lo_fs=start, latest_hi_fs=end, spread_lo_fs=start - high,
                       spread_hi_fs=end - low)


def tables():
    archive = pins.read(REPORT / "simulation.json")
    nodes, cut = graph()
    records, witness, results, relaunch, matched = [], [], [], [], {}
    sources = dict(period_fs=T, first_source_fs=FIRST, words=WORDS, cases={})
    for layout in ("mid21", "direct"):
        for stream, suffix in (("standard", "target"), ("stress", "stress")):
            key = layout + "_" + suffix
            case = archive[key]
            rows, fill, q, words = measure(case, stream, nodes, cut)
            require(matched.setdefault(stream, words) == words, f"different {stream} input words")
            if q:
                require(not relaunch or q == relaunch, "different midpoint Q annotations")
                relaunch = q
            records.extend(rows)
            witness.extend(fill)
            results.extend(summary(rows))
            run = VCS / case["run"]
            paths = [run / f"{CASE}_bit{i}_events.log" for i in range(40)]
            files = [f"{CASE}.log", f"{CASE}_stimulus.log", "pin_checks.json", "routed.v",
                     "tt.sdf", "gate_tb.sv", "timing.json", "manifest.json", "cases.json"]
            sources["cases"][key] = dict(run=run.name, sha256={name: digest(run / name) for name in files},
                                         receiver_sha256=[digest(path) for path in paths])
    require(matched["standard"][:16] == matched["stress"][:16]
            and matched["standard"] != matched["stress"], "incorrect stream pairing")
    return dict(pins=records, witness=witness, summary=results, relaunch=relaunch), sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare against the saved tables")
    parser.add_argument("--out", type=Path, default=HERE)
    args = parser.parse_args()
    data, sources = tables()
    output = {"sources.json": json.dumps(sources, indent=2) + "\n"}
    for name, rows in data.items():
        text = StringIO()
        writer = csv.DictWriter(text, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        output[name + ".csv"] = text.getvalue()
    if args.check:
        for name, contents in output.items():
            require((args.out / name).read_text() == contents, f"changed {name}")
    else:
        args.out.mkdir(parents=True, exist_ok=True)
        for name, contents in output.items():
            (args.out / name).write_text(contents)
    print(f"{len(data['pins'])} pin records, {len(data['witness'])} fill words, {len(data['summary'])} windows")


if __name__ == "__main__":
    main()
