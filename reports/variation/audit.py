"""Check matching tile inputs and compare clock options under bounded delay changes."""

from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
EDA = HERE.parents[2] / "wave-eda"
BOUNDS = EDA / "variation/results"
CAL = HERE.parent / "calibration"
CORNERS = ("tt", "ff", "ss")
STEP = 100
LIMIT = 25600


def read(path):
    return json.loads(path.read_bytes())


def require(condition, what):
    if not condition:
        raise ValueError(what)


def requirements(rows, percent=5):
    """Lower bounds in ps. The hold bound applies to −(k−1)T−phase."""
    limits = {}
    for kind, constraints in rows.items():
        skew = 0 if kind == "pulse" else 20
        # Work in hundredths of a femtosecond. A pulse that ends exactly
        # at a pending event can cancel it in the directional screen.
        deficit = max(percent * (row["early_fs"] + row["late_fs"]) - 100 * row["offset_fs"]
                      for row in constraints)
        limits[kind] = skew + (deficit + 99999 + (kind == "directional")) // 100000
    return limits


def error(duration):
    return 5 + (duration + 999) // 1000


def fastest(limits, cycles, *, phase=False, ceiling=LIMIT):
    """Return the first feasible period and the full span of usable phase codes."""
    for t in range(STEP, ceiling + 1, STEP):
        short, long = t - error(t), t + error(t)
        if (t - 2 * error(t // 2) < limits["pulse"] or
                short < max(limits.get("internal", 0), limits.get("directional", 0))):
            continue
        # Keep phase strictly within half a cycle so edge numbering is unambiguous.
        radius = t // 2 - 1 if phase else 0
        low = max(-radius, limits["setup"] - cycles * short)
        high = min(radius, -limits["hold"] - (cycles - 1) * long)
        first, last = -(-low // STEP) * STEP, high // STEP * STEP
        if first <= last:
            return t, first, last
    return None


def probe(sensor, tag, early_pct, late_pct):
    """Return each tap's capture edge when both polarities settle on that edge."""
    reference, u = sensor["reference_ps"], sensor["uncertainty_ps"]
    short, long = reference - error(reference), reference + error(reference)
    edges = {}
    for pin in sensor["corners"][tag]["endpoints"]:
        tap = pin["name"].split("/")[0]
        setup = pin["late_ps"] * late_pct + 100 * (pin["setup_ps"] + u)
        hold = pin["early_ps"] * early_pct - 100 * (pin["hold_ps"] + u)
        k = -(-setup // (100 * short))
        require(1 <= k <= sensor["hold_cycles"] - 3 and 100 * (k - 1) * long <= hold,
                f"{tag} {pin['name']}: ambiguous sensor capture")
        require(edges.setdefault(tap, k) == k, f"{tag} {tap}: sensor polarities disagree")
    return [edges["sample0"], edges["sample1"]]


def sensor_check(table):
    path = EDA.parent / "wave-physical/sensor/results.json"
    require(sha256(path.read_bytes()).hexdigest() == table["sha256"]["sensor.json"],
            "calibration uses a different monitor")
    sensor = read(path)
    for tag in CORNERS:
        require(probe(sensor, tag, 95, 105) == sensor["corners"][tag]["capture_cycles"],
                f"{tag}: monitor changes within ±5%")
    require(probe(sensor, "tt", 83, 83) == sensor["corners"]["ff"]["capture_cycles"],
            "TT monitor alias changed")
    scenarios = table["scenarios"]
    require(scenarios["ff"]["point"]["period_ps"] < scenarios["tt"]["min_period_ps"],
            "FF preset no longer misses TT setup")


def check_bounds(name, table=None):
    bounds = read(BOUNDS / f"{name}_bounds.json")
    wave = table is not None
    labels = {"setup", "hold", "pulse"}
    if wave:
        labels.update(("internal", "directional"))
        for key in ("tt.sdf", "ff.sdf", "ss.sdf", "routed.v", "timing.json"):
            require(bounds["sha256"][key] == table["sha256"][key], f"{name}: stale {key}")
    timing = (HERE.parent / "arithmetic/tiled_pipe.json" if name == "tiled_pipe"
              else CAL / name / "timing.json")
    require(sha256(timing.read_bytes()).hexdigest() == bounds["sha256"]["timing.json"],
            f"{name}: stale timing")
    cycles = 2 if wave else 1
    require(bounds["cycles"] == cycles and bounds["uncertainty_ps"] == 20 and
            bounds["clock"] == dict(jitter_ps=5, drift_ppm=1000, skew_ps=20),
            f"{name}: clock assumptions changed")
    for tag in CORNERS:
        data = bounds["corners"][tag]
        require(data["rows"].keys() == labels, f"{name} {tag}: wrong check set")
        if wave:
            require(data["calibrated"]["period_ps"] == table["scenarios"][tag]["point"]["period_ps"],
                    f"{name} {tag}: different preset")
        require(set(data["fastest_ps_by_ppm"]) == {"0", "10000", "20000", "30000", "50000"},
                f"{name} {tag}: incomplete stress sweep")
        for ppm, expected in data["fastest_ps_by_ppm"].items():
            percent, remainder = divmod(int(ppm), 10000)
            require(not remainder, f"{name} {tag}: expected integer stress percentage")
            point = fastest(requirements(data["rows"], percent), cycles)
            require((point and point[0]) == expected, f"{name} {tag}: changed {percent}% bound")
    return bounds["corners"]


def audit_layout(name, layout, pipe):
    path = CAL / name / "table.json"
    require(sha256(path.read_bytes()).hexdigest() == layout["table"], f"{name}: stale table")
    table = read(path)
    require(table["feasible"] and (table["step_ps"], table["jitter_ps"], table["drift_ppm"])
            == (STEP, 5, 1000), "clock table changed")
    sensor_check(table)
    wave = check_bounds(name, table)
    for tag in CORNERS:
        for percent in ((2, 5) if tag == "ss" else (5,)):
            limits = requirements(wave[tag]["rows"], percent)
            reference = requirements(pipe[tag]["rows"], percent)
            print(f"{name} {tag} ±{percent}%: zero={fastest(limits, 2)} "
                  f"shifted={fastest(limits, 2, phase=True)} "
                  f"one_cycle={fastest(limits, 1, ceiling=2 * LIMIT)} "
                  f"registered={fastest(reference, 1)}")
    return wave


def check_profiles(wave):
    """Cross-check the guarded two-cycle and common one-cycle settings."""
    folder = CAL / "tile_cm3100"
    profiles = folder / "ocv/table.json"
    table = read(profiles)
    measured = read(folder / "ocv/measured.json")["cases"]
    fallback = read(folder / "fallback.json")["cases"]
    envelope = BOUNDS / "tile_cm3100_bounds.json"
    require(table["feasible"] and table["ocv_ppm"] == 50000 and table["skew_ps"] == 20 and
            table["sha256"]["bounds.json"] == sha256(envelope.read_bytes()).hexdigest(),
            "changed variation profile")
    limits = {tag: requirements(wave[tag]["rows"]) for tag in CORNERS}
    common = {kind: max(c[kind] for c in limits.values()) for kind in limits["tt"]}
    period, _, _ = fastest(common, 1)
    table_hash = sha256(profiles.read_bytes()).hexdigest()
    for tag in CORNERS:
        t, _, _ = fastest(limits[tag], 2)
        run = measured[tag]
        require(run["sha256"]["table.json"] == table_hash and
                run["expected_latency"] == 2 and run["passed"] and
                run["calibration"]["period_ps"] == table["scenarios"][tag]["point"]["period_ps"] == t,
                f"{tag}: measured period differs from fastest guarded period")
        single = fallback[f"{tag}_{period}"]
        require(single["passed"] and single["expected_latency"] == 1 and
                single["launch"]["checked"] == 10000 and single["launch"]["other_epoch_mismatches"] > 0,
                f"{tag}: missing one-cycle evidence")
    print(f"tile_cm3100: VCS used the guarded presets and the common one-cycle period {period} ps")


def check_replay_cases(name, cases):
    """Match each changed SDF in the CAE run to its replay and placement."""
    results = EDA / "replay/results"
    replay = read(results / f"variation_{name}.json")
    table = read(CAL / name / "table.json")["sha256"]
    placement = read(BOUNDS / f"spatial_{name}.json")["sha256"]["routed.def"]
    for mode, prefix, period, failure in cases:
        field = replay["fields"][f"ss_{mode}_-5"]
        run = read(results / f"{prefix}_ss{period}.json")["cases"][f"ss_{period}"]
        require(field["routed_def_sha256"] == placement and
                field["source_sdf_sha256"] == table["ss.sdf"] and
                field["sdf_sha256"] == run["sdf_sha256"] and
                field["timing_sha256"] == run["timing_sha256"] == table["timing.json"],
                f"{mode} {period}: mismatched simulation inputs")
        bad = run.get("vcs_failure")
        require(run["seed"] == replay["seed"] == "0xd1b54a32d192ed03" and
                run["checked_vcs"] and not run["trace_errors"] and
                run["passed"] == (failure is None) and
                (bad and (bad["launch_id"], bad["pin"])) == failure and
                (run.get("reproduced_failure") if bad else run["captures"] == 400000),
                f"{mode} {period}: changed VCS result")


def check_replay():
    training = read(EDA / "replay/results/training_tile_joint2.json")
    fields = read(EDA / "replay/results/variation_tile_joint2.json")["fields"]
    for scenario in training["scenarios"]:
        if scenario["percent"] == -5:
            require(scenario["sdf_sha256"] == fields[f"ss_{scenario['mode']}_-5"]["sdf_sha256"],
                    "training used a different stress field")
    check_replay_cases("tile_joint2", [
        ("upper", "synthetic", 18200, (142, "_2096_/D")),
        ("upper", "synthetic", 17650, None),
        ("split", "split", 18200, (142, "_2096_/D")),
        ("split", "split", 18000, (1264, "_2134_/D")),
    ])
    check_replay_cases("tile_clone_robust", [("split", "split_clone", 17300, None)])
    check_replay_cases("tile_cm2700", [("split", "split_cm2700", 10700, None)])
    check_replay_cases("tile_cm3100", [("split", "split_cm3100", p, None) for p in (12400, 12500)])


def audit():
    check_replay()
    pipe = check_bounds("tiled_pipe")
    print("Time in ps. Each tuple gives period, minimum phase and maximum phase.")
    layouts = read(CAL / "results.json")["layouts"]
    for name in ("tile_joint2", "tile_clone1", "tile_clone_robust"):
        audit_layout(name, layouts[name], pipe)
    compact = check_bounds("compact_cut15")
    audit_layout("tile_cm2700", layouts["tile_cm2700"], compact)
    check_profiles(audit_layout("tile_cm3100", layouts["tile_cm3100"], compact))
    print("Monitor ±5% preserves all edges. At 83% TT delay both taps match FF.")


if __name__ == "__main__":
    try:
        audit()
    except (OSError, KeyError, TypeError, ValueError) as exc:
        sys.exit(str(exc))
