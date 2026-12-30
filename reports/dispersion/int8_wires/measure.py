"""Read completed transients for the PE1 output-wire intervention."""

import argparse
import csv
from pathlib import Path
import re
import shutil

from wires import (BASE, BITS, BUILD, HERE, INT8, VARIANTS, alter, array_pe, changes, deck_network,
                   digest, inspect, read, require, totals, write)
from surfing.single_rail import check, generic_transient
from surfing.tile.trace import edges, payload_sha256, read_raw


def audit(root, variant, targets):
    """Require the same input words, pulse roots, read edge, topology and cell models."""
    source, original = array_pe.verified(BASE, 1)
    if variant == "original":
        folder, meta = source, original
    else:
        folder = root / variant
        meta = read(folder / "meta.json")
        require(digest(folder / "meta.json") == read(root / "manifest.json")[variant], variant)
        for field in original.keys() - {"sha256"}:
            require(original[field] == meta[field], f"{variant}: changed {field}")
        reference = (source / "run.sp").read_text()
        caps, resistors = changes(reference, targets)
        expected = alter(reference, caps if variant == "c" else caps | resistors)
        require(expected == (folder / "run.sp").read_text(), f"unexpected changes in {variant}")
    for name, sha in meta["sha256"].items():
        require(digest(folder / name) == sha, name)
        if name != "run.sp":
            require(original["sha256"][name] == sha, name)
    log = (folder / "run.log").read_text()
    version, = re.findall(r"^(ngspice-\S+) done$", log, re.M)
    require(not re.search(r"error|warning|aborted", log, re.I), folder)
    time, volts = read_raw(folder / "trace.raw", meta["stop_ps"])
    result = generic_transient.audit(meta, time, volts, meta["read_ps"])
    result["samples_sha256"] = payload_sha256(folder / "trace.raw")
    if variant == "original":
        saved = read(folder / "results.json")
        require(all(saved[k] == v for k, v in result.items()), "baseline audit changed")
    else:
        write(folder / "results.json", result)
    require(result["passed"], f"{variant} {result['diagnostics']}")
    network = deck_network((folder / "run.sp").read_text())
    wire_totals = totals(*network)
    proof = dict(variant=variant, simulator=version, deck_sha256=meta["sha256"]["run.sp"],
                 meta_sha256=digest(folder / "meta.json"), samples_sha256=result["samples_sha256"],
                 log_sha256=digest(folder / "run.log"), read_margin_ps=result["margin_ps"],
                 products=result["observed_words"], samples=result["samples"],
                 changed_elements=meta.get("changed_elements", []),
                 wire_totals=[dict(bit=bit, wire_ff=round(row["ground"] + row["live"], 8),
                                   live_ff=round(row["live"], 8), resistance_ohm=round(row["r"], 7))
                              for bit, row in wire_totals.items()])
    return meta, time, volts, proof


def pulses(variant, meta, time, volts):
    """Check each D aperture and remote read. Keep low slots for guard coverage."""
    supply = meta["supply_v"]
    guard = meta["guard_ps"]
    offset = meta["scalar_launch_ps"]
    launches = meta["launches_ps"]
    read_ps = meta["read_ps"]
    for stage, bank in enumerate(meta["stages"]):
        for pulse in bank["pulses"]:
            relay = "pe1_" + pulse["name"]
            signal = pulse["output"] if stage else pulse["x"]
            e = edges(time, volts[pulse["e"]], .5 * supply)["rise_ps"]
            opening = edges(time, volts[pulse["e"]], .1 * supply)["rise_ps"]
            closing = edges(time, volts[pulse["e"]], .1 * supply)["fall_ps"]
            reset = edges(time, volts[pulse["fast"]], .5 * supply)["fall_ps"]
            x50 = edges(time, volts[pulse["x"]], .5 * supply)
            x90 = edges(time, volts[pulse["x"]], .9 * supply)
            d50 = edges(time, volts[signal], .5 * supply)
            d90 = edges(time, volts[signal], .9 * supply)
            active = 0
            for i, (launch, bit) in enumerate(zip(launches, pulse["values"], strict=True)):
                zero = launch - offset
                aperture = check.settled(time, volts[pulse["d"]], bit, opening[i] - guard,
                                         closing[i] + guard, supply)
                require(aperture is not None, f"{relay} D guard at {i}")
                row = dict(variant=variant, relay=relay, stage=stage, launch=i,
                           bit=pulse.get("output", ""), high=bit, e50_ps=round(e[i] - zero, 3),
                           fast_fall50_ps=round(reset[i] - zero, 3),
                           d_guard_ps=round(min(opening[i] - aperture[0], aperture[1] - closing[i]), 3),
                           x50_ps=None, x90_ps=None, e_to_x50_ps=None, e_to_x90_ps=None,
                           width50_ps=None, receiver50_ps=None, receiver90_ps=None,
                           receiver_wire50_ps=None, read_left_ps=None, read_right_ps=None)
                if bit:
                    up, down = x50["rise_ps"][active], x50["fall_ps"][active]
                    ready = x90["rise_ps"][active]
                    require(e[i] < up < ready < reset[i] < down, relay)
                    row.update(x50_ps=round(up - zero, 3), x90_ps=round(ready - zero, 3),
                               e_to_x50_ps=round(up - e[i], 3), e_to_x90_ps=round(ready - e[i], 3),
                               width50_ps=round(down - up, 3))
                    if stage:
                        receiver = d50["rise_ps"][active]
                        row.update(receiver50_ps=round(receiver - zero, 3),
                                   receiver90_ps=round(d90["rise_ps"][active] - zero, 3),
                                   receiver_wire50_ps=round(receiver - up, 3))
                    active += 1
                if stage:
                    stamp = launch + read_ps
                    stable = check.settled(time, volts[signal], bit, stamp - check.READ_GUARD_PS,
                                           stamp + check.READ_GUARD_PS, supply)
                    require(stable is not None, f"{relay} read guard at {i}")
                    row.update(read_left_ps=round(stamp - stable[0], 3),
                               read_right_ps=round(stable[1] - stamp, 3))
                yield row
            for event in (x50, x90, d50, d90):
                require(len(event["rise_ps"]) == len(event["fall_ps"]) == active, relay)


