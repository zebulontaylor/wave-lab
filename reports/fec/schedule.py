#!/usr/bin/env python3
"""Budget the 800GBASE-R FEC stream in rising edges and storage bits."""

import argparse
from collections import Counter
from dataclasses import dataclass
import json
from math import ceil
from pathlib import Path


HERE = Path(__file__).resolve().parent
FEC = HERE.parents[2] / "wave-array/surfing/fec"
PHYSICAL = HERE.parents[2] / "wave-physical"
WORDS = 4
ROWS = 17
CHUNKS = 68
BANKS = 4
M = 10
N = 544
K = 514
TARGET = 32 * 26.5625
ROW_BITS = WORDS * 32 * M
MHZ = TARGET * 1000 / ROW_BITS
PERIOD_PS = 1e6 / MHZ
GROUP_BITS = N * WORDS * M


def throughput(period_ps):
    """Assume one launch per tick at every stage, with a common period."""
    if not 0 < period_ps < float("inf"):
        raise ValueError("period must be finite and positive")
    coded = ROW_BITS * 1000 / period_ps
    info = coded * K / N
    demand = TARGET*period_ps/1000
    chunks = ceil(demand/80)
    copies = ceil(demand/ROW_BITS)
    min_keys = ceil(demand*61/(N*M))
    return dict(period_ps=round(period_ps, 6), coded_gbps=round(coded, 6),
                rs_input_gbps=round(info, 6), mac_gbps=round(info * 256/257, 6),
                million_codewords_s=round(coded * 1000 / (M*N), 6),
                bits_per_tick_for_850g=round(demand, 6), first_pass_8_symbol_engines=chunks,
                pooled_keys_at_ii61=min_keys, whole_links=copies,
                whole_link_bus_bits=copies*ROW_BITS, whole_link_engines=copies*16)


def replication():
    """Scale a complete link or a pool of independent key engines at the mapped TT bound."""
    key = FEC / "key/timing.json"
    sample = json.loads(key.read_text())["buffered"]
    if any(sample["violations"].values()):
        raise ValueError("key timing has electrical violations")
    period = max(sample["paths"][name]["setup_ps"] for name in ("D_max", "DE_max"))
    size = throughput(period)
    key_area = sample["area_um2"] / 1e6
    size.update(area_16_keys_mm2=round(16*key_area, 6),
                pooled_keys_area_mm2=round(key_area*size["pooled_keys_at_ii61"], 6),
                replicated_keys_area_mm2=round(key_area*size["whole_link_engines"], 6),
                striped_ns=round(Design(striped=True).edges()["rx_first"]*period/1000, 6))
    return size


@dataclass(frozen=True)
class Design:
    pipe: bool = False
    striped: bool = False
    key_ii: int = 61
    key_latency: int = 60
    key_banks: int = BANKS
    slots: int = 5
    tx_latency: int = 1
    fold_latency: int = 2
    eval_latency: int = 18

    def edges(self, last=ROWS-1):
        """One group's edge numbers. A registered output is consumed on the next edge."""
        tx_start = last + 2
        tx_result = tx_start + self.tx_latency
        tx_first = tx_result + 1 + CHUNKS - ROWS + 1
        line = tx_first + 1
        width = ROWS if self.striped else CHUNKS
        rx_start = line if self.striped else line + ROWS + 1
        # The striped design adds two registers to weight and sum four partials.
        fold = self.fold_latency + int(self.pipe) + (2 if self.striped else 0)
        syndrome = rx_start + width - 1 + fold
        key_in = syndrome + 1
        key_out = key_in + self.key_latency
        eval_in = key_out + 1
        delta = eval_in + self.eval_latency + int(self.pipe)
        check_in = delta + 1
        verified = check_in + width - 1 + fold
        corrected = verified + 2
        rx_first = corrected if self.striped else corrected + 1 + CHUNKS - ROWS + 1
        return dict(tx_launch=tx_start, tx_engine_result=tx_result, tx_first=tx_first,
                    tx_last=tx_first+ROWS-1, channel_sample=line, rx_launch=rx_start,
                    syndrome=syndrome, key_launch=key_in, key_result=key_out,
                    eval_launch=eval_in, delta_first=delta, verify_launch=check_in,
                    verified=verified, rx_engine_result=corrected,
                    slot_release=corrected+width, rx_first=rx_first, rx_last=rx_first+ROWS-1)


