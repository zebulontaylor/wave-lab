"""Check storage timing against each launch bank and summarize receiver traces."""
import csv
import gzip
import io
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ARITHMETIC = HERE.parents[1] / "arithmetic"
sys.path.insert(0, str(ARITHMETIC))
import gate_run

MAIN = {"csa5": 0, "csax_low3": 3, "csax_low": 4}
WITNESS = "csax_latchleanpad"
FIX = "csax_latchleanfix"
MIXED = ("csax_fall", "csax_fallpad", "csax_latch", "csax_latchpad",
         "csax_latchlean", WITNESS, FIX)
PERIOD = {"tt": 3200, "ff": 2000, "ss": 12800}
MARGIN = 20


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load():
    snapshot = HERE / "timing.json.gz"
    sources = json.loads((HERE / "sources.json").read_text())
    require(gate_run.digest(snapshot) == sources["snapshot"], "timing archive changed")
    return json.loads(gzip.decompress(snapshot.read_bytes())), sources["layouts"]


def endpoints(variant, corner, ranges):
    period = PERIOD[corner["name"][:2]]
    pins = {p["name"]: p for p in corner["endpoints"]}
    n = MAIN[variant]
    require(len(pins) == len(corner["endpoints"]) == 2 * (10 + n), "endpoint inventory")
    for stage, count in (("store", n), ("output", 10)):
        for bit in range(count):
            pin = f"store_{bit}/D" if stage == "store" else f"_{502+bit}_/D"
            start = int(stage == "output" and bit < n)
            end = 1 if stage == "store" else 2
            cycles = end - start
            edges = [pins[f"{pin}:{edge}"] for edge in ("rise", "fall")]
            lower = max(p["late_ps"] + p["setup_ps"] + MARGIN for p in edges)
            upper = min(p["early_ps"] - p["hold_ps"] - MARGIN for p in edges)
            early, late = [v + start * period for v in ranges[pin]]
            yield dict(variant=variant, bit=bit, stage=stage, pin=pin, period_ps=period,
                       launch_cycle=start, capture_cycle=end, early_ps=early, late_ps=late,
                       span_ps=late - early, earliest_capture_ps=start * period + lower,
                       latest_capture_ps=(start + 1) * period + upper,
                       setup_slack_ps=cycles * period - lower,
                       hold_slack_ps=upper - (cycles - 1) * period,
                       min_period_ps=(lower + cycles - 1) // cycles,
                       max_period_ps=upper if cycles == 2 else None)


def window(variant, tag, paths, layout, data):
    setup = max(paths, key=lambda p: p["min_period_ps"])
    wave = [p for p in paths if p["max_period_ps"] is not None]
    hold = min(wave, key=lambda p: p["max_period_ps"])
    fixed = [p["hold_slack_ps"] for p in paths if p["max_period_ps"] is None]
    internal = data["internal"]
    require(len(internal) == 252 + layout["delay_cells"], "incomplete internal coverage")
    guard = max(hi - lo for lo, hi in internal.values()) + 2 * MARGIN
    pulse = data["pulse_floor_ps"]
    lower = max(setup["min_period_ps"], guard, pulse)
    upper = hold["max_period_ps"]
    feasible = lower <= upper and min(fixed, default=0) >= 0
    results = [p for p in paths if p["stage"] == "output"]
    early = min(p["early_ps"] for p in results)
    late = max(p["late_ps"] for p in results)
    return dict(variant=variant, corner=tag, registers=MAIN[variant], delay_cells=layout["delay_cells"],
                area_um2=layout["area_um2"], min_period_ps=lower, max_period_ps=upper,
                feasible=feasible, setup_pin=setup["pin"], hold_pin=hold["pin"],
                internal_floor_ps=guard, pulse_floor_ps=pulse, period_ps=PERIOD[tag],
                setup_slack_ps=min(p["setup_slack_ps"] for p in paths),
                hold_slack_ps=min(p["hold_slack_ps"] for p in paths),
                early_ps=early, late_ps=late, span_ps=late - early,
                max_pin_span_ps=max(p["span_ps"] for p in results))


