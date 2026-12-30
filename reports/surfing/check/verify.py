"""Verify the archived arithmetic bursts without a simulator or build directory."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
PHYSICAL = ROOT / "wave-physical/surfing"
NATIVE = ROOT / "wave-eda/surfing/native/results"
CORNERS = ("tt", "ff", "ss")
# Keep the release list explicit. Deleting a failing run must fail the audit.
PHYSICAL_CASES = (
    "tile/dot4.json",
    "tile/dot4_ss.json",
    "tile/repair/dot4_ff.json",
    "tile/repair/dot4_ff_period600.json",
    "tile/tapered/dot4_ff.json",
    "tile/v1b/dot4.json",
    "tile/v1b/tile.json",
    "tile/grouped/tile.json",
    "tile/grouped/tile_ff.json",
    "tile/grouped/tile_ss.json",
    "tile/grouped/tile_data25_timing0_split_arith.json",
    "optimized/traces/fanout_tt_tile_taper_wn1.15_800ps.json",
    "optimized/traces/fanout_tt_tile_taper_wn1.15_520ps.json",
    "optimized/traces/fanout_tt_tile_taper_wn1.15_480ps.json",
    "optimized/traces/fanout_tt_tile_taper_wn1.15_460ps.json",
    "optimized/traces/fanout_tt_tile_taper_wn1.15_460ps_d41.json",
    "optimized/traces/fanout_tt_tile_taper_wn1.15_450ps.json",
    "optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70.json",
    "optimized/traces/fanout_ff_tile_taper_wn1.15_550ps.json",
    "optimized/traces/fanout_ff_tile_taper_wn1.15_330ps.json",
    "optimized/traces/fanout_ss_tile_taper_wn1.15_2450ps.json",
    "optimized/traces/fanout_ss_tile_taper_wn1.15_1600ps.json",
    "compact/traces/tt_720.json",
    "compact/traces/tt_480.json",
    "compact/traces/pruned_psbuf_tt_480.json",
    "compact/traces/cut2_psbuf_tt_480.json",
    "lean/traces/pruned_primary_tt_480.json",
    "lean/traces/cut2_strong_tt_480_d70_s-80.json",
    "lean/traces/cut2_strong_gds_tt_480_d70_s20.json",
    "lean/traces/cut2_inset_gds_tt_520_d70_s-60.json",
    "lean/traces/tail3_w095_inset_gds_tt_480_d70_s100.json",
    "lean/traces/tail3_w095_inset_gds_tt_460_d70_s120.json",
    "lean/traces/tail3_w095_inset_gds_tt_440_d70_s180.json",
    "lean_pvt/traces/tt_w095.json",
    "lean_pvt/traces/ff_w095.json",
    "lean_pvt/traces/ff330_tail3_w095.json",
    "lean_pvt/traces/ss1800_w095.json",
    "lean_pvt/traces/ss1800_tail3_w095.json",
    "lean_pvt/traces/ss_w095.json",
    "tile/witness/dot4_tt_repair.json",
    "gasp/dot4.json",
    "gasp/tile.json",
    "sync/add2_tt.json",
    "sync/add2_ff.json",
    "sync/add2_ss.json",
    "sync/tile_tt.json",
    "sync/split/tile_tt.json",
    "sync/tile_ff.json",
    "macro/traces/tt.json",
    "macro/traces/ff.json",
    "macro/traces/ss.json",
    "macro/traces/eight_tt.json",
    "macro/traces/eight_ff.json",
    "macro/traces/eight_ss.json",
)

sys.path[:0] = [str(ROOT / "wave-array/surfing"), str(PHYSICAL.parent), str(ROOT / "wave-eda")]
import graph
import prove
from surfing.native import words as replay_words

if not __package__:
    sys.path.insert(0, str(HERE.parent))
    __package__ = "check"
from .decode import WIDTHS, check, require, result, spine
from .spice import DIRECTED_FANOUT, LEAN_PVT, LEAN_TT, SHIFTED_FANOUT, verify_spice
from .boundary import verify_sync
from .macro import verify_controls, verify_macro
from .witness import verify_witness, verify_witness_repair


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def timing_taps(data, corner, depth, words):
    """Reconstruct TX, gate and receiver times from the measured loaded chain."""
    from surfing.pulses.measure import build

    raw = (PHYSICAL / "pulses/results.json").read_bytes()
    timing = data["timing"]
    require(data["timing_file_sha256"] == sha256(raw).hexdigest()
            and data["timing_sha256"] == digest(timing), "stale pulse table")
    chain = json.loads(raw)["short"][corner]
    _, _, setup, _ = build(corner, "short")
    require(all(chain[k] == v for k, v in setup.items()), "wrong measured timing deck")
    period = chain["period_ps"]
    require(data["period_ps"] == timing["period_ps"] == period and data["first_tap"] == 1
            and timing["corner"] == corner and timing["root_ps"] == chain["root_ps"],
            "wrong clock or tap selection")
    require(timing["measured_period_ps"] == period and timing["backbone_ps"] ==
            [row["rise_ps"][:depth+1] for row in chain["pulses"]], "wrong timing spine")
    roots = [(r, r+w) for r, w in zip(chain["root_ps"], chain["root_width_ps"], strict=True)]
    probes = [[(t, t+w) for t, w in zip(row["rise_ps"], row["width_ps"], strict=True)]
              for row in chain["pulses"]]
    spine(list(zip(*probes, strict=True)), len(roots), period, chain["stop_ps"], roots)
    leaves = chain["leaves"]
    require(len(leaves) == len(roots), "missing leaf measurements")
    for i, (measured, actual) in enumerate(zip(leaves, timing["pulses"], strict=True)):
        require(all(actual[key] == measured[key][1:depth+1] for key in ("rise_ps", "width_ps")),
                f"launch {i} does not use the measured taps")
        for j, rise in enumerate(measured["rise_ps"]):
            require(0 < rise - probes[i][j][0] < period/2, f"misaligned timing leaf {j}")

    raw = (PHYSICAL / "io/results.json").read_bytes()
    require(data["io_file_sha256"] == sha256(raw).hexdigest(), "stale transmitter or receiver table")
    io = json.loads(raw)["envelope"][corner]
    require(timing["tx_delay_ps"] == io["tx_delay_ps"], "changed transmitter delay")
    # Keep the measured transient, then replay its final pulse shape every T.
    taps = [[] for _ in range(depth)]
    inputs = [[[], []] for _ in range(WIDTHS[data["name"]][0])]
    for i, (row, word) in enumerate(zip(data["inputs"], words, strict=True)):
        index = min(i, len(leaves)-1)
        leaf = leaves[index]
        offset = (i-index)*period
        rise = leaf["rise_ps"][0] + io["tx_delay_ps"] + offset
        require(row["word"] == word and row.get("id", i) == i and row["rise_ps"] == rise
                and row["width_ps"] == io["tx_width_ps"], f"wrong input at launch {i}")
        for bit, rails in enumerate(inputs):
            rails[word >> bit & 1].append((rise, rise + row["width_ps"]))
        for j, tap in enumerate(taps, 1):
            t = leaf["rise_ps"][j] + offset
            tap.append((t, t + leaf["width_ps"][j]))
    return inputs, taps, io


def check_receiver(data, io, outputs):
    """Check the full Q observation window for each bit independently."""
    rx = data["receiver"]
    period = data["period_ps"]
    cycles = 2 if data["name"] in ("tile", "dot4") else 1
    capture = data["timing"]["root_ps"][0] + cycles*period
    require(data["capture_cycles"] == cycles and data["phase_ps"] == data["capture_shift_ps"] == 0
            and rx["capture_ps"] == capture, "changed capture edge")
    for key in ("min_width_ps", "min_gap_ps", "max_settle_ps", "min_contamination_ps"):
        require(rx[key] == io[key], f"changed receiver {key}")
    for bit, (zero, one) in enumerate(outputs):
        previous = None
        for i, (rise, fall) in enumerate(sorted(zero + one)):
            sample = capture + i*period
            require(fall-rise >= io["min_width_ps"] and
                    (i == 0 or rise-previous >= io["min_gap_ps"]) and
                    rise + io["max_settle_ps"] <= sample and
                    rise + io["min_contamination_ps"] > sample-period,
                    f"receiver violation on bit {bit} at launch {i}")
            previous = fall


def verify_native(data, name, corner):
    net = graph.build(name)
    prove.check_graph(net)
    require(data["graph_sha256"] == digest(net), "wrong replay graph")
    cells = json.loads((PHYSICAL / "cells" / f"{corner}.json").read_bytes())
    require(data["cells_sha256"] == digest(cells), "wrong replay cell tables")
    require(data["name"] == name and data["corner"] == corner
            and data["assist"] is True and data["frozen"] is False
            and data["depth"] == net["depth"], "wrong replay experiment")
    words = replay_words(net, 272, 0xd1b54a32d192ed03)[256:]
    require(data["launches"] == len(words) and data["seed"] == 0xd1b54a32d192ed03
            and data["start"] == 256, "wrong native launch history")
    inputs, taps, io = timing_taps(data, corner, net["depth"], words)
    outputs = []
    for bit, (node, row) in enumerate(zip(net["outputs"], data["outputs"], strict=True)):
        require(row["bit"] == bit and row["id"] == node, f"wrong endpoint for bit {bit}")
        outputs.append(row["rails"])
    period = data["period_ps"]
    stop = taps[-1][-1][0] + 2*period
    summary = check(name, "native", corner, period, stop, words, inputs, outputs, taps)
    check_receiver(data, io, outputs)
    width = len(outputs)
    expected = [result(name, word) for word in words]
    require(data["sampled_ids"] == [[i]*width for i in range(len(words))]
            and data["valid"] == [(1 << width)-1]*len(words)
            and data["expected"] == data["observed"] == expected, "inconsistent receiver samples")
    require(data["passed"] is True and data["good"] == len(words) and data["outside_table"] == 0
            and data["bit_checks"] == len(words)*width and data["fired"] == len(words)*len(net["nodes"])
            and data["first_error"] is data["first_failure"] is None and not any(data["errors"].values()),
            "incomplete or failed native replay")
    return summary


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON key")
    return result


def early_controls(bursts):
    """A one-clock read returns the previous launch, even when its value repeats."""
    def packed(words):
        return sha256(b"".join(x.to_bytes(8, "little") for x in words)).hexdigest()

    words = replay_words(graph.build("tile"), 10240, 0xd1b54a32d192ed03)
    expected = [result("tile", x) for x in words]
    shifted = [0, *expected[:-1]]  # Missing samples carry zero with a cleared validity mask.
    differences = sum((a ^ b).bit_count() for a, b in zip(expected[1:], expected))
    count = 40*len(words)
    require(sorted(c["corner"] for c in bursts["early_captures"]) == sorted(CORNERS),
            "missing or duplicate early capture control")
    for bad in bursts["early_captures"]:
        good, = [c for c in bursts["cases"] if c["corner"] == bad["corner"]
                 and c["name"] == "tile" and c["assist"] and not c["frozen"]]
        keys = ("name", "graph_sha256", "cells_sha256", "timing_sha256", "io_file_sha256",
                "assist", "frozen", "period_ps", "seed", "launches")
        errors = bad["errors"]
        require(all(bad[k] == good[k] for k in keys) and good["launches"] == len(words)
                and good["capture_cycles"] == 2 and good["passed"] and bad["capture_cycles"] == 1
                and bad["receiver"]["capture_ps"] + bad["period_ps"] == good["receiver"]["capture_ps"]
                and good["words_sha256"] == bad["words_sha256"] == packed(words)
                and good["observed_sha256"] == bad["expected_sha256"] == packed(expected)
                and bad["observed_sha256"] == packed(shifted) and not bad["passed"] and bad["good"] == 0
                and errors["missing"] == errors["extra"] == 40 and errors["mixed"] == count
                and errors["wrong"] == differences, f"{bad['corner']} missed the one-cycle shift")


def archive(path, checker, *args, **kwargs):
    try:
        raw = path.read_bytes()
        data = json.loads(raw, object_pairs_hook=unique)
        if path.parent == PHYSICAL/"lean/traces" and re.search(r"_s-?[0-9]+$", path.stem):
            from .lean import same_transient
            nominal = path.with_name(path.stem.rsplit("_s", 1)[0] + ".json")
            same_transient(data, json.loads(nominal.read_bytes(), object_pairs_hook=unique))
        info = checker(data, *args, **kwargs)
        label = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path.name
        return info | {"trace_path": str(label), "trace_sha256": sha256(raw).hexdigest()}
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def physical_case(path):
    """Select the experiment from the requested filename, before reading its contents."""
    source = PHYSICAL / path
    if path == "tile/witness/dot4_tt_repair.json":
        return archive(source, verify_witness_repair)
    if path == "tile/grouped/tile_data25_timing0_split_arith.json":
        return archive(source, verify_spice, "tile", "tt", rev="grouped_split")
    match = re.fullmatch(r"compact/traces/tt_(720|480)\.json", path)
    if match:
        return archive(source, verify_spice, "tile", "tt", rev="fused", period_ps=int(match[1]))
    match = re.fullmatch(r"compact/traces/(pruned_psbuf|cut2_psbuf)_tt_480\.json", path)
    if match:
        return archive(source, verify_spice, "tile", "tt", rev=match[1], period_ps=480)
    if path == "lean/traces/pruned_primary_tt_480.json":
        return archive(source, verify_spice, "tile", "tt", rev="primary", period_ps=480)
    match = re.fullmatch(r"lean_pvt/traces/(\w+)\.json", path)
    if match:
        experiment = match[1]
        require(experiment in LEAN_PVT, "unknown lean corner experiment")
        return archive(source, verify_spice, "tile", experiment[:2], rev="inset_gds",
                       period_ps=LEAN_PVT[experiment][0], pvt=experiment)
    match = re.fullmatch(r"lean/traces/(cut2|tail3|tail3_w095|tail3_h240)_(strong|strong_gds|inset_gds)"
                         r"_tt_([0-9]+)_d70"
                         r"(?:_s(-?[1-9][0-9]*))?\.json", path)
    if match:
        kind, profile, period, shift = match.groups()
        case = (kind, int(shift or 0))
        require(case in LEAN_TT.get((profile, int(period)), ()), "wrong lean capture path")
        return archive(source, verify_spice, "tile", "tt", rev=profile,
                       period_ps=int(period), lean_case=case)
    if path == "optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70_stress.json":
        return archive(source, verify_spice, "tile", "tt", rev=DIRECTED_FANOUT, period_ps=400)
    for rev, (period, phase) in SHIFTED_FANOUT.items():
        if path == f"optimized/traces/fanout_tt_tile_taper_wn1.15_{period}ps_d{phase}.json":
            return archive(source, verify_spice, "tile", "tt", rev=rev, period_ps=period)
    match = re.fullmatch(r"optimized/traces/fanout_(tt|ff|ss)_tile_taper(_wn1\.15)?_([0-9]+)ps\.json", path)
    if match:
        corner, width, period = match.groups()
        require(bool(width) == (period != "850"), f"wrong spine width in {path}")
        return archive(source, verify_spice, "tile", corner, rev="fanout", period_ps=int(period))
    match = re.fullmatch(r"macro/traces/(eight_)?(tt|ff|ss)\.json", path)
    if match:
        return archive(source, verify_macro, match[2], eight=bool(match[1]))
    if path == "sync/split/tile_tt.json":
        return archive(source, verify_sync, "tile", "tt", split=True)
    match = re.fullmatch(r"sync/(add2|tile)_(tt|ff|ss)\.json", path)
    if match:
        return archive(source, verify_sync, match[1], match[2])
    match = re.fullmatch(r"(tile|gasp)/(?:(v1b|tapered|sized|repair|grouped)/)?"
                         r"(dot4|tile)(?:_(ff|ss))?(?:_period([1-9][0-9]*))?\.json", path)
    require(match is not None, f"unknown physical case {path}")
    family, revision, name, corner, period = match.groups()
    require(family == "tile" or not (revision or corner or period), f"unknown GasP case {path}")
    rev = "gasp" if family == "gasp" else revision or "v1"
    return archive(source, verify_spice, name, corner or "tt", rev=rev,
                   period_ps=int(period) if period else None)


def lean_controls():
    from .lean import rejection
    traces = PHYSICAL / "lean/traces"
    return [
        archive(traces / "dot4_short_tt_460.json", rejection, "dot4", "short", 460, None,
                gate=302, misses=1, residual=.205653),
        archive(traces / "dot4_cut2_short_gds_tt_480_d70.json", rejection, "dot4_cut2", "short_gds", 480, 70,
                gate=234, misses=2, residual=.237231),
        archive(traces / "cut2_strong_gds_tt_480_d70.json", rejection, "cut2", "strong_gds", 480, 70,
                q_guards=[7.5, 47.5]),
        archive(traces / "cut2_strong_tt_480_d70.json", rejection, "cut2", "strong", 480, 70,
                errors={2: ([0, 10, 20, 30], [])}),
    ]


def inset_controls():
    """Keep pulse failures separate from the receiver read sweep on the 480 ps deck."""
    from .lean import rejection
    traces = PHYSICAL / "lean/traces"
    paths = [
        (traces / "cut2_inset_gds_tt_480_d70.json", 480, 0,
         dict(errors={3: ([8], []), 4: ([8, 9, 18], [])})),
        (traces / "cut2_inset_gds_tt_480_d70_s20.json", 480, 20, dict(errors={4: ([8], [])})),
        (traces / "cut2_inset_gds_tt_480_d70_s40.json", 480, 40, dict(q_guards=[12.5, 12.5])),
        (traces / "cut2_inset_gds_tt_440_d70.json", 440, 0,
         dict(runt=("f520", 1.61384), errors={
             1: ([8, 18, 28, 38], [7, 17, 27, 37]),
             3: ([26, 35, 37], [7, 8, 19, 29, 38]),
             4: ([27], [7, 8, 9, 17, 18, 19, 28, 29, 34, 38, 39]),
             5: ([], [8]),
         })),
        (PHYSICAL / "lean_pvt/traces/ff.json", 304, 0, dict(runt=("f512", 1.75342))),
    ]
    rows = []
    for path, period, shift, rules in paths:
        corner, phase = ("ff", 40) if period == 304 else ("tt", 70)
        row = archive(path, rejection, "cut2", "inset_gds", period, phase,
                      corner=corner, shift=shift, **rules)
        counts = rules.get("errors", {}).values()
        rows.append(row | dict(corner=corner, period_ps=period, shift_ps=shift,
                               unsettled_bits=sum(len(u) for u, _ in counts),
                               wrong_bits=sum(len(w) for _, w in counts)))
    return rows


def verify():
    """Require the full burst matrix even if an entire trace file disappears."""
    early_controls(json.loads((NATIVE / "bursts.json").read_bytes(), object_pairs_hook=unique))
    reports = []
    for corner in CORNERS:
        for variant in ("add2", "links", "ports"):
            path = PHYSICAL / f"arithmetic/traces/{corner}_{variant}.json"
            reports.append(archive(path, verify_spice, "add2", corner, variant == "links",
                                   ports=variant == "ports"))
        for name in WIDTHS:
            reports.append(archive(NATIVE / f"{name}_{corner}_trace.json", verify_native, name, corner))
    require(len(set(PHYSICAL_CASES)) == len(PHYSICAL_CASES), "duplicate physical trace")
    reports.extend(physical_case(path) for path in PHYSICAL_CASES)
    return reports


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--physical", action="append", metavar="PATH",
                        help="check a single case relative to wave-physical/surfing, repeatable")
    parser.add_argument("--json", action="store_true", help="print the measured trace summaries")
    options = parser.parse_args()
    try:
        rows = [physical_case(path) for path in options.physical] if options.physical else verify()
        if options.json:
            print(json.dumps(rows, indent=2, allow_nan=False))
            sys.exit(0)
        for row in rows:
            if row["kind"] == "extracted":
                case = f"{row['links'] + 3} stages"
            else:
                case = "ports" if row.get("ports") else "links" if row["links"] else row.get("revision", "")
            label = row["operation"] + (" " + case if case else "")
            note = ""
            if row.get("guards", {}).get("tx_10pct_ps", 1) <= 0:
                note += f", TX 10% guard failed ({row['guards']['tx_10pct_ps']} ps)"
            if row.get("common_spacer") is False:
                note += f", per-bit gap {row['min_pair_spacer_ps']:.3f} ps, no common spacer"
            print(f"{row['kind']} {label} {row['corner']} {row['period_ps']} ps"
                  f"  {row['launches']} words, peak {row['peak_inflight']} in flight{note}")
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
