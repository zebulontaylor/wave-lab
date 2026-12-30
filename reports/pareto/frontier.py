"""Choose comparable schedules before testing Pareto dominance."""

from collections import defaultdict

CORNERS = ("tt", "ff", "ss")
MODES = ("fixed", "sdf", "free")
GRIDS = (100, 1)
GUARDS = (0, 50000)


def require(test, reason):
    if not test:
        raise ValueError(reason)


def frontier(points, *metrics):
    """An equal point ties. Dominance requires one strictly better coordinate."""
    def costs(p):
        # One tile per period, so minimizing period maximizes throughput exactly.
        return tuple(p[m] for m in ("period", *metrics))

    def beats(a, b):
        return a != b and all(x <= y for x, y in zip(a, b))

    feasible = {p["id"]: costs(p) for p in points if p["period"] is not None}
    return sorted(k for k, c in feasible.items() if not any(beats(v, c) for v in feasible.values()))


def point(row, layout, gate, mode):
    """Join simulation only to an identical netlist, capture index, phase and period."""
    name = row["design"]
    k = row["k"]
    depth = row["register_depth"]
    reg = row["family"] == "registered"
    require((reg and depth == k) or (not reg and depth == 1), f"{name}: inconsistent depth")
    t, phi = row["period_ps"], row["capture_phase_ps"]
    upper = row["max_period_ps"]
    if t is not None:
        require(t > 0 and t % row["grid_ps"] == 0 and (upper is None or t <= upper),
                f"{name}: period outside selected grid")
        require(round(row["latency_ps"]*1000) == k*t*1000 + round(phi*1000) and -t <= 2*phi < t,
                f"{name}: wrong capture time")
        require(row["phase_mode"] == "free" or phi == 0, f"{name}: unexpected capture phase")
    reason = row["reason"]
    intervals = row.get("intervals_ps", [[t, upper]] if t else [])
    if mode == "sdf" and t:
        allowed = [p for p in gate if p % row["grid_ps"] == 0 and gate[p]["passed"]
                   and any(a <= p and (b is None or p <= b) for a, b in intervals)]
        t = min(allowed, default=None)
        if t is None:
            reason = "no passing SDF run in the timing window"
    probe = gate.get(t) if phi == 0 else None
    if probe and not probe["passed"]:
        reason = f"SDF rejected {t} ps"
        t = None
    latency = round(k*t+phi, 3) if t else None
    occupancy = -(-round(latency*1000)//(1000*t)) if t else None
    kind = "pipeline" if reg and depth > 1 else "single" if occupancy == 1 or (not t and k == 1) else "wave"
    identity = f"{name}/{k}" + ("f" if row["phase_mode"] == "free" else "")
    return dict(id=identity, design=name, depth=depth, k=k, waves=None if reg else occupancy,
                kind=kind, area=layout["area_um2"], period=t, phase=phi if t else None,
                latency=latency, windows=intervals, reason=reason,
                words=probe["words"] if probe and probe["passed"] else 0)


def scenarios(rows, layouts, probes):
    """Keep one launch interval per layout and capture index, never a cross-corner mix."""
    grouped = defaultdict(list)
    for r in rows:
        key = r["corner"], r["guard_ppm"], r["grid_ps"]
        grouped[key].append(r)
    result = {}
    for (corner, guard, grid), batch in sorted(grouped.items()):
        for mode in MODES:
            points = []
            for r in batch:
                # Keep the unmodified single-cycle control in the optimistic phase view.
                fixed = mode != "free" or r["family"] == "registered"
                if fixed and r["phase_mode"] != "fixed":
                    continue
                if not fixed and r["phase_mode"] == "fixed" and r["k"] != 1:
                    continue
                name = r["design"]
                gate = probes.get((name, corner, r["k"]), {})
                points.append(point(r, layouts[name], gate, mode))
            require(len({p["id"] for p in points}) == len(points), "duplicate design and edge")
            points.sort(key=lambda p: (p["period"] or float("inf"), p["area"], p["id"]))
            fronts = dict(area=frontier(points, "area"), latency=frontier(points, "latency"),
                          joint=frontier(points, "area", "latency"))
            result[f"{corner}/{guard}/{grid}/{mode}"] = dict(fronts=fronts, points=points)
    return result