def stages(variant):
    """List the required rise and fall checks for each bit's storage choice."""
    for bit in range(10):
        for edge in ("rise", "fall"):
            store = f"store_{bit}/D:{edge}"
            pin = f"_{502+bit}_/D:{edge}"
            if bit < MAIN.get(variant, 4):
                yield "low", store, 1
                yield "output", pin, 1
            elif variant in MAIN:
                yield "wave", pin, 2
            else:
                yield "high", store, 1.5
                if "latch" in variant:
                    yield "open", pin, 1
                    yield "through", pin, 2
                else:
                    yield "output", pin, 0.5


def phase(variant, layout, corners):
    """Use exact duty fractions when converting a falling edge into ps."""
    expected = sorted(stages(variant))
    for tag, data in corners.items():
        period = data["period_ps"]
        rows = data["checks"]
        require(sorted((r["path"], r["pin"], r["cycles"]) for r in rows) == expected,
                "incomplete storage checks")
        for duty in (45, 50, 55):
            saved = data[f"duty_{duty}"]
            floors = [saved["pulse_floor_ps"], data["internal_floor_ps"]]
            ceilings, setup, hold = [], [], []
            for row in rows:
                # Rising stores have one cycle on each side. A high latch
                # can drive Q on opening or after a later change at D.
                cycles = row["cycles"]
                fraction = {1: 100, 1.5: 100 + duty, 0.5: 100 - duty, 2: 200}[cycles]
                lower = row["setup_ps"] * 100
                floors.append((lower + fraction - 1) // fraction)
                setup.append((period * fraction - lower) // 100)
                require((row["hold_ps"] is None) == (row["path"] == "through"), "hold coverage")
                if row["hold_ps"] is None:
                    continue
                upper = row["hold_ps"] * 100
                hold.append((upper - period * (fraction - 100)) // 100)
                if fraction > 100:
                    ceilings.append(upper // (fraction - 100))
                elif fraction < 100:
                    floors.append(-(upper // (100 - fraction)))
                else:
                    require(upper >= 0, "period-independent hold failure")
            lo, hi = max(floors), min(ceilings)
            require(saved["min_period_ps"] == lo and saved["max_period_ps"] == hi,
                    f"{variant} {tag} {duty}% bounds")
            if duty == 50:
                require((min(setup), min(hold)) == (data["setup_slack_ps"], data["hold_slack_ps"]),
                        f"{variant} {tag} slack")
            yield dict(variant=variant, corner=tag, duty_pct=duty, delay_cells=layout["delay_cells"],
                       area_um2=layout["area_um2"], min_period_ps=lo, max_period_ps=hi,
                       feasible=lo <= hi, setup_pin=saved["setup_pin"], hold_pin=saved["hold_pin"],
                       pulse_floor_ps=saved["pulse_floor_ps"], internal_floor_ps=data["internal_floor_ps"],
                       period_ps=period, setup_slack_ps=min(setup), hold_slack_ps=min(hold))


def check_gate(variant, timing, layout):
    path = ARITHMETIC / "gates/csa5.json" if variant == "csa5" else HERE / f"{variant}.json"
    require(gate_run.digest(path) == layout["gate_sha256"], "gate archive changed")
    run = json.loads(path.read_text())
    # The common pin checker covers only output flops. The mixed-edge
    # experiments have a second set of traces at the storage inputs.
    outputs = [{**c, "endpoints": [p for p in c["endpoints"] if p["name"].startswith("_")]}
               for c in timing["corners"]]
    gate_run.verify(run, {**layout, "endpoints": 10}, {**timing, "corners": outputs})
    if variant in MIXED:
        require(gate_run.json_digest(run["midpoints"]) == run["evidence"]["midpoints.json"],
                "midpoint evidence changed")
    for key, case in run["cases"].items():
        tag, period = key.split("_")
        require(case["expected_latency"] == 2 and case["passed"] and
                all(case["pins"][f"_{502+i}_/D"]["bit"] == i for i in range(10)), key)
        if variant in MIXED:
            for i in range(10):
                pin = run["midpoints"][key][f"store_{i}/D"]
                step = int(period) * 1000
                insertion = pin["rise_insertion_fs" if i < 4 else "fall_insertion_fs"]
                first = 50_001_000 + insertion + step + (0 if i < 4 else step // 2)
                require(pin["captures"] == 10000 and pin["first_capture_fs"] == first and
                        pin["last_capture_fs"] == first + 9999 * step, "midpoint capture index")
                expected = {"CLK"} if i < 4 else {"D", "GATE"} if "latch" in variant else {"CLK_N"}
                require(expected <= pin["q_events_by_path"].keys(), "unexercised storage path")
        yield dict(variant=variant, corner=tag, period_ps=int(period), cycles=2,
                   words=case["words"], pins=len(case["pins"]),
                   one_cycle_mismatches=case["launch"]["other_epoch_mismatches"],
                   passed=True, first_bad_launch=None, first_bad_bit=None)


def witness(tables, variant, layout, record):
    """Replay the same SS transition relative to each local latch closing edge."""
    prefix = "fixed_" if variant == FIX else ""
    timing = record["timing"]
    outputs = [{**c, "endpoints": [p for p in c["endpoints"] if p["name"].startswith("_")]}
               for c in timing["corners"]]
    high, = [p for p in timing["corners"][2]["endpoints"] if p["name"] == "store_4/D:rise"]
    rise, = [r for r in record["corners"]["ss"]["checks"] if r["pin"] == high["name"]]
    digital = record["digital"][timing["corners"][2]["name"]]
    clamped, = [r for r in digital["checks"] if r["pin"] == high["name"]]
    require(rise["hold_ps"] + high["hold_ps"] == clamped["hold_ps"], "bit 4 hold clamp")
    model = json.loads((HERE / f"{variant}.json").read_text())["inputs"]
    for sample in record["witness"]:
        require(sample["sdf_sha256"] == model["ss.sdf"] and sample["cells_sha256"] == model["cells.v"],
                "different SS cell models or annotation")
        period, word = sample["period_ps"], sample["launch"]
        require([int(r[0]) for r in sample["words"]] == [word, word + 1], "incorrect launch IDs")
        passed = "failure" not in sample
        if not passed:
            run = sample["failure"]
            gate_run.verify(run, {**layout, "endpoints": 10}, {**timing, "corners": outputs})
            case = run["cases"][f"ss_{period}"]
            bad = case["first_bad_launch"]
            require(bad["pin"] == "_506_" and bad["index"] == word, "wrong failure")
            tables["gates"].append(dict(variant=variant, corner="ss", period_ps=period,
                cycles=2, words=None, pins=None, one_cycle_mismatches=None, passed=False,
                first_bad_launch=word, first_bad_bit=4))
        events = sample["events"]
        closing, = [t for t, p, v in events if p == "store_4/GATE" and v == 0]
        rising, = [t for t, p, v in events if p == "store_4/D" and v == 1]
        capture, = [t for t, p, v in events if p == "_506_/CLK"]
        require((rising > closing) == passed and events[-1][0] == capture, "latch order")
        require([v for t, p, v in events if p == "_506_/D"][-1] == int(not passed), "wrong bit")
        source = 50_001_000 + (word + 1) * period * 1000
        for t, pin, value in events:
            tables[prefix + "witness"].append(dict(period_ps=period, launch=word, signal=pin,
                value=value, time_fs=t, from_close_ps=(t - closing) / 1000,
                from_next_launch_ps=(t - source) / 1000))
        hold = rise["hold_ps"] - period // 2
        tables[prefix + "slack"].append(dict(period_ps=period, launch=word,
            setup_ps=high["setup_ps"], hold_ps=high["hold_ps"], uncertainty_ps=MARGIN,
            setup_slack_ps=3 * period // 2 - rise["setup_ps"], hold_slack_ps=hold,
            zero_hold_slack_ps=hold + high["hold_ps"], rise_from_close_ps=(rising - closing) / 1000,
            passed=passed))


def arrivals(variant, events):
    require(len(events["histograms"]) == 10, "receiver inventory")
    for bit, rows in enumerate(events["histograms"]):
        require(sum(n for _, _, n in rows) == 9999, "missing capture intervals")
        require(all((count % 2 == 1) == (fs is not None) for count, fs, _ in rows), "parity")
        delays = [fs for _, fs, _ in rows if fs is not None]
        early, late = min(delays), max(delays)
        yield dict(variant=variant, bit=bit, period_ps=events["period_ps"],
                   changed_words=sum(n for _, fs, n in rows if fs is not None),
                   early_ps=early / 1000, late_ps=late / 1000, span_ps=(late - early) / 1000,
                   multi_transition_words=sum(n for count, _, n in rows if count > 1))


def quantiles(variant, events, bit=7):
    """Interpolate adjacent samples at rank p(N−1)/100 using integer fs."""
    rows = events["histograms"][bit]
    values = sorted(fs for _, fs, n in rows if fs is not None for _ in range(n))
    last = len(values) - 1
    for p in range(101):
        i, remainder = divmod(p * last, 100)
        arrival = values[i] * (100 - remainder) + values[min(i + 1, last)] * remainder
        yield dict(variant=variant, bit=bit, percentile=p, arrival_ps=arrival / 100_000)


def build():
    snapshot, layouts = load()
    tables = {key: [] for key in ("paths", "windows", "phase", "gates", "events",
                                  "quantiles", "witness", "slack", "digital",
                                  "fixed_witness", "fixed_slack")}
    for variant in (*MAIN, *MIXED):
        record, layout = snapshot[variant], layouts[variant]
        if variant in MIXED:
            tables["phase"].extend(phase(variant, layout, record["corners"]))
        digital = record.get("digital", {})
        for row in phase(variant, layout, digital):
            corner, duty = row["corner"], row["duty_pct"]
            saved = digital[corner]
            require(gate_run.json_digest(saved["checks"]) == saved["checks_sha256"],
                    "digital timing checks changed")
            tables["digital"].append(dict(variant=variant, corner=corner[:2], duty_pct=duty,
                                          **saved[f"duty_{duty}"]))
        timing = record["timing"]
        require(gate_run.json_digest(timing) == layout["sha256"]["timing.json"], variant)
        require(timing["uncertainty_ps"] == MARGIN and
                [c["name"][:2] for c in timing["corners"]] == list(PERIOD), variant)
        for corner in timing["corners"] if variant in MAIN else ():
            tag = corner["name"][:2]
            data = record[tag]
            paths = list(endpoints(variant, corner, data["ranges"]))
            if tag == "tt":
                tables["paths"].extend(paths)
            tables["windows"].append(window(variant, tag, paths, layout, data))
        tables["gates"].extend(check_gate(variant, timing, layout))
        require(record["events"]["vectors_sha256"] == snapshot["csa5"]["events"]["vectors_sha256"],
                "mismatched TT input streams")
        tables["events"].extend(arrivals(variant, record["events"]))
        tables["quantiles"].extend(quantiles(variant, record["events"]))
    for variant in (WITNESS, FIX):
        witness(tables, variant, layouts[variant], snapshot[variant])
    return tables


def encode(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


if __name__ == "__main__":
    for table, rows in build().items():
        (HERE / f"{table}.csv").write_text(encode(rows))