def summarize(slots):
    """Pool the modified PE1 with the unchanged three traces at common local launch."""
    with (INT8 / "array_pulses.csv").open() as stream:
        other = [r for r in csv.DictReader(stream) if r["pe"] != "1" and r["stage"] == "1"]
    original = {(s["relay"], s["launch"]): s for s in slots if s["variant"] == "original"}
    for variant in ("original", *VARIANTS):
        all_slots = [s for s in slots if s["variant"] == variant]
        outputs = [s for s in all_slots if s["stage"] == 1 and s["high"]]
        require(len(outputs) == 53 and len(all_slots) == 312, variant)
        shifts = {}
        for signal in ("e50", "fast_fall50"):
            field = signal + "_ps"
            shifts[signal] = round(max(abs(s[field] - original[s["relay"], s["launch"]][field])
                                       for s in all_slots), 3)
        for group, rows in (("six", [s for s in outputs if int(s["bit"][1:]) in BITS]),
                            ("pe1", outputs), ("all", outputs + other)):
            result = dict(variant=variant, group=group, highs=len(rows),
                          pe1_d_guard_ps=min(s["d_guard_ps"] for s in all_slots),
                          pe1_read_rail_ps=min(min(s["read_left_ps"], s["read_right_ps"])
                                               for s in all_slots if s["stage"] == 1),
                          pe1_max_e_shift_ps=shifts["e50"], pe1_max_fast_shift_ps=shifts["fast_fall50"])
            for key in ("e50", "x50", "x90", "receiver50", "width50", "e_to_x50"):
                values = [float(s[key + "_ps"]) for s in rows]
                result[key + "_min_ps"] = min(values)
                result[key + "_max_ps"] = max(values)
                result[key + "_span_ps"] = round(max(values) - min(values), 3)
            yield result


def measure(root):
    _, targets = inspect()
    slots, evidence = [], []
    for variant in ("original", *VARIANTS):
        if variant != "original" and not (root / variant / "trace.raw").exists():
            continue
        meta, time, volts, proof = audit(root, variant, targets)
        evidence.append(proof)
        slots.extend(pulses(variant, meta, time, volts))
        print(variant, "passed", "fixed read margin", proof["read_margin_ps"])
    require(len(evidence) == 3, "waiting for the other cuts")
    summary = list(summarize(slots))
    for name, rows in (("slots.csv", slots), ("summary.csv", summary)):
        with (root / name).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    for row in summary:
        print(row["variant"], row["group"], "X50 span", row["x50_span_ps"],
              "X90 span", row["x90_span_ps"], "D50 span", row["receiver50_span_ps"])
    write(root / "evidence.json", dict(cuts=evidence, schedule=meta["schedule"],
                                      fixed_read_ps=meta["read_ps"], source=meta["route_sha256"],
                                      wire_table_sha256=digest(HERE / "wires.csv"),
                                      other_pes_sha256=digest(INT8 / "array_pulses.csv"),
                                      csv_sha256={name: digest(root / name)
                                                  for name in ("slots.csv", "summary.csv")}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    require(root.parent == BUILD.resolve() and root.name.startswith("dispersion-int8-wires-"), root)
    measure(root)
    if args.record:
        for name in ("slots.csv", "summary.csv", "evidence.json"):
            shutil.copyfile(root / name, HERE / name)


if __name__ == "__main__":
    main()
