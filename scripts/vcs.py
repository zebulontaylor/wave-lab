#!/usr/bin/env python3
"""Run one WavePipe testbench in the matching source tree on CAE."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

BASELINE = "Y-2026.03_Full64"
CORNERS = ("tt", "ff", "ss")
GATE_CASES = [("tt", 900, 2), ("ff", 570, 2), ("ss", 3576, 2), ("tt", 2000, 1)]
CLOCK_PROBES = {
    "wave-autoclock": ("autoclock_tb", ("cells.v", "sensor.v", "controller.sv", "autoclock_tb.sv")),
    "wave-oscillator": ("oscillator_tb", ("cells.v", "routed.v", "oscillator_tb.sv")),
}
CLOCK_LOGS = {"autoclock_tb": "clock.log", "oscillator_tb": "events.log", "wave_strobe_tb": "events.log"}
GATE_PROJECTS = ("wave-gate", "wave-elastic", "wave-closedloop", "wave-pvt", "wave-pareto",
                 "wave-fec-gate", "wave-int8-gate", "wave-strobe")
# (dot latency, scalar PEs per group edge). A zero group selects a scheduled dot.
WS4 = {"pipe1": (1, 0), "pipe2": (2, 0), "pipe4": (4, 0),
       "group1": (7, 1), "group2": (3, 2), "group4": (1, 4)}
RV32_GRAPH = ("surfing/exec/rv32_surf_graph.sv", "rtl/rv32_surf_exec.sv")
RV32_EARLY = ("wave-rv32-dual-early-pulses", "wave-rv32-scoreboard-pulses", "wave-rv32-busy-pulses")
RV32_DUAL = ("wave-rv32-dual", "wave-rv32-dual-pulses", "wave-rv32-dual-short-pulses",
             "wave-rv32-scoreboard", "wave-rv32-busy", *RV32_EARLY)
RV32_PC = tuple("wave-rv32-pc-only" + timing + suffix for timing in ("", "-tt")
                for suffix in ("", "-pulses"))
RV32_DOT = ("wave-rv32-dot", "wave-rv32-dot-pulses")
RV32_CONTROL = tuple("wave-rv32-"+kind+suffix for kind in ("control", "ops", "burst", "fast", "state")
                     for suffix in ("", "-pulses"))
RV32_EXEC = {
    "wave-rv32-surf": RV32_GRAPH,
    "wave-rv32-selected": ("build/rv32_surf/selected/rv32_surf_graph.sv", "rtl/rv32_surf_exec.sv"),
    "wave-rv32-retimed": (*RV32_GRAPH, "rtl/rv32_surf_retimed.sv"),
    "wave-rv32-dot": (*RV32_GRAPH, "surfing/dot8/rv32_surf_dot_exec.sv"),
    "wave-rv32-dot-pulses": (*RV32_GRAPH, "surfing/dot8/rv32_surf_dot_pulses.sv"),
    "wave-rv32-pulses": ("surfing/exec/rv32_surf_pulses.sv",),
    "wave-rv32-slow": ("build/rv32_surf/rv32_surf_slow.sv",),
    "wave-rv32-ff": ("build/rv32_surf/rv32_surf_ff.sv",),
    "wave-rv32-calibrated": ("build/rv32_surf/rv32_surf_calibrated.sv",),
}


def control_sources(project):
    timed = project.endswith("-pulses")
    if project.startswith("wave-rv32-state"):
        module = "state_cut_pulses" if timed else "state_cut_graph"
        return (f"build/rv32_surf/state/{module}.sv", "surfing/state_cut/core.sv",
                "surfing/state_cut/rv32_surf_state_tb.sv")
    if project.startswith("wave-rv32-burst"):
        files = [*RV32_GRAPH, "surfing/control_burst/rv32_surf_burst.sv", "surfing/control_burst/pair.sv"]
        if timed:
            files.append("build/rv32_surf/rv32_surf_burst_pulses.sv")
    else:
        files = ["build/rv32_surf/rv32_surf_target_clock.sv"] if timed else list(RV32_GRAPH)
        files.append("surfing/control/rv32_surf_target.sv")
        if project.startswith(("wave-rv32-ops", "wave-rv32-fast")):
            model = "pulses" if timed else "exec"
            core = "fast" if project.startswith("wave-rv32-fast") else "ops"
            files.extend((f"build/rv32_surf/cones/rv32_surf_logic_{model}.sv", f"rtl/rv32_surf_{core}.sv"))
        else:
            files.append("rtl/rv32_surf_control.sv")
    return (*files, "rtl/rv32_surf_retimed.sv", "tb/rv32_surf_control_tb.sv")


def dual_sources(project):
    files = ["rtl/sll.sv", "rtl/rv32_core.sv"]
    if project in RV32_EARLY or project == "wave-rv32-dual-short-pulses":
        name = "early" if project in RV32_EARLY else "short"
        files.extend((f"build/rv32_surf/rv32_surf_{name}_pulses.sv", f"build/rv32_surf/{name}_pair.sv"))
    else:
        if project.endswith("-pulses"):
            files.append("build/rv32_surf/rv32_surf_burst_pulses.sv")
        files.append("surfing/control_burst/pair.sv")
    files.append("surfing/dual/rv32_surf_dual.sv")
    if project.startswith("wave-rv32-scoreboard"):
        files.append("surfing/dual/scoreboard/rv32_surf_scoreboard.sv")
    if project.startswith("wave-rv32-busy"):
        files.extend(("surfing/dual/scoreboard/rv32_surf_busy.sv",
                      "surfing/dual/scoreboard/rv32_surf_raw.sv"))
    return (*files, "surfing/dual/bench/rv32_dual_tb.sv")


FEC_STREAM = ("build/fec/syndrome/fec8x30.sv", "build/fec/syndrome/fec_stream.sv")
FEC_BANK = "surfing/fec/gearbox/fec_bank.sv"
FEC_ENCODER = ("elastic/wave_boundary.sv", "build/fec/encoder/fec_tx_maps.sv",
               "surfing/fec/encoder/fec_encode_stream.sv")
FEC_EVAL = ("build/fec/eval/fec_chien.sv", "build/fec/eval/fec_eval.sv")
FEC_KEY = "surfing/fec/key/fec_key.sv"
FEC_KEY4 = "surfing/fec/key/interleaved/fec_key4.sv"
FEC_RX = (*FEC_STREAM, *FEC_EVAL, FEC_KEY, "surfing/fec/rx/fec_rx.sv")
FEC_LINK = (*FEC_RX, *FEC_ENCODER, FEC_BANK, "surfing/fec/gearbox/fec_link.sv")
FEC_LINK_PROJECTED = (*FEC_ENCODER, "build/fec/pulses/projected_tx.sv", "build/fec/pulses/projected.sv",
                      FEC_STREAM[1], FEC_EVAL[1], FEC_KEY, "surfing/fec/rx/fec_rx.sv")
FEC_PRODUCTS_RX = ("fec_products_rx_tb", (*FEC_STREAM, FEC_KEY, FEC_EVAL[0],
                   "build/fec/products_path/fec_eval.sv", "build/fec/products_path/fec_pow3.sv",
                   "surfing/fec/rx/fec_rx.sv", "surfing/fec/eval/products/fec_products_rx_tb.sv"),
                   "products_path/products.hex")
FEC_SPARSE = ("fec_sparse_tb", ("build/fec/sparse/design.sv", "surfing/fec/sparse/fec_sparse.sv",
                                FEC_KEY, "surfing/fec/sparse/fec_sparse_tb.sv"), "sparse/sparse.hex")
FEC_PAIR = ("fec_pair_tb", (*FEC_STREAM, FEC_KEY, FEC_EVAL[0], "build/fec/pair/fec_eval.sv",
                          "build/fec/pair/fec_pow3.sv", "build/fec/pair/fec_rx.sv",
                          "surfing/fec/eval/products/pair/fec_pair_tb.sv"), "pair/products.hex")
FEC = {
    "wave-fec": ("fec_tb", ("build/fec/syndrome/fec4.sv", "build/fec/syndrome/fec8.sv", *FEC_STREAM,
                            "surfing/fec/bench/fec_tb.sv"), "bench/fec.hex"),
    "wave-fec-pulses": ("fec_pulses_tb", ("build/fec/pulses/cones.sv",
                                        "surfing/fec/bench/fec_pulses_tb.sv"), "bench/kernels.hex"),
    "wave-fec-bank": ("fec_bank_tb", (*FEC_STREAM, FEC_BANK, "surfing/fec/bench/fec_bank_tb.sv"), "bench/bank.hex"),
    "wave-fec-tx-group4": ("fec_tx_group_tb", ("build/fec/encoder/group4/fec_tx_group4.sv",
                                               "surfing/fec/encoder/group4/fec_tx_group_tb.sv"),
                            "encoder/group4/encoder.hex"),
    "wave-fec-tx": ("fec_tx_tb", (*FEC_ENCODER, "surfing/fec/encoder/fec_tx_tb.sv"), "encoder/encoder.hex"),
    "wave-fec-tx-pulses": ("fec_tx_tb", (*FEC_ENCODER, "build/fec/encoder/fec_tx_tail_pulses.sv",
                                       "surfing/fec/encoder/fec_tx_tb.sv"), "encoder/encoder.hex"),
    "wave-fec-sparse": FEC_SPARSE,
    "wave-fec-sparse-pulses": FEC_SPARSE,
    "wave-fec-pair": FEC_PAIR,
    "wave-fec-pair-phase": FEC_PAIR,
    "wave-fec-pair-trained": FEC_PAIR,
    "wave-fec-products-rx": FEC_PRODUCTS_RX,
    "wave-fec-products-rx-trained": FEC_PRODUCTS_RX,
    "wave-fec-roundtrip": ("fec_roundtrip_tb", (*FEC_ENCODER, "build/fec/encoder/fec_tx_tail_pulses.sv",
                           "build/fec/pulses/register.sv", FEC_STREAM[1], FEC_EVAL[1], FEC_KEY,
                           "surfing/fec/rx/fec_rx.sv", "surfing/fec/rx/fec_roundtrip_tb.sv"), "rx/roundtrip.hex"),
    "wave-fec-roundtrip-projected": ("fec_roundtrip_tb", (*FEC_LINK_PROJECTED,
                                    "surfing/fec/rx/fec_roundtrip_tb.sv"), "rx/roundtrip.hex"),
    "wave-fec-link-projected": ("fec_projected_tb", (*FEC_LINK_PROJECTED, FEC_BANK,
                                "build/fec/link_projected/fec_link_projected.sv",
                                "surfing/fec/gearbox/fec_projected_tb.sv"), "link_projected/link.hex"),
    "wave-fec-products": ("fec_products_tb", (*FEC_EVAL, *FEC_STREAM, FEC_KEY,
                          *(f"build/fec/products/fec_{name}.sv" for name in ("pow3", "pow5", "pow17", "pow15", "mul2")),
                          "surfing/fec/eval/products/fec_products_tb.sv"), "products/products.hex"),
    "wave-fec-eval": ("fec_eval_tb", (*FEC_EVAL, "surfing/fec/eval/fec_eval_tb.sv"), "eval/eval.hex"),
    "wave-fec-key4": ("fec_key4_tb", (FEC_KEY4,
                                     "surfing/fec/key/interleaved/fec_key4_tb.sv"), "key4/key4.hex"),
    "wave-fec-key": ("fec_key_tb", (FEC_KEY, "surfing/fec/key/fec_key_tb.sv"), "key/key.hex"),
    "wave-fec-lane": ("fec_lane_tb", ("build/fec/encoder/group4/fec_tx_group4.sv",
                       "build/fec/fold/fec_stripe2.sv", "build/fec/balanced/fec8x30.sv",
                       "build/fec/eval/fec_eval_local.sv", FEC_KEY4, "surfing/fec/rx/fec_mask_dispatch.sv",
                       "build/fec/rx_lane/fec_lane.sv", "surfing/fec/rx/fec_lane_tb.sv"), "rx_lane/lane.hex"),
    "wave-fec-rx-key4": ("fec_rx_key4_tb", (*FEC_STREAM, *FEC_EVAL, "build/fec/eval/fec_eval_local.sv", FEC_KEY4,
                         "surfing/fec/rx/fec_mask_dispatch.sv", "build/fec/rx_key4/fec_rx_key4.sv",
                         "surfing/fec/rx/fec_rx_key4_tb.sv"), "rx_key4/key4_rx.hex"),
    "wave-fec-rx": ("fec_rx_tb", (*FEC_RX, "build/fec/rx/config.sv", "surfing/fec/rx/fec_rx_tb.sv"), "rx/rx.hex"),
    "wave-fec-rx-pulses": ("fec_rx_tb", ("build/fec/pulses/register.sv", FEC_STREAM[1], FEC_EVAL[1],
                                       FEC_KEY, "surfing/fec/rx/fec_rx.sv", "build/fec/rx/config.sv",
                                       "surfing/fec/rx/fec_rx_tb.sv"), "rx/rx.hex"),
    "wave-fec-rx-projected": ("fec_rx_tb", ("build/fec/pulses/projected.sv", FEC_STREAM[1], FEC_EVAL[1],
                                          FEC_KEY, "surfing/fec/rx/fec_rx.sv", "build/fec/rx/config.sv",
                                          "build/fec/rx/projected_tb.sv"), "rx/rx.hex"),
    "wave-fec-channel": ("fec_link_tb", (*FEC_LINK, "surfing/fec/gearbox/fec_link_tb.sv"), "link/link.hex"),
    "wave-fec-link": ("fec_link_tb", (*FEC_LINK, "surfing/fec/gearbox/fec_link_tb.sv"), "link/link.hex"),
    "wave-fec-striped": ("fec_striped_tb", (*FEC_LINK, "build/fec/striped/fec_stripe_maps.sv",
                                         "surfing/fec/gearbox/fec_striped.sv",
                                         "surfing/fec/gearbox/fec_link_tb.sv"), "link/link.hex"),
    "wave-fec-fold": ("fec_fold_tb", ("build/fec/fold/fec8x30.sv", "build/fec/fold/fec_stream.sv",
                                   "build/fec/fold/fec_stripe2.sv", "build/fec/fold/fec_stripe4.sv",
                                   "surfing/fec/fold/fec_fold_tb.sv"), "fold/fold.hex"),
}

TESTS = {
    **{name: (top, files) for name, (top, files, image) in FEC.items()},
    "wave-fec-shift": ("fec_shift_tb", ("build/fec/shift/shift.sv",)),
    "wave-fec-trained": ("fec_trained_tb", ("build/fec/trained/trained.sv",)),
    "wave-defer": ("defer_tb", ("build/defer/dot_bias/events.sv", "surfing/defer/defer_tb.sv")),
    "wave-rv32-pc-board-pulses": ("rv32_pc_board_tb", (
        "rtl/sll.sv", "rtl/rv32_core.sv", "build/rv32_surf/pc_board/pc_board_pulses.sv",
        "surfing/pc_board/core.sv", "surfing/pc_board/bench/rv32_pc_board_tb.sv")),
    **{project: ("rv32_pc_only_tb", (
        ("build/rv32_surf/pc_tt/" if "-tt" in project else "build/rv32_surf/pc/") +
        ("pc_only_pulses.sv" if project.endswith("-pulses") else "pc_only_graph.sv"),
        "surfing/pc_only/core.sv", "surfing/pc_only/bench/rv32_pc_only_tb.sv"))
        for project in RV32_PC},
    **{project: ("rv32_dual_tb", dual_sources(project)) for project in RV32_DUAL},
    **{project: ("rv32_surf_state_tb" if project.startswith("wave-rv32-state") else "rv32_surf_control_tb",
                 control_sources(project)) for project in RV32_CONTROL},
    "wave-physical": ("parity_gate_tb", ("gate/cells.v", "build/route/parity_wave/routed.v",
                                         "gate/parity_gate_tb.sv")),
    "wave-csa-explore": ("csa_explore_tb", ("rtl/csa_explore/dot4csa_explore.sv",
                                            "tb/csa_explore_tb.sv")),
    "wave-array": ("dot4_tb", ("rtl/dot4.sv", "rtl/dot4csa.sv", "rtl/dot4cut.sv",
                               "rtl/dot4_tile.sv", "tb/dot4_tb.sv")),
    "wave-ws4": ("ws4_tb", ("rtl/ws4/ws4_array.sv", "tb/ws4_tb.sv")),
    "wave-m2-fast": ("ws4_m2_fast_tb", ("rtl/ws4/ws4_macro.sv", "rtl/ws4/ws4_m2_macro.sv",
                                         "rtl/ws4/ws4_m2_fast_shell.sv", "rtl/ws4/ws4_m2_array.sv",
                                         "tb/ws4_m2_fast_tb.sv")),
    "wave-int8": ("int8_tb", ("rtl/int8/int8_mul.sv", "rtl/int8/int8_array.sv", "tb/int8_tb.sv")),
    "wave-int8-mapped": ("int8_tb", ("build/int8/region.sv", "rtl/int8/int8_array.sv", "tb/int8_tb.sv")),
    "wave-int8-sliced": ("int8_tb", ("rtl/int8/int8_sliced.sv", "rtl/int8/int8_mul.sv",
                                     "rtl/int8/int8_array.sv", "tb/int8_tb.sv")),
    "wave-int8-sliced-mapped": ("int8_tb", ("rtl/int8/int8_sliced.sv", "build/int8/region.sv",
                                            "rtl/int8/int8_array.sv", "tb/int8_tb.sv")),
    "wave-int8-fast": ("int8_fast_tb", ("rtl/int8/int8_fast.sv", "rtl/int8/int8_mul.sv",
                                        "rtl/int8/int8_array.sv", "tb/int8_fast_tb.sv")),
    "wave-int8-fast-mapped": ("int8_fast_tb", ("rtl/int8/int8_fast.sv", "build/int8/region.sv",
                                               "rtl/int8/int8_array.sv", "tb/int8_fast_tb.sv")),
    "wave-array-elastic": ("elastic_tile_tb", ("rtl/dot4.sv", "rtl/dot4_tile.sv",
                                             "elastic/wave_boundary.sv", "elastic/elastic_tile.sv",
                                             "elastic/elastic_tile_tb.sv")),
    "wave-tiled": ("tiled_tb", ("rtl/dot4.sv", "rtl/dot4cut.sv", "rtl/dot4csa.sv",
                               "rtl/dot4compact.sv", "rtl/tiled.sv", "rtl/tiledcsa.sv",
                               "rtl/tiledcompact.sv", "tb/tiled_tb.sv")),
    "wave-surfing": ("surfing_tb", ("build/surfing/tile.sv", "rtl/dot4.sv", "rtl/dot4_tile.sv",
                                    "surfing/surfing_tb.sv")),
    "wave-surfing-single-rail": ("single_rail_tile_tb", (
        "build/surfing/single_rail/gates.v", "build/surfing/single_rail/mapped.v",
        "build/surfing/single_rail/collapsed.v", "rtl/dot4cut.sv", "rtl/tiled.sv",
        "surfing/single_rail/tile_tb.sv")),
    "wave-surfing-single-rail-dot": ("single_rail_dot_tb", (
        "build/surfing/single_rail_dot/gates.v", "build/surfing/single_rail_dot/mapped.v",
        "build/surfing/single_rail_dot/collapsed.v", "rtl/dot4.sv", "surfing/single_rail/dot_tb.sv")),
    "wave-clock": ("wave_clock_tb", ("calibration/wave_clock.sv", "calibration/wave_clock_tb.sv")),
    "wave-strobe-control": ("wave_strobe_control_tb", ("calibration/wave_clock.sv",
                            "calibration/strobe/wave_strobe_control.sv",
                            "calibration/strobe/wave_strobe_control_tb.sv")),
    "wave-small": ("small_hd_tb", ("rtl/small_hd.sv", "tb/small_hd_tb.sv")),
    "wave-fixtures": ("replay_tb", ("gate/fixtures/replay_tb.sv",)),
    "wave-rv32": ("rv32_tb", ("rtl/sll.sv", "rtl/rv32_core.sv", "tb/rv32_tb.sv")),
    **{project: ("rv32_surf_tb", ("rtl/sll.sv", "rtl/rv32_core.sv", *execution,
                                 "rtl/rv32_surf_dot8.sv" if project in RV32_DOT else "rtl/rv32_surf_core.sv",
                                 "tb/rv32_surf_tb.sv"))
       for project, execution in RV32_EXEC.items()},
}


def run(folder, name, *cmd):
    path = folder / (name + ".log")
    with path.open("w") as log:
        result = subprocess.run(["synopsys-run", *cmd], cwd=folder, stdout=log,
                                stderr=subprocess.STDOUT)
    text = path.read_text(errors="replace")
    if result.returncode:
        print(text, file=sys.stderr)
        raise SystemExit(result.returncode if result.returncode > 0 else 128 - result.returncode)
    return text


def closedloop_cases(folder):
    # The controller chooses the period at run time. The receiver's capture
    # index is fixed at compile time and checked independently in the PASS line.
    depth = folder / "capture_cycles.txt"
    latency = 2
    if depth.exists():
        if depth.read_bytes() != b"3\n":
            raise ValueError("expected a three-cycle closed-loop trial")
        latency = 3
    return [(tag, None, latency) for tag in CORNERS], latency


def dot_captures(folder, output):
    # The bench first interrupts three DOT8s with all-zero operands.
    pairs = [(0, 0)] * 3
    for line in (folder / "rv32_surf_1.log").read_text().splitlines():
        fields = line.split()
        if fields[1] == "P":
            pairs.append(tuple(int(v, 16) for v in fields[2:]))
    rows = re.findall(r"^SURF_DOT_CAPTURE issue=(\d+) lo=(\w+) hi=(\w+) lo_ps=(\d+) hi_ps=(\d+)$",
                      output, re.MULTILINE)
    if len(rows) != len(pairs):
        raise SystemExit("Incomplete DOT8 captures in simulation.log")
    previous = 0
    for i, (issue, lo, hi, start, end) in enumerate(rows):
        if (int(issue) != i+1 or (int(lo, 16), int(hi, 16)) != pairs[i] or
                int(start) <= previous or int(end)-int(start) != 640):
            raise SystemExit(f"Wrong DOT8 capture {i+1} in simulation.log")
        previous = int(end)
    return len(rows)


def gate_cases(path, max_latency=2):
    if path.resolve() != path.absolute():
        raise ValueError("linked gate trials cannot be staged")
    cases = json.loads(path.read_text())
    if not isinstance(cases, list) or not cases:
        raise ValueError("expected a nonempty list of gate cases")
    seen = set()
    for case in cases:
        if not isinstance(case, list) or len(case) != 3:
            raise ValueError("expected [corner, period_ps, latency]")
        corner, period, latency = case
        if (corner not in CORNERS or type(period) is not int or period < 1
                or type(latency) is not int or not 1 <= latency <= max_latency):
            raise ValueError(f"invalid gate case {case}")
        if (corner, period) in seen:
            raise ValueError(f"duplicate trace name {corner}_{period}")
        seen.add((corner, period))
    return cases


def pvt_cases(path, library=None):
    """Validate every name used as a filename, compiler define and log prefix."""
    if path.resolve() != path.absolute():
        raise ValueError("linked PVT trials cannot be staged")
    tags = json.loads(path.read_text())
    if not isinstance(tags, list) or not tags:
        raise ValueError("expected a nonempty PVT case list")
    for tag in tags:
        if not isinstance(tag, str) or not re.fullmatch(r"(tt|ff|ss)_(n40|025|100)C_1v[0-9]{2}", tag):
            raise ValueError(f"invalid PVT tag {tag!r}")
    if len(set(tags)) != len(tags):
        raise ValueError("duplicate PVT case")
    # Only the local checkout has the pinned library manifest.
    if library is not None:
        data = json.loads(library.read_text())
        if (not isinstance(data, dict) or not isinstance(data.get("corners"), dict)
                or not set(tags) <= data["corners"].keys()):
            raise ValueError("unknown PVT corner in library manifest")
    return tags


def pvt_schedule(directory, library=None):
    """Only corners explicitly listed in pvt_stops.json may complete without launches."""
    path = directory / "pvt_cases.json"
    tags = pvt_cases(path, library)
    files = [path.name]
    stops = set()
    path = directory / "pvt_stops.json"
    if path.exists() or path.is_symlink():
        stops = set(pvt_cases(path))
        if not stops <= set(tags):
            raise ValueError("PVT stop cases must occur in pvt_cases.json")
        files.append(path.name)
    controls = [directory / f"control_{tag}.sdf" for tag in tags]
    if any(p.exists() or p.is_symlink() for p in controls):
        if any(p.is_symlink() or not p.is_file() for p in controls):
            raise ValueError("expected a regular controller SDF for every selected PVT case")
        files.extend(p.name for p in controls)
    return [(tag, None, 0 if tag in stops else 2) for tag in tags], files


def stage_vectors(trial):
    """Only custom gates read stimulus from a file in the trial directory."""
    manifest = trial / "manifest.json"
    vectors = trial / "vectors.hex"
    if trial.resolve() != trial or manifest.is_symlink() or vectors.is_symlink():
        raise ValueError("linked gate trials or vector inputs cannot be staged")
    # --sources also lists the files for a new, empty closed-loop trial.
    if manifest.exists() and not manifest.is_file():
        raise ValueError("expected a regular manifest.json")
    data = json.loads(manifest.read_text()) if manifest.exists() else {}
    if not isinstance(data, dict) or not isinstance(data.get("sha256", {}), dict):
        raise ValueError("invalid gate manifest")
    checksums = data.get("sha256", {})
    if "custom" not in data and vectors.name not in checksums and not vectors.exists():
        return False
    if not isinstance(data.get("custom"), dict) or not vectors.is_file():
        raise ValueError("vectors.hex needs a custom manifest and a regular data file")
    ports = (data.get("launches"), data.get("captures"))
    if not all(isinstance(bits, list) and 1 <= len(bits) <= 64 for bits in ports):
        raise ValueError("vectors.hex needs between 1 and 64 launch and capture bits")
    width = sum(map(len, ports))
    digits = (width + 3) // 4
    size = 10000 * (digits + 1)
    with vectors.open("rb") as stream:
        payload = stream.read(size + 1)
    if len(payload) != size:
        raise ValueError(f"vectors.hex needs 10000 lines of {digits} hex digits")
    if hashlib.sha256(payload).hexdigest() != checksums.get(vectors.name):
        raise ValueError("vectors.hex does not match manifest.json")
    # Reject readmemh directives, whitespace and nonzero high padding bits.
    pattern = re.compile(rb"[0-9a-f]{%d}\n" % digits)
    for line, row in enumerate(payload.splitlines(keepends=True), 1):
        if not pattern.fullmatch(row) or int(row, 16).bit_length() > width:
            raise ValueError(f"invalid {width}-bit word on vectors.hex line {line}")
    return True


def check_annotation(log, expected):
    """Require one clean, maximum-delay annotation per file and instance."""
    filenames = re.findall(r'SDF file:\s*"([^"]+)"', log)
    scopes = re.findall(r'Annotation scope:\s*(\S+)', log)
    choices = re.findall(r'MTM selection:\s*"([^"]+)"', log)
    pairs = expected.items() if isinstance(expected, dict) else expected
    if (len(filenames) != len(expected) or len(scopes) != len(expected)
            or sorted(zip(filenames, scopes)) != sorted(pairs) or choices != ["MAXIMUM"] * len(expected)):
        raise ValueError("wrong SDF file, annotation scope or delay selection")
    for label in ("warnings", "errors"):
        counts = re.findall(rf"Total {label}:\s*(\d+)", log)
        if counts != ["0"] * len(expected):
            raise ValueError(f"missing or nonzero SDF {label}")
    if re.search(r"Warning-\[SDF|Error-\[", log, re.I):
        raise ValueError("SDF annotation diagnostics")


def check_gate_inputs(trial, names):
    """Check generated gate inputs before staging and on CAE."""
    files = [trial / name for name in names]
    manifest = trial / "manifest.json"
    if any(path.resolve() != path for path in [manifest, *files]):
        raise ValueError("linked gate inputs")
    data = json.loads(manifest.read_text())
    if not isinstance(data, dict) or not isinstance(data.get("sha256"), dict):
        raise ValueError("expected sha256 entries in manifest.json")
    for path in files:
        if hashlib.sha256(path.read_bytes()).hexdigest() != data["sha256"].get(path.name):
            raise ValueError(f"{path.name} does not match manifest.json")


def run_int8_gate(folder, shared, trial):
    # The bench reads the vectors from the simulator's working directory.
    (folder / "vectors.hex").write_bytes((trial / "vectors.hex").read_bytes())
    log = run(folder, "compile", *shared, "-timescale=1ps/1fs", "+maxdelays", "+sdfverbose", "-o", "simv")
    sdf = f"../gate/{trial.name}/power.sdf"
    manifest = trial / "manifest.json"
    lanes = json.loads(manifest.read_text()).get("lanes", 1) if manifest.exists() else 1
    if lanes not in (1, 2):
        raise ValueError("expected one or two INT8 lanes")
    scopes = ["power_tb.dut"] if lanes == 1 else ["power_tb.dut.lane0", "power_tb.dut.lane1"]
    check_annotation(log, [(sdf, scope) for scope in scopes])
    text = run(folder, "simulation", "./simv", "-exitstatus", "+sdfverbose")
    print(text, end="")
    passes = re.findall(r"^PASS power_tb\b.*$", text, re.MULTILINE)
    if (len(passes) != 1 or not re.fullmatch(r"PASS power_tb period_ps=[1-9]\d* checked=[1-9]\d*", passes[0])
            or re.search(r"Warning-\[SDF|Error-\[|Timing violation", text, re.I)):
        raise ValueError("Inspect simulation.log for an annotation or capture failure")
    for name in ("power.log", "results.log"):
        path = folder / name
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"missing or empty {name}")


def gate_run(folder, binary, top, corner, period, latency):
    # A calibrated receiver selects the period from its own sensor.
    name = corner if period is None else f"{corner}_{period}"
    args = [] if period is None else [f"+period_ps={period}", f"+expect_cycles={latency}"]
    print(f"Simulating {name}", flush=True)
    if top in CLOCK_LOGS:
        marker = rf"^PASS {top}$"
        if top == "wave_strobe_tb":
            args.append(f"+trace={name}_events.log")
    else:
        args.append(f"+trace={name}_events.log")
        if latency == 0:
            marker = rf"^PASS {top} safe_stop=1 checked=0$"
        else:
            marker = rf"^PASS {top} period_ps=([1-9]\d*) expect_cycles={latency} checked=10000(?: |$)"
    text = run(folder, name, "./" + binary, "-exitstatus", "+sdfverbose", *args)
    passes = re.findall(rf"^PASS {top}\b.*$", text, re.MULTILINE)
    match = re.match(marker, passes[0]) if len(passes) == 1 else None
    if (not match or (period is not None and int(match[1]) != period)
            or re.search(r"Warning-\[SDF|Error-\[|Timing violation", text, re.I)):
        raise ValueError(f"Inspect {name}.log for an annotation or capture failure")
    if top in CLOCK_LOGS:
        trace = folder / f"{corner}_{CLOCK_LOGS[top]}"
        if not trace.is_file() or not trace.stat().st_size:
            raise ValueError(f"missing clock trace {trace.name}")
    print(passes[0])


def run_gates(folder, shared, top, gate_dir, cases, calibrated, control=False):
    compiled = set()
    first_failure = 0
    for corner, period, latency in cases:
        binary = "simv_" + corner
        try:
            if corner not in compiled:
                log = run(folder, "compile_" + corner, *shared, "-timescale=1ps/1fs", "+maxdelays",
                          "+sdfverbose", "+define+CORNER_" + corner.upper(),
                          "-Mdir=csrc_" + corner, "-o", binary)
                path = Path("..") / gate_dir.relative_to("build")
                instance = "sensor" if top == "autoclock_tb" else "dut"
                expected = {str(path / (corner + ".sdf")): top + "." + instance}
                if calibrated:
                    expected[str(path / ("sensor_" + corner + ".sdf"))] = top + ".sensor"
                if control:
                    expected[str(path / ("control_" + corner + ".sdf"))] = top + ".control"
                if top == "wave_strobe_tb":
                    sdf = str(path / (corner + ".sdf"))
                    expected = [(sdf, top + ".dut.strobe"), (sdf, top + ".sweep"),
                                (str(path / ("sensor_" + corner + ".sdf")), top + ".sensor")]
                check_annotation(log, expected)
                compiled.add(corner)
            gate_run(folder, binary, top, corner, period, latency)
        except (SystemExit, ValueError) as error:
            print(f"FAIL {corner}: {error}", file=sys.stderr, flush=True)
            first_failure = first_failure or (error.code if isinstance(error, SystemExit) else 1)
            if period is not None:
                break
    if first_failure:
        raise SystemExit(first_failure)


def generic_sources(root, trial):
    """Read the per-run plan. Each netlist defines its own settled module."""
    if not trial or not re.fullmatch(r"run\.[a-zA-Z0-9]{8}", trial):
        raise ValueError("wave-generic needs a generated run directory")
    directory = Path("build/vcs") / trial
    plan_file = directory / "plan.json"
    plan = json.loads((root / plan_file).read_text())
    if not isinstance(plan, dict) or not plan:
        raise ValueError("expected a nonempty generic benchmark plan")
    files = [plan_file, *(directory / name for name in ("vcs.py", "prepare.py", "manifest.json", "reference.py"))]
    cases = []
    for top, mode in plan.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", top) or mode not in ("rtl", "mapped"):
            raise ValueError("invalid generic benchmark or mode")
        base = directory / top
        sources = [base / "rtl.sv", base / "generic_tb.sv"]
        if mode == "mapped":
            sources.extend(base / name for name in ("gates.v", "mapped.v", "collapsed.v"))
            files.extend(base / name for name in ("interface.json", "design.json", "proof.json",
                                                   "small.lib", "gates.ys"))
        files.extend(sources)
        files.append(base / "vectors.hex")
        cases.append((top, mode, sources))
    return files, cases


def run_generic(root, folder, cases):
    for top, mode, sources in cases:
        binary = "./simv_" + top
        run(folder, "compile_" + top, "vcs", "-full64", "-sverilog", "-top", "generic_tb",
            *[str(root / path) for path in sources], "-timescale=1ns/1ps", "-o", binary)
        vectors = root / sources[0].with_name("vectors.hex")
        output = run(folder, "simulation_" + top, binary, "-exitstatus", "+vectors=" + str(vectors))
        print(output, end="")
        marker = f"PASS generic_tb top={top} mode={mode} launches=10000"
        if output.splitlines().count(marker) != 1:
            raise SystemExit(f"Expected {marker} in simulation_{top}.log")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", choices=[*TESTS, *CLOCK_PROBES, *GATE_PROJECTS, "wave-surfing-optimized",
                                            "wave-generic"])
    parser.add_argument("trial", nargs="?", help="generated gate or generic run, surfing variant or idle")
    parser.add_argument("--sources", action="store_true", help="list files to stage from the project")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    probe = args.project in CLOCK_PROBES
    gate_dir = Path("build") / (args.project.split("-", 1)[1] if probe else "gate")
    cases = []
    extra = []
    control = False
    calibrated = args.project in ("wave-closedloop", "wave-pvt")
    if probe or args.project in GATE_PROJECTS:
        if not args.trial or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", args.trial):
            parser.error(f"{args.project} needs one trial directory name")
        gate_dir /= args.trial
    if args.project == "wave-generic":
        try:
            design = root.parent / "wave-array" if args.sources else root
            sources, benchmarks = generic_sources(design, args.trial)
        except (OSError, ValueError) as error:
            parser.error(str(error))
        top = "generic_tb"
    elif probe:
        top, names = CLOCK_PROBES[args.project]
        sources = [gate_dir / name for name in names]
        cases = [(tag, None, None) for tag in CORNERS]
    elif args.project == "wave-strobe":
        design = root.parent / "wave-physical" if args.sources else root
        top = "wave_strobe_tb"
        hdl = ("cells.v", "routed.v", "sensor.v", "wave_clock.sv", "wave_strobe_control.sv",
               "wave_strobe_presets.sv", "wave_strobe_tb.sv")
        data = ("table.json", "strobe.json", "sensor.json", "sdf.json",
                *(f"sensor_{tag}.sdf" for tag in CORNERS), *(f"raw_{tag}.sdf" for tag in CORNERS))
        try:
            check_gate_inputs(design / gate_dir, (*hdl, *data, *(tag + ".sdf" for tag in CORNERS)))
        except (ValueError, OSError) as error:
            parser.error(str(error))
        sources = [gate_dir / name for name in hdl]
        extra = [gate_dir / name for name in (*data, "manifest.json")]
        cases = [(tag, None, None) for tag in CORNERS]
    elif args.project == "wave-int8-gate":
        top = "power_tb"
        hdl = ("cells.v", "routed.v", "power_tb.sv")
        data = ("vectors.hex", "power.sdf")
        sources = [gate_dir / name for name in hdl]
        extra = [gate_dir / name for name in (*data, "manifest.json")]
        design = root.parent / "wave-physical" if args.sources else root
        try:
            check_gate_inputs(design / gate_dir, (*hdl, *data))
        except (ValueError, OSError) as error:
            parser.error(str(error))
    elif args.project in GATE_PROJECTS:
        design = root.parent / "wave-physical" if args.sources else root
        elastic = args.project == "wave-elastic"
        top = "elastic_gate_tb" if elastic else "gate_tb"
        sources = [gate_dir / "cells.v", gate_dir / "routed.v"]
        try:
            if calibrated:
                if args.project == "wave-pvt":
                    library = design / "pvt/lib/manifest.json" if args.sources else None
                    cases, files = pvt_schedule(design / gate_dir, library)
                    extra.extend(gate_dir / name for name in files)
                    control = any(name.startswith("control_") for name in files)
                else:
                    cases, latency = closedloop_cases(design / gate_dir)
                    if latency == 3:
                        extra.append(gate_dir / "capture_cycles.txt")
                sources.extend((gate_dir / "sensor.v", gate_dir / "controller.sv"))
                extra.extend(gate_dir / f"sensor_{tag}.sdf" for tag, _, _ in cases)
            else:
                manifest = gate_dir / "cases.json"
                extra.append(manifest)
                if args.project == "wave-fec-gate":
                    extra.append(gate_dir / "vectors.hex")
                cases = gate_cases(design / manifest, 16 if args.project in ("wave-pareto", "wave-fec-gate") else 2)
                if elastic:
                    if any(latency != 2 for _, _, latency in cases):
                        raise ValueError("the elastic tile requires two-cycle capture")
                    sources.append(gate_dir / "wave_boundary.sv")
            if args.sources and (calibrated or args.project == "wave-gate") and stage_vectors(design / gate_dir):
                extra.append(gate_dir / "vectors.hex")
        except (ValueError, OSError) as error:
            parser.error(str(error))
        sources.append(gate_dir / (top + ".sv"))
    elif args.project == "wave-surfing-optimized":
        if args.trial not in ("staggered", "fanout", "fused"):
            parser.error("choose one surfing variant from staggered, fanout, fused")
        top, base = TESTS["wave-surfing"]
        sources = [Path("build/surfing/optimized") / args.trial / "tile.sv", *base[1:]]
    else:
        if args.project in FEC:
            modes = [None]
            if args.project in ("wave-fec", "wave-fec-pulses"):
                modes.extend(("smoke", "full"))
            if args.project == "wave-fec-pulses":
                modes.append("clip")
            if args.trial not in modes:
                parser.error(f"invalid option for {args.project}")
            extra.append("build/fec/" + FEC[args.project][2])
        elif args.project == "wave-ws4":
            if args.trial not in WS4:
                parser.error("choose a WS4 variant from " + ", ".join(WS4))
        elif args.project == "wave-fec-trained":
            if args.trial not in ("fec4_wave", "fec8_wave", "fec_pow3_wave", "fec_pow15_wave"):
                parser.error("expected a FEC training profile name")
        elif args.project in ("wave-rv32-calibrated", "wave-rv32-ff"):
            if args.trial not in (None, "idle"):
                parser.error("the only calibrated RV32 option is idle")
        elif args.project == "wave-rv32-dot-pulses":
            if args.trial not in (None, "trace"):
                parser.error("the only timed DOT8 option is trace")
        elif args.trial is not None:
            parser.error(f"{args.project} does not accept a trial name")
        top, sources = TESTS[args.project]
        if args.project == "wave-physical":
            cases = GATE_CASES
        if args.project == "wave-surfing-single-rail":
            extra.append("build/surfing/single_rail/vectors.hex")
        if args.project == "wave-surfing-single-rail-dot":
            extra.append("build/surfing/single_rail_dot/vectors.hex")
        if top == "rv32_surf_tb":
            image = "extended.hex" if args.project == "wave-rv32-retimed" else "programs.hex"
            if args.project in RV32_DOT:
                image = "dot.hex"
            extra.append("build/rv32_surf/" + image)
        if args.project in RV32_CONTROL:
            extra.append("build/rv32_surf/control.hex")
        if args.project in RV32_DUAL:
            image = "dual.hex" if args.project.startswith("wave-rv32-dual") else "scoreboard.hex"
            extra.append("build/rv32_surf/" + image)
        if args.project in RV32_PC:
            image = "pc_tt.hex" if "-tt" in args.project else "pc.hex"
            extra.append("build/rv32_surf/" + image)
        if args.project == "wave-rv32-pc-board-pulses":
            extra.append("build/rv32_surf/board.hex")
    if args.sources:
        print(*sources, *extra, sep="\n")
        for corner in sorted({case[0] for case in cases}):
            print(gate_dir / (corner + ".sdf"))
        return
    folder = root / "build" / "vcs"
    folder.mkdir(parents=True, exist_ok=True)
    version = run(folder, "version", "vcs", "-full64", "-ID")
    match = re.search(r"Compiler version\s*=\s*VCS\s+(\S+)", version)
    if not match or match[1] != BASELINE:
        raise SystemExit(f"Expected VCS {BASELINE}. See version.log")
    print(f"VCS {BASELINE}  top {top}", flush=True)
    if args.project == "wave-generic":
        run_generic(root, folder, benchmarks)
        return
    shared = ["vcs", "-full64", "-sverilog", "-top", top, *[str(root / path) for path in sources]]
    timed_rv32 = args.project in ("wave-rv32-pulses", "wave-rv32-calibrated", "wave-rv32-ff")
    if args.project == "wave-fec-roundtrip-projected":
        shared.append("+define+FEC_ROUNDTRIP_PROJECTED")
    if args.project == "wave-fec-tx-pulses":
        shared.append("+define+FEC_TX_PULSES")
    if timed_rv32:
        shared.append("+define+TIMED_PULSES")
        if args.trial == "idle":
            shared.append("+define+RV32_SUPPRESS_IDLE")
    elif args.project == "wave-rv32-slow":
        shared.append("+define+TIMED_SLOW")
    elif args.project == "wave-rv32-retimed":
        shared.append("+define+COMPARE_RETIMED")
    elif args.project in RV32_DOT:
        shared.append("+define+DOT8")
    elif args.project in RV32_PC and "-tt" in args.project:
        shared.append("+define+RV32_PC_TT")
    elif args.project in RV32_DUAL:
        if args.project.startswith("wave-rv32-scoreboard"):
            shared.append("+define+RV32_SCOREBOARD")
        if args.project.startswith("wave-rv32-busy"):
            shared.append("+define+RV32_BUSY")
        if args.project.endswith("-pulses"):
            shared.append("+define+RV32_TIMED_BURST")
        if args.project in RV32_EARLY:
            shared.append("+define+RV32_EARLY_BURST")
        if args.project == "wave-rv32-dual-short-pulses":
            shared.append("+define+RV32_SHORT_BURST")
    elif args.project in RV32_CONTROL:
        if args.project.startswith(("wave-rv32-ops", "wave-rv32-fast")):
            shared.append("+define+RV32_OPS")
            if args.project.startswith("wave-rv32-fast"):
                shared.append("+define+RV32_FAST")
        if args.project.startswith("wave-rv32-burst"):
            shared.append("+define+RV32_BURST")
            if args.project.endswith("-pulses"):
                shared.append("+define+RV32_TIMED_BURST")
        elif args.project.startswith("wave-rv32-state"):
            if args.project.endswith("-pulses"):
                shared.append("+define+RV32_TIMED_STATE")
        elif args.project.endswith("-pulses"):
            shared.append("+define+RV32_TIMED_CONTROL")
    if cases:
        run_gates(folder, shared, top, gate_dir, cases, calibrated, control)
        return
    if args.project == "wave-int8-gate":
        try:
            run_int8_gate(folder, shared, root / gate_dir)
        except (OSError, ValueError) as error:
            raise SystemExit(str(error)) from error
        return
    if top == "ws4_tb":
        cycles, group = WS4[args.trial]
        shared.extend((f"+define+WS4_DOT_CYCLES={cycles}", f"+define+WS4_PE_GROUP={group}"))
        print(f"WS4 {args.trial} dot_cycles={cycles} pe_group={group}", flush=True)
    elif top == "ws4_m2_fast_tb":
        shared.append("+define+WS4_M2_FAST")
    timescale = "1ps/1ps" if top in ("int8_tb", "int8_fast_tb", "ws4_tb") else "1ns/1ps"
    run(folder, "compile", *shared, "-timescale=" + timescale, "-o", "simv")
    trace_dot = args.project == "wave-rv32-dot-pulses" and args.trial == "trace"
    control_trace = args.project in ("wave-rv32-control-pulses", "wave-rv32-ops-pulses", "wave-rv32-fast-pulses")
    options = ["+dot_trace"] if trace_dot else ["+target_trace"] if control_trace else []
    if args.project in ("wave-rv32-ops-pulses", "wave-rv32-fast-pulses"):
        options.append("+cone_trace")
    if args.project == "wave-fec-pulses" and args.trial == "clip":
        options.append("+clip")
    if args.project == "wave-fec-pair-phase":
        options.append("+bad_phase")
    output = run(folder, "simulation", "./simv", "-exitstatus", *options)
    if trace_dot:
        captures = dot_captures(folder, output)
        print(f"Checked {captures} DOT8 capture pairs in simulation.log")
        print(re.sub(r"^SURF_DOT_CAPTURE .*\n", "", output, flags=re.MULTILINE), end="")
    elif control_trace:
        if "SURF_TARGET issue=1 " not in output:
            raise SystemExit("Missing timed target probe")
        print(re.sub(r"^SURF_(?:TARGET|CONE) .*\n", "", output, flags=re.MULTILINE), end="")
    else:
        print(output, end="")
    marker = rf"^PASS {top}\b"
    if top in ("ws4_tb", "ws4_m2_fast_tb"):
        marker += r" cycles=[1-9]\d* outputs=4004$"
    elif top == "int8_fast_tb":
        marker += r" cycles=12619 matrices=1190$"
    elif args.project in ("wave-int8-sliced", "wave-int8-sliced-mapped"):
        marker += r" cycles=272180 matrices=1186$"
    elif top == "int8_tb":
        marker += r" cycles=[1-9]\d* matrices=[1-9]\d*$"
    if top == "fec_tb":
        marker += r" cycles=[1-9]\d* frames=[1-9]\d*$"
    elif top in ("fec_pulses_tb", "fec_products_tb", "fec_products_rx_tb", "fec_pair_tb"):
        marker += r" cycles=[1-9]\d*$"
    elif args.project == "wave-fec-shift":
        marker += r" words=256$"
    elif args.project == "wave-fec-trained":
        marker += rf" top={args.trial} words=8$"
    elif args.project in FEC:
        marker += r" frames=[1-9]\d*$"
    if top == "defer_tb":
        marker += r" words=1024$"
    if top == "surfing_tb":
        marker += r" \(10000 launches\)$"
    if top == "single_rail_tile_tb":
        marker += r" \(10160 launches\)$"
    if top == "single_rail_dot_tb":
        marker += r" \(10108 launches\)$"
    if top in ("rv32_surf_tb", "rv32_surf_control_tb", "rv32_surf_state_tb",
               "rv32_pc_only_tb", "rv32_pc_board_tb"):
        marker += r" traces complete$"
    if timed_rv32 and not re.search(
            r"^SURF_OVERLAP time_ps=\d+ words=3 phase_ps=\d+ levels=0,\d+,\d+ "
            r"tx=(?!0+$)[01][0-9a-fA-F]{16}$", output, re.MULTILINE):
        raise SystemExit("Missing three-word overlap in simulation.log")
    if timed_rv32 and ("SURF_SUPPRESS_IDLE" in output.splitlines()) != (args.trial == "idle"):
        raise SystemExit("Wrong idle suppression mode in simulation.log")
    if args.project == "wave-rv32-burst-pulses" and not re.search(
            r"^SURF_PAIRS bursts=([1-9][0-9]*) overlap=\1$", output, re.MULTILINE):
        raise SystemExit("Missing paired burst overlap")
    if args.project == "wave-rv32-dot-pulses" and not re.search(
            r"^SURF_DOT_OVERLAP words=2\b", output, re.MULTILINE):
        raise SystemExit("Missing DOT8 overlap in simulation.log")
    if args.project == "wave-rv32-slow" and not re.search(
            r"^SURF_SINGLE time_ps=\d+ words=1 phase_ps=\d+ levels=0 "
            r"tx=(?!0+$)[01][0-9a-fA-F]{16}$", output, re.MULTILINE):
        raise SystemExit("Missing single-wave witness in simulation.log")
    if not re.search(marker, output, re.MULTILINE):
        raise SystemExit(f"Missing PASS {top} in simulation.log")


if __name__ == "__main__":
    main()
