"""Check clock, load and energy comparisons across the connected tile circuits."""

from check.decode import require, result


def span(values):
    values = list(values)
    return [min(values), max(values)]


def trial_name(row):
    """Keep the published TT keys and distinguish equal-rate cut2 and tail3 corner trials."""
    revision = row.get("revision", row["kind"])
    if row.get("trim"):
        revision += "_" + row["trim"]
    if row.get("variant") == "tail3" and row["corner"] != "tt":
        revision = "tail3_" + revision
    return f'{revision}_{row["corner"]}_{row["period_ps"]}'


def launch_clearance(run, margins):
    """Bind the smallest input-to-pulse clearances to bits that actually changed."""
    source = run["source"]
    period = source["period_ps"]
    center = run.get("data_offset_ps")
    if center is None:
        center = -(period//5)
    changes = [a ^ b for a, b in zip(source["words"], source["words"][1:])]
    require(margins["data_center_ps"] == center and margins["ramp_ps"] == 30, "wrong input schedule")
    guards = dict(data_center_ps=center)
    for pct in (10, 50):
        row = margins[f"tx_{pct}pct"]
        require(row["changed_bits"] == sum(d.bit_count() for d in changes),
                "incomplete input transition count")
        # The reported clearances must lie within the measured leaf arrival ranges.
        for name, edge in (("ramp_end_to_rise", "rising_ps"), ("fall_to_next_ramp", "falling_ps")):
            witness = row[name]
            i, bit = witness["new_word"]-1, witness["bit"]
            t = (center + 15 + witness["ps"] if edge == "rising_ps" else
                 period + center - 15 - witness["ps"])
            require(0 <= i < len(changes) and changes[i] >> bit & 1 and
                    row[edge][0] <= round(t, 3) <= row[edge][1], "wrong input clearance witness")
        guards[f"tx_{pct}pct_ps"] = min(row[k]["ps"] for k in ("ramp_end_to_rise", "fall_to_next_ramp"))
    guards["launch_guard_passed"] = guards["tx_10pct_ps"] > 0
    return guards


def dense_area(run, revision, designs):
    """Tie the counted masters to the schematic or extracted gate library in the deck."""
    if revision != "cut2_psbuf":
        from surfing.lean.archive import pricing

        price = pricing(run)
        cost = designs[price["area_key"]]
        require(run["profile"] == revision and all(price[k] == cost[k] for k in
                ("prefill_um2", "deck_um2", "transistor_count")), "different dense cell library")
        return cost
    cost = designs[revision]
    require(cost["deck_sha256"] == run["deck_sha256"] and cost["graph_sha256"] == run["graph_sha256"],
            "area counted a different compact netlist")
    require(all(run["includes_sha256"][name] == digest for name, digest in
                cost["library_sha256"].items() if name != "and.spice"), "different compact gate cells")
    return cost


def wire_reads(run, operation="tile"):
    """Decode the saved 10/90% samples separately from internal pulse quality."""
    words = run["source"]["words"]
    period = run["source"]["period_ps"]
    wrong = {}
    for trial in run["read_trials"]:
        total = 0
        for index, (word, sample) in enumerate(zip(words, trial["reads"], strict=True)):
            target = result(operation, word)
            expected_time = run["source"]["rise_ps"] + index * period + trial["delay_ps"]
            require(abs(sample["time_ps"] - expected_time) < .001, "shifted routed read")
            bad = ((target ^ int(sample["high"], 16)) | int(sample["unknown"], 16)).bit_count()
            require(int(sample["expected"], 16) == target and sample["bad_bits"] == bad,
                    "wrong routed sample count")
            total += bad
        wrong[trial["delay_ps"]] = total
    bands = run["common_q_bands_ps"]
    require(all(wrong[t] == 0 and any(a <= t <= b for a,b in bands)
                for t in run["passing_q_delays_ps"]), "invalid routed observation")
    for t in run["guarded_read_ps"]:
        require(all(wrong[t+i] == 0 for i in (-20, 0, 20)) and
                any(a <= t-20 <= t+20 <= b for a,b in bands), "bad routed read guard")
    require((run["verdict"] == "pass") == (not run["errors"] and bool(run["guarded_read_ps"])),
            "wrong wire verdict")
    return dict(period_ps=period, launches=len(words), at_2t_bad_bits=wrong[2*period],
                at_3t_bad_bits=wrong[3*period], guarded_read_ps=run["guarded_read_ps"],
                common_q_bands_ps=bands, errors=run["errors"], verdict=run["verdict"])


def routed_handoff(run, *, timing_pins=1032):
    """Require ordered driver and receiver events even on repeated words."""
    count = len(run["source"]["words"])
    edges = run["half_supply"]
    require(edges["ordered_driver_pulses"] == 1224*count and not run["launch"]["failures"],
            "missing routed driver event")
    for group, size in zip(("taps", "timing", "transmitters", "gates", "logic_inputs", "receiver_inputs"),
                           (48, timing_pins, 256, 968, 2136, 40)):
        q = run["quality"][group]
        require(q["observed_rises"] == q["expected_rises"] == size*count and not q["incomplete_groups"]
                and q["min_peak"]["volts"] >= 1.62 and q["max_reset"]["volts"] <= .18,
                f"bad routed {group} pulse train")
    for type_ in ("tx", "products"):
        for i, row in enumerate(edges[type_], 1):
            require(row["new_launch"] == i and row["before_first_old_output_ps"] <
                    row["before_last_old_output_ps"] and row["old_arithmetic_high"] > 0,
                    "missing prior arithmetic")
        require(len(edges[type_]) == count-1, "incomplete handoff count")
    tx = edges["tx"]
    lead = span(x["before_first_old_output_ps"] for x in tx)
    require(all(a["input_span_ps"][1] + a["before_first_old_output_ps"] < b["input_span_ps"][1]
                for a, b in zip(tx, tx[1:])), "expected at most two complete waves")
    return dict(peak_inflight=1 + int(lead[1] > 0), lead_ps=lead,
                last_lead_ps=span(x["before_last_old_output_ps"] for x in tx),
                old_arithmetic_high=span(x["old_arithmetic_high"] for x in tx),
                products_last_lead_ps=span(x["before_last_old_output_ps"] for x in edges["products"]))


def overlap(run, count):
    rows = run["overlap"][:count-1]
    require(len(rows) == count-1, "missing adjacent launches")
    # The TX4 summary collapses four physical pairs into one logical input.
    rises = [sorted(t for key in pair for t in run["edges"][key]["rise_ps"])
             for pair in run["pins"]["inputs"]]
    for i, row in enumerate(rows):
        latest = max(times[i+1] for times in rises)
        first, last = span(run["outputs"][i]["rise_ps"])
        require(row["new_launch"] == i+1 and row["input_span_ps"][1] == latest and
                row["before_first_old_output_ps"] == round(first-latest, 3) and
                row["before_last_old_output_ps"] == round(last-latest, 3) and
                0 < row["old_arithmetic_high"] <= row["old_gates_high"],
                "inconsistent old-wave arithmetic")
    two_back = [round(min(run["outputs"][i-1]["rise_ps"])-row["input_span_ps"][1], 3)
                for i, row in enumerate(rows) if i > 0]
    return dict(lead_ps=span(row["before_first_old_output_ps"] for row in rows),
                two_back_lead_ps=span(two_back),
                last_lead_ps=span(row["before_last_old_output_ps"] for row in rows),
                old_arithmetic_high=span(row["old_arithmetic_high"] for row in rows),
                old_arithmetic_pending=span(row["old_arithmetic_pending"] for row in rows))


def reads(run, summary, reference):
    """Distinguish scheduled latch observations from actual flop capture edges."""
    source = run["source"]
    n = summary["launches"]
    period = summary["period_ps"]
    cycles = summary.get("capture_cycles", 2)
    shift = summary.get("capture_shift_ps", 0)
    latency = cycles*period + shift
    require(n == len(reference["words"]) == 6 and source["period_ps"] == period and
            source["words"][:n] == reference["words"] and run["supply_v"] == reference["supply_v"]
            and run["temperature_c"] == reference["temperature_c"], "unmatched tile stimulus or corner")
    expected = [result("tile", w) for w in reference["words"]]
    read_times = [source["rise_ps"] + i*period + latency for i in range(n)]
    info = dict(period_ps=period, read_ps=latency, stored_bits=n*summary["width"],
                peak_inflight=summary["peak_inflight"], **overlap(run, n))
    if summary["kind"] == "sync":
        captures = run["capture"]
        require([r["actual"] for r in captures] == expected and
                [r["capture_root_ps"] for r in captures] == read_times and
                min(run["worst_slack_ps"].values()) >= 0 and run["capture_cycles"] == cycles,
                "wrong capture or negative clock margin")
        # Both circuits include six launches and two drain clocks. Exclude
        # the extra drain and startup time outside those eight periods.
        pj = run["clocked_burst_pj"]
        stages = run["root_intervals_pj"]
        ref_pj = sum(reference["root_intervals_pj"])
        require(len(stages) == len(reference["root_intervals_pj"]) == n+2 and
                abs(pj-sum(stages)) < 1e-5, "incomplete clocked supply intervals")
        settle = max(row["q_settled_after_root_ps"] for row in captures)
        return info | dict(slack_ps=run["worst_slack_ps"], max_q_after_capture_ps=settle,
                           max_q_latency_ps=round(latency+settle, 4), eight_periods_pj=pj,
                           cut_eight_periods_pj=round(ref_pj, 6), clocked_energy_vs_cut=round(pj/ref_pj, 4))
    q = run["q"]
    if "launches_before_final_output" in summary:
        overlap_ok = (info["lead_ps"][1] < 0 < info["last_lead_ps"][0] and
                      summary["launches_before_final_output"] == n-1 and summary["peak_inflight"] == 1)
    else:
        overlap_ok = info["lead_ps"][0] > 0 and summary["peak_inflight"] >= 2
    require([r["word"] for r in q] == expected and [r["time_ps"] for r in q] == read_times and
            overlap_ok, "wrong latch schedule or overlap")
    before = [r["time_ps"]-r["stable_ps"][0] for r in q]
    after = [r["stable_ps"][1]-r["time_ps"] for r in q]
    require(min(before+after) > 0, "read outside measured Q window")
    return info | dict(min_before_ps=round(min(before), 3), min_after_ps=round(min(after), 3),
                       min_after_with_next_ps=round(min(after[:-1]), 3))


def split_rises(base, shifted):
    """Subtract like-polarity output crossings for each physical arithmetic row."""
    condition = dict(data_mv=25, timing_mv=0, split=True, arith_only=True, count=8480)
    require(shifted["variation"] == condition and base["variation"] is None and
            shifted["source"] == base["source"], "wrong split threshold comparison")
    groups = [[], []]
    for old, new in zip(base["outputs"], shifted["outputs"], strict=True):
        require(old["word"] == new["word"], "different operand polarity")
        for i, (a, b) in enumerate(zip(old["rise_ps"], new["rise_ps"], strict=True)):
            groups[i//20].append(round(b-a, 3))
    require(all(len(group) == 120 for group in groups) and min(groups[0]) > 0 > max(groups[1]),
            "row shifts do not bracket nominal")
    return [span(group) for group in groups]


def load_shift(report, samples):
    from surfing.review import phase, replay

    phase.check(report)
    require(report["extra_ff"] == 20 and report["source"]["period_ps"] == 900,
            "changed load or clock in matched tile")
    comparison = {}
    for name, key in (("on_loaded", "simultaneous"), ("off_loaded", "off_simultaneous")):
        require(bool(report["cases"][name]["failure"]) == (name == "off_loaded"),
                "changed loaded-tile outcome")
        sample = report["summary"][key][0]
        brackets = replay.replay(samples[name], report, name)
        shifts = dict(tx=sample["stages_fs"][0][0], xor=span(sample["xor_fs"]),
                      result=span(sample["result_fs"]),
                      q=span(sample["stored_fs"]["rise"] + sample["stored_fs"]["fall"]))
        require(all(brackets[k][0] <= lo <= hi <= brackets[k][1] for k, (lo, hi) in shifts.items()),
                "interpolation outside saved time steps")
        comparison[name] = dict(shifts_fs=shifts, brackets_fs=brackets)
    return comparison


def cellrc(reads, runs):
    """Trace the same nine D-pin changes on two HD cell views."""
    events, deltas = [], {}
    for key, run in runs.items():
        case = reads[key]
        edges = case["captures"]
        require(run["trace_payload_sha256"] == case["trace_payload_sha256"] and len(edges) == 9,
                "inconsistent cell RC trace")
        events.append([(x["launch"], x["bit"], x["pin_d"]) for x in edges])
        for row in edges:
            q = run["results"][row["launch"]]
            require(row["captured"] == (q["actual"] >> row["bit"]) & 1 and
                    row["expected"] == (q["expected"] >> row["bit"]) & 1,
                    "cell RC witness disagrees with stored bit")
        deltas[key] = span(round(min(x["d_crossings_ps"]) - x["local_clk_ps"], 3) for x in edges)
    require(events[0] == events[1] and deltas["tile_cm3100_tt"][1] < 0 <
            deltas["tile_cm3100_tt_cellrc"][0], "missing cell RC correction")
    return deltas
