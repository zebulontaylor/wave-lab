"""Recreate the comparison from sibling evidence, without opening a build directory."""

import argparse
from fractions import Fraction
import json
import sys

from rows import HERE, digest

LAB = HERE.parents[1]
CAL = HERE.parent / "calibration"
VALID = CAL / "robust/validation"
PHYS = LAB.parent / "wave-physical"
EDA = LAB.parent / "wave-eda"
sys.path.insert(0, str(EDA))
from variation import bounds

PIPE, WAVE, REJECT = "compact_cut15", "tile_r3", "tile_r3c"
CORNERS = {"tt": "tt_025C_1v80", "ff": "ff_n40C_1v95", "ss": "ss_n40C_1v40"}
CLOCK = dict(jitter_ps=5, drift_ppm=1000, skew_ps=20)
PPM = 50_000


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def core(row, block):
    for name in ("routed.v", "routed.spef"):
        require(row["sha256"][name] == block["sha256"][name], f"row data from another route: {name}")
    require(row["units"] == 1000 and row["site"] == [460, 2720], "unexpected SKY130 site")
    return round(row["rows"] * row["columns"] * 460 * 2720 / 1_000_000, 6)


def guarded_grid(report, layout, cycles):
    """Re-evaluate every guarded period from early/late coefficients in femtoseconds."""
    require(report["clock"] == CLOCK and report["cycles"] == cycles and report["uncertainty_ps"] == 20,
            "mismatched variation policy")
    for name, value in report["sha256"].items():
        if not name.endswith(".sdf"):
            require(layout["sha256"][name] == value, f"stale timing: {name}")
    out = {}
    for tag, row in report["corners"].items():
        result = []
        for t in bounds.GRID:
            slacks = bounds.margins(row["rows"], bounds.available(t, cycles, **CLOCK), PPM, PPM)
            if all(x["passed"] for x in slacks.values()):
                result.append(t)
        require(row["fastest_ps_by_ppm"][str(PPM)] == next(iter(result), None), "changed guard limit")
        out[tag] = result
    return out


def compare(pipe, wave, pipe_ps, wave_ps):
    """One complete 40-bit result per clock, measured in million tiles per second."""
    return dict(pipe_ps=pipe_ps, wave_ps=wave_ps,
                pipe_mtiles_s=round(1e6 / pipe_ps, 3), wave_mtiles_s=round(1e6 / wave_ps, 3),
                rate_gain_pct=round(100 * (pipe_ps / wave_ps - 1), 3),
                density_gain_pct=round(100 * (pipe * pipe_ps / (wave * wave_ps) - 1), 3),
                spare_um2=round(pipe * pipe_ps / wave_ps - wave, 3))


