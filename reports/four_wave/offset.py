"""Sweep the midpoint time at fixed throughput before and after branch balancing."""
from dataclasses import replace

from hybrid import LAB, TRIALS, TOP, TT, graph, local, optimize, screen, trial

ROOT = LAB / "build/four_wave"
T = 1500


def sections(rows):
    def bounds(mid):
        group = [r for r in rows if r["name"].startswith("m") == mid]
        setup = max(r["late_ps"] + max(0, r["setup_ps"]) + 20 for r in group)
        hold = min(r["early_ps"] - max(0, r["hold_ps"]) - 20 for r in group)
        return setup, hold

    return bounds(True), bounds(False)


def scan(name):
    g = graph(name, ROOT / "offset" / name)
    base = sections(g.estimate([])["endpoints"])
    result = dict(unpadded_limits_ps=base, continuous_reserve_ps={})
    for delta in (-T, -400, -200, -100, 0, 100, 200, 400, T):
        # Moving the bank later gives the first section more time and the second less.
        # With only nonnegative padding, a setup miss here cannot be recovered.
        cap = min(2*T + delta - base[0][0], 2*T - delta - base[1][0])
        if cap < 0:
            result["continuous_reserve_ps"][delta] = dict(setup_upper_bound_ps=cap)
            continue
        endpoints = {v: (lat + (delta if v[0].startswith("m") else -delta), max(s, 0), max(h, 0))
                     for v, (lat, s, h) in g.endpoints.items()}
        shifted = replace(g, endpoints=endpoints)
        reserve, _ = optimize.continuous(shifted, 2, T, stage=200, maximize_margin=True)
        result["continuous_reserve_ps"][delta] = round(float(reserve), 2)
        if name == "compact_cut15" and delta in (200, 400):
            _, delays = optimize.continuous(shifted, 2, T, margin=220, pulse_margin=220, stage=200)
            changes = optimize.quantize(shifted, delays, T, 220, calibrated=True)
            plan = dict(top=TOP, edits=changes, mapped_sha256=screen.digest(TRIALS / name / TOP / "mapped.v"))
            checks = local.recheck(shifted, plan, 2)
            checks["cells"] = sum(e["count"] for e in changes)
            result.setdefault("quantized", {})[delta] = checks
            screen.dump(ROOT / "offset" / f"mid15_plus{delta}.json", plan)
    print(name, result, flush=True)
    return result


def routed(name):
    data = trial.read(TRIALS / name / "route" / TOP / "timing.json")
    rows = next(c["endpoints"] for c in data["corners"] if c["name"] == TT)
    (s1, h1), (s2, h2) = sections(rows)
    bounds = trial.read(ROOT / name / "bounds.json")[TT]
    floor = max(bounds["clock"], bounds["pulse"]["min_period_ps"],
                bounds["window"]["min_period_ps"] - bounds["window"]["checks"]["internal"]["slack_ps"])
    sweep = {}
    for d in range(-T, T + 1):
        lo = max((s1 - d + 1)//2, (s2 + d + 1)//2, floor)
        hi = min(h1 - d, h2 + d)
        sweep[d] = (lo, hi, min(2*T+d-s1, h1-T-d, 2*T-d-s2, h2-T+d))
    assert sweep[0][:2] == (bounds["lo"], bounds["hi"])
    ok = [d for d, (lo, hi, _) in sweep.items() if lo <= T <= hi]
    best = max(sweep, key=lambda d: sweep[d][2])
    fast = min((lo, d) for d, (lo, hi, _) in sweep.items() if lo <= hi)
    result = dict(limits_ps=[[s1, h1], [s2, h2]], period_floor_ps=floor,
                  allowed_offset_ps=[min(ok), max(ok)], best_offset_ps=best,
                  fastest_period_and_offset_ps=fast,
                  windows_and_slack_ps={d: sweep[d] for d in (-T, -50, fast[1], 0, best, 85, T)})
    print(name, result)
    return result


if __name__ == "__main__":
    results = {name: scan(name) for name in ("pipe2d", "compact_cut15")}
    results["fw4_mid21"] = routed("fw4_mid21")
    screen.dump(ROOT / "offset.json", results)