class Store:
    """Check that fixed addresses are free at write and hold valid data at read."""

    def __init__(self, entries, bits, reuse_on_release=False):
        self.entries = entries
        self.bits = bits
        self.reuse = reuse_on_release
        self.release = {}
        self.changes = Counter()

    def keep(self, address, start, end):
        if not (0 <= address < self.entries and start < end):
            raise ValueError(f"invalid range at {address}: {start}..{end}")
        prior = self.release.get(address, -1)
        if prior > start or (prior == start and not self.reuse):
            raise ValueError(f"address {address} reused at {start}, busy through {prior}")
        self.release[address] = end
        self.changes[start] += 1
        self.changes[end] -= 1

    def totals(self):
        live = peak = 0
        for _, change in sorted(self.changes.items()):
            live += change
            peak = max(live, peak)
        if live or peak > self.entries:
            raise ValueError("unbalanced store")
        return dict(allocated_bits=self.bits*self.entries, peak_live_bits=self.bits*peak)


def exercise(design, arrivals):
    """Track the bank, address and lifetime of every occupied row or codeword slot."""
    stores = {}
    for side in (["tx"] if design.striped else ["tx", "rx"]):
        stores[side+"_ingress"] = Store(BANKS * ROWS, ROW_BITS)
        stores[side+"_egress"] = Store(BANKS * CHUNKS, ROW_BITS//4)
    rx_banks = 1 if design.striped else BANKS
    stores["rx_slots"] = Store(rx_banks * design.slots, 2*GROUP_BITS, True)
    key_free = [0] * design.key_banks
    first_input, previous_input, previous_output, gaps = None, -1, -1, 0
    for g, rows in enumerate(arrivals):
        if len(rows) != ROWS or any(x >= y for x, y in zip([previous_input, *rows], rows)):
            raise ValueError("external rows must advance monotonically")
        if first_input is None:
            first_input = rows[0]
        previous_input = rows[-1]
        e = design.edges(previous_input)
        if previous_output >= e["rx_first"]:
            raise ValueError("out-of-order group or output port conflict")
        if g:
            gaps += e["rx_first"] - previous_output - 1
        previous_output = e["rx_last"]
        bank = g % BANKS
        for side in ("tx", "rx"):
            if design.striped and side == "rx":
                continue
            incoming = rows if side == "tx" else [e["channel_sample"]+j for j in range(ROWS)]
            for j, t in enumerate(incoming):
                read = e[side+"_launch"] - 1 + 4*j
                stores[side+"_ingress"].keep(bank*ROWS+j, t, read)
            for j in range(CHUNKS):
                written = e[side+"_engine_result"] + 1 + j
                drain = e[side+"_first"] + j//4
                stores[side+"_egress"].keep(bank*CHUNKS+j, written, drain)
        slot = (g % rx_banks) * design.slots + (g//rx_banks) % design.slots
        stores["rx_slots"].keep(slot, e["rx_launch"], e["slot_release"])
        key = g % design.key_banks
        if key_free[key] > e["key_launch"]:
            raise ValueError(f"key bank {key} busy for group {g}")
        key_free[key] = e["key_launch"] + design.key_ii
    if first_input is None:
        raise ValueError("empty stream")
    return dict(groups=g+1, codewords=WORDS*(g+1), output_gap_ticks=gaps,
                accepted_ticks=previous_input-first_input+1, drain_ticks=previous_output-previous_input,
                total_ticks=previous_output-first_input+1,
                stores={name: store.totals() for name, store in stores.items()})


def stream(groups):
    for g in range(groups):
        yield list(range(g*ROWS, (g+1)*ROWS))


def budget(design, groups=128):
    e = design.edges()
    schedule = exercise(design, stream(groups))
    if schedule["output_gap_ticks"]:
        raise ValueError("discontinuous output on consecutive groups")
    # Staging registers hold the full ingress shift row per bank and one output row.
    gear_regs = (1 if design.striped else 2) * (BANKS + 1) * ROW_BITS
    slot_count = (1 if design.striped else BANKS) * WORDS * design.slots
    sideband = slot_count * (300 + 5 + 3)
    readout = 2 * ROW_BITS
    bits = sum(v["allocated_bits"] for v in schedule["stores"].values())
    return dict(edges=e, round_trip_ns_at_target=round(e["rx_first"]*PERIOD_PS/1000, 6),
                gear_row_register_bits=gear_regs, rx_slot_status_bits=sideband,
                rx_readout_bits=readout, accounted_bits=bits + gear_regs + sideband + readout,
                receiver_ticks=e["rx_first"]-e["channel_sample"],
                key_ii=design.key_ii, key_latency=design.key_latency, key_cores=WORDS*design.key_banks,
                key_margin_ticks=ROWS*design.key_banks-design.key_ii,
                continuous=schedule)


def partial_root():
    """Scale just root 17 in four-symbol pieces, with one or two subcycles per row."""
    baseline = json.loads((PHYSICAL/"pareto/fec/fec4d2.json").read_text())
    pulse = json.loads((PHYSICAL/"surfing/fec/summary.json").read_text())["estimated4"]
    trial = pulse["trials"]["trial-1"]
    gate = baseline["tradeoff"]["tt"]
    if not gate["gate"]["passed"] or not trial["qualified"] or pulse["coupled"]:
        raise ValueError("wrong partial root timing records")
    partials = ROW_BITS // 40
    billion = partials * MHZ / 1000

    def scale(period, area, energy):
        return dict(period_ps=period, one_per_tick_mm2=round(partials*area/1e6, 6),
                    two_per_tick_mm2=round(partials*area/2e6, 6),
                    two_per_tick_margin_ps=round(PERIOD_PS/2 - period, 6),
                    independent_copies=ceil(billion*period/1000),
                    common_pj=round(energy, 6), common_watts=round(billion*energy/1000, 6))

    control = scale(gate["period_ps"], baseline["area_um2"], gate["power"]["pj_per_result"])
    wave = scale(trial["period_ps"], pulse["design"]["cell_area_um2"], trial["common_pj"])
    wave.update(common_clocks=trial["common_clocks"], occupied_clocks=trial["occupied_clocks"],
                occupied_pj=trial["occupied_pj"], occupied_watts=round(billion*trial["occupied_pj"]/1000, 6),
                burst_pj=trial["energy_pj_per_useful"])
    return dict(partials_per_row=partials, billion_per_second=billion,
                registered_tt=control, estimated_wire_training=wave)


def candidate():
    """Independent conventional component measurements, before any integration."""
    tx = json.loads((FEC/"encoder/timing.json").read_text())["group4_pipe_1000_drive"]
    folds = json.loads((PHYSICAL/"pareto/fec/balanced.json").read_text())
    keys = json.loads((FEC/"key/interleaved/timing.json").read_text())["corners"]
    local = json.loads((PHYSICAL/"pareto/fec_eval/mapped.json").read_text())["local"]
    if tx["target_MHz"] != MHZ or local["key_interval"] != CHUNKS:
        raise ValueError("incompatible component budgets")
    areas = dict(tx=tx["area_um2"], syndrome=folds["area_um2"],
                 key=keys["tt_025C_1v80"]["area_um2"], evaluator=local["area_um2"])
    periods = {}
    for name in ("tt_025C_1v80", "ff_n40C_1v95", "ss_n40C_1v40"):
        corner = name[:2]
        t = tx["corners"][name]
        f = folds["corners"][corner]
        k = keys[name]
        if t["electrical_violations"] or f["violations"] or any(k["violations"].values()):
            raise ValueError(f"{name} electrical violations")
        slack = round(1000*t["maximum_slack_ns"], 3)
        bounds = dict(tx=round(PERIOD_PS-slack, 6), syndrome=f["setup_ps"],
                      key=max(k["paths"][p]["setup_ps"] for p in ("D_max", "DE_max")),
                      evaluator=local["corners"][corner]["period_ps"])
        periods[corner] = dict(tx_slack_ps=slack, component_ps=bounds,
                               weakest_ps=max(bounds.values()))
    single = sum(areas.values()) + areas["syndrome"]
    system = Design(tx_latency=4, fold_latency=folds["depth"], eval_latency=local["first_edge"],
                    key_latency=240, key_ii=CHUNKS, slots=8)
    return dict(area_um2=areas, array_cells_mm2=round(single*16/1e6, 6),
                independent_screens=periods, schedule=budget(system))


def results():
    return dict(target=throughput(PERIOD_PS), dual=throughput(PERIOD_PS*2), mapped_key=replication(),
                conventional_projection=candidate(), partial_root_17=partial_root(),
                rtl_wave=budget(Design()),
                rtl_pipe=budget(Design(pipe=True)), rtl_striped=budget(Design(striped=True, slots=9)),
                projected_interleaved_key=budget(Design(key_latency=240, key_ii=68, slots=7)),
                projected_striped_key=budget(Design(striped=True, key_latency=240, key_ii=68, slots=19)))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true")
    action.add_argument("--write", action="store_true")
    action.add_argument("--period-ps", type=float, help="project a common launch period")
    args = ap.parse_args()
    if args.period_ps is not None:
        print(json.dumps(throughput(args.period_ps), indent=2))
        return
    content = json.dumps(results(), indent=2, sort_keys=True) + "\n"
    path = HERE / "schedule.json"
    if args.check:
        if path.read_text() != content:
            raise SystemExit(f"stale {path}")
        print("PASS FEC schedules, 128 groups per design, finite stores and no output gaps")
    elif args.write:
        path.write_text(content)
    else:
        print(content, end="")


if __name__ == "__main__":
    main()