def sharing(pipe, wave, pipe_ps, wave_ps, common, shared, bridge):
    """The wave wins on rate per area iff the shared cost is strictly below N times room."""
    room = Fraction((pipe + common) * pipe_ps, wave_ps) - (wave + common + bridge)
    return dict(break_even_n=int(shared // room) + 1 if room > 0 else None,
                density_gain_pct={str(n): compare(pipe + common, wave + common + bridge + shared / n,
                                                 pipe_ps, wave_ps)["density_gain_pct"] for n in (1, 4, 16)})


def support(sensor, components, pvt):
    control = PHYS / "pvt/control"
    mixed = sensor == "mixed4r"
    pair = read(control / ("mixed4r_results.json" if mixed else "results.json"))
    monitor = PHYS / "pvt/monitor" / ("mixed4r.json" if mixed else "bounds.json")
    components[sensor], components[sensor + "_control"] = pair["sensor"], pair["controller"]
    table = read(EDA / "calibration/pvt" / ("mixed4r" if mixed else "") / "tile_r3.json")
    require(table["sha256"]["taps"] == digest(monitor) and
            read(monitor)["sha256"]["routed.v"] == pair["sensor"]["sha256"]["routed.v"],
            f"{sensor} sensor mismatch")
    settings = {k: e["period_ps"] for e in table["entries"] for k in e["corners"]}
    active = {k for k, v in pvt.items() if v["in_range"]}
    require(len(active) == 14 and active == set(settings), "incomplete PVT table")
    qualified = sum(t in pvt[k]["grid_ps"] for k, t in settings.items())
    if mixed:
        require(all(t in pvt[k]["shifted_grid_ps"] for k, t in settings.items()), "mixed code failed")
    else:
        cases = read(PHYS / "pvt/closedloop/routed_tile_r3.json")["corners"]
        require(all(cases[k]["period_ps"] == t and cases[k]["checked"] == 10000
                    and cases[k]["outcome"] == "pass" for k, t in settings.items()), "stale PVT run")
    misses = sum(not pair["corners"][k]["5"]["capture"]["resolved"] for k in active)
    return dict(period_ps={t: settings[c] for t, c in CORNERS.items()}, codes=len(table["entries"]),
                data_passes=qualified, sensor_limit_ppm=table["mismatch_limit_ppm"],
                sensor_aperture_misses_at_5pct=misses,
                shared_um2=int(pair["sensor"]["area_um2"] + pair["controller"]["area_um2"]))


def surfing():
    data = read(HERE.parent / "surfing/comparison.json")
    trace, = [t for t in data["pulse_traces"] if t["trace_path"].endswith("/eight_tt.json")]
    require(trace["peak_inflight"] == 2 and trace["min_lead_ps"] > 0, "missing wave overlap")
    tile = data["connected_tile"]
    require(tile["lead_ps"][0] > 0 and tile["stored_bits"] == 6 * 40, "changed schematic test")
    return dict(adder_ps=trace["period_ps"], adder_launches=trace["launches"],
                schematic_ps=tile["period_ps"], schematic_um2=data["area"]["prefill_um2"],
                routed_rc=tile["fixed_spine_rc"])


def grouped(area, pvt, shared):
    """Compare both designs within each indistinguishable set of sensor readings."""
    from variation.pvt import registered

    data = read(EDA / "variation/pvt/registered.json")
    keys = ("bank_offset_fs", "clock_floor_ps", "raw_sdf_sha256", "rows")
    raw = {n: {k: d[k] for k in keys} for n, d in data["corners"].items()}
    require(registered.compare(raw) == data, "registered PVT limits or mixed4r groups changed")
    fast = read(EDA / "calibration/pvt/mixed4r/tile_r3_fastest.json")
    require(fast["data_ocv_ppm"] == fast["launch_bank_ppm"] == PPM and
            all(fast[k] == v for k, v in CLOCK.items()), "wrong fast profile")
    grids = [set(pvt[k]["shifted_grid_ps"]) for k in raw]
    require(not set.intersection(*grids), "wave now has a common two-cycle code")
    groups = data["groups"]
    for g, entry in zip(groups, fast["entries"], strict=True):
        require(entry["counts"] == g["counts"] and entry["corners"] == g["corners"]
                and entry["period_ps"] == g["r3_shifted_ps"], "different fastest mixed4r table")
    p, w = area[PIPE], area[WAVE]

    def tally(test):
        diff = [test(g) for g in groups]
        return dict(wins=sum(x > 0 for x in diff), ties=diff.count(0), losses=sum(x < 0 for x in diff))

    out = dict(fixed_cut_ps=data["fixed_ps"], fixed_wave_ps=None, groups=len(groups))
    for profile, key in (("fast", "r3_shifted_ps"), ("margin", "programmed_ps")):
        def density(common):
            return tally(lambda g: (p + common) * g["pipe_shifted_ps"] - (w + common) * g[key])

        out[profile] = dict(rate=tally(lambda g: g["pipe_shifted_ps"] - g[key]),
                            bare_density=density(0), equal_control_density=density(shared + area["bridge"]),
                            equal_fifo_control_density=density(shared + area["bridge"] + area["fifo"]))
    out["anchors"] = {}
    for tag, name in CORNERS.items():
        g, = [g for g in groups if name in g["corners"]]
        a, b = g["pipe_shifted_ps"], g["programmed_ps"]
        out["anchors"][tag] = dict(fast=compare(p, w, a, g["r3_shifted_ps"]),
                                    margin=compare(p, w, a, b),
                                    extra_control=sharing(p, w, a, b, 0, shared, area["bridge"]),
                                    extra_control_with_fifo=sharing(p, w, a, b, area["fifo"], shared, area["bridge"]))
    return out


def stream(cells, points):
    """Count only successful, tagged transfers on the same offer and stall schedule."""
    boundary = PHYS / "boundary"
    sources = read(boundary / "interface_sources.json")
    out = {}
    workloads = set()
    for key, design, folder in (("pipe_ps", PIPE, "elastic_cut"), ("wave_ps", WAVE, "elastic_r3")):
        root = PHYS / "gate/elastic/results" / folder
        data, margins = read(root / "transactions.json"), read(root / "interface_margins.json")
        require(data["layout"] == design, "wrong stream layout")
        for f in ("routed.v", "routed.spef"):
            require(sources[design][f] == cells[design]["sha256"][f], "different FIFO driver")
        for f in ("results.json", "interface.json"):
            require(margins["sha256"][f] == digest(boundary / f) == sources["boundary"][f],
                    "different FIFO timing")
        out[design] = {}
        for tag, point in points.items():
            clock = point[key]
            budget = margins["corners"][tag]
            fifo = budget["loaded_fifo"]
            require(min(fifo["setup"]["setup_fs"], fifo["hold"]["hold_fs"], fifo["period_slack_fs"],
                        *budget["bridge"].values(), *budget["matched_protocol"].values()) > 0,
                    "insufficient FIFO or source budget")
            rows = data["corners"][tag]
            require([r["mode"] for r in rows] == ["root", "matched", "falling"], "source control missing")
            for row in rows:
                workloads.add(row["workload_sha256"])
                mode = row["mode"]
                expected = mode == "falling" or (design == PIPE and mode == "matched")
                hold = budget["source"][mode]["hold_fs"]["hold_fs"]
                require(row["correct"] == expected == (hold > 0), "source hold or transfer disagrees")
                require(row["mismatches"]["transfer"] == (0 if expected else row["delivered"]),
                        "invalid handshake results")
                require((row["cycles"], row["delivered"], row["accepted"] - row["discarded"]) ==
                        (26441, 20591, 20591), "different traffic")
                rate = row["delivered"] * 1e12 / (clock * row["cycles"])
                if expected:
                    require(abs(row["transfers_per_second"] - rate) < 1e-5, "incorrect delivered rate")
                else:
                    require(row["transfers_per_second"] is None, "counted a failed stream")
            out[design][tag] = dict(falling_mtiles_s=round(rate / 1e6, 3),
                                    matched_hold_fs=budget["source"]["matched"]["hold_fs"]["hold_fs"],
                                    fifo_hold_fs=fifo["hold"]["hold_fs"])
    require(len(workloads) == 1, "different stream inputs")
    return out


def energy(cells, tag, pipe_ps, wave_ps):
    measured = {}
    path = PHYS / "power/results/tile"
    for variant, design in (("pipe", PIPE), ("wave", WAVE)):
        period = pipe_ps if design == PIPE else wave_ps
        point = read(path / f"{variant}_{tag}_{period}/point.json")
        traffic = point["traffic"]
        require(traffic["corner"] == CORNERS[tag] and traffic["period_ps"] == period and
                traffic["checked"] == 10000 and traffic["results"] == 9996 and traffic["latency"] == 2,
                "changed energy trial")
        for name in ("routed.v", "routed.spef"):
            require(point["sha256"][name] == cells[design]["sha256"][name], "different power layout")
        require(abs(point["total_w"] * period - point["pj_per_result"]) < 1e-6, "energy units")
        if measured:
            require(words == traffic["words_sha256"], "different power inputs")
        words = traffic["words_sha256"]
        measured[design] = dict(pj=round(point["pj_per_result"], 6), clock_pj=round(point["clock_w"] * period, 6))
    return dict(pipe_ps=pipe_ps, wave_ps=wave_ps, **measured)


def report():
    cut = read(CAL / "results.json")[PIPE]
    wave = read(VALID / WAVE / "layout.json")
    rejected = VALID / "rejected" / REJECT
    bad = read(rejected / "trial.json")
    require(cut["tile_map"]["kernel_sha256"] == wave["tile_map"]["kernel_sha256"],
            "arithmetic kernels differ")
    p = guarded_grid(read(EDA / "variation/results/compact_cut15_bounds.json"), cut, 1)
    w = guarded_grid(read(VALID / WAVE / "bounds.json"), wave, 2)
    require(not guarded_grid(read(rejected / "bounds.json"), bad, 2)["ss"], "r3c rejection changed")
    require(digest(VALID / WAVE / "ocv/measured.json") == wave["ocv"]["measured"], "changed VCS evidence")
    cases = read(VALID / WAVE / "ocv/measured.json")["cases"]
    pvt = read(EDA / "variation/pvt/results.json")[WAVE]["corners"]
    cells = {PIPE: cut, WAVE: wave, REJECT: bad, "bridge": read(PHYS / "pvt/control/bridge.json")}
    controls = {key: support(key, cells, pvt) for key in ("tap4b", "mixed4r")}
    cells["fifo"] = read(PHYS / "boundary/results.json")
    area = {k: int(v["area_um2"]) for k, v in cells.items()}
    rows = read(HERE / "rows.json")
    footprint = {k: core(rows[k], v) for k, v in cells.items()}
    base, candidate = area[PIPE], area[WAVE]
    references = read(HERE.parent / "surfing/comparison.json")["route_areas"]["references"]
    for key in (PIPE, WAVE):
        require(references[key]["rows_um2"] == footprint[key] and
                round(references[key]["prefill_um2"]) == area[key], "different surfing control")
    points = {}
    for tag, name in CORNERS.items():
        a, b = p[tag][0], w[tag][0]
        sample = cases[tag]
        require(b == pvt[name]["grid_ps"][0] == sample["calibration"]["period_ps"] and sample["passed"]
                and sample["words"] == 10000 and sample["expected_latency"] == 2, "invalid wave setting")
        points[tag] = compare(base, candidate, a, b)
    return dict(cell_um2=area, core_um2=footprint, fastest=points, calibration=controls,
                grouped=grouped(area, pvt, controls["mixed4r"]["shared_um2"]),
                stream=stream(cells, points),
                fastest_energy={k: energy(cells, k, v["pipe_ps"], v["wave_ps"]) for k, v in points.items()},
                matched_energy={k: energy(cells, k, points[k]["pipe_ps"], points[k]["pipe_ps"])
                                for k in ("tt", "ff")}, surfing=surfing())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print a fresh machine-readable comparison")
    args = parser.parse_args()
    data = report()
    if args.json:
        print(json.dumps(data, indent=2))
        return
    require(data == read(HERE / "comparison.json"), "decision inputs differ from the published comparison")
    for tag, p in data["fastest"].items():
        print(f"{tag.upper()}  cut {p['pipe_ps']} ps  wave {p['wave_ps']} ps  "
              f"rate {p['rate_gain_pct']:+.2f}%  rate per cell area {p['density_gain_pct']:+.3f}%")


if __name__ == "__main__":
    main()
