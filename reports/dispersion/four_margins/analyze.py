"""Check TT four-wave period, shift and symmetric data variation on saved paths."""

import argparse
import csv
import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / "four_wave/data"
sys.path.insert(0, str(HERE.parents[3] / "wave-eda"))
from variation.bounds import available

PPM = 1_000_000
TT = "tt_025C_1v80"
KINDS = ("setup1", "hold1", "setup2", "hold2", "branch", "internal", "clock")
PERIODS = range(1440, 1561)


def read(file):
    return json.loads((DATA / file).read_text())


GUARD = read("guard.json")
NOMINAL = dict.fromkeys(GUARD["clock"], 0)
CLOCK = read("bounds.json")[TT]["clock"]


def cost(row, kind, ppm):
    """Return required time in ps. A negative cost credits early arrival."""
    _, value, slope, *parts = row
    v = value * PPM + slope * ppm
    unit = 1000 * PPM
    if kind == "branch":
        return v // unit + 1
    if kind == "internal":
        early = parts[0] * PPM + parts[1] * ppm
        return -((-early) // unit) - ((early - v) // unit)
    return -((-v) // unit)


def margins(rows, t, ppm, clock=GUARD["clock"], floor=CLOCK):
    budget = {k: v // 1000 for k, v in available(t, 2, **clock).items()}
    out = {}
    for k, group in rows.items():
        key = "directional" if k == "branch" else k.rstrip("12")
        out[k] = min((budget[key] - cost(r, k, ppm), r[0]) for r in group)
    out["clock"] = (budget["pulse"] - floor, "clock width")
    return out


def interval(m):
    """Return the inclusive endpoint shift interval before pulse and quiet checks."""
    return max(-m["setup1"][0], -m["hold2"][0]), min(m["setup2"][0], m["hold1"][0])


def failed(m, delta):
    bad = [k for k in ("branch", "internal", "clock") if m[k][0] < 0]
    if delta is None:
        lo, hi = interval(m)
        if lo > hi:
            bad += [
                min(keys, key=lambda k: m[k][0])
                for keys in (("setup1", "hold2"), ("hold1", "setup2"))
            ]
    else:
        bad += [k for k, sign in zip(KINDS[:4], (1, -1, -1, 1)) if m[k][0] + sign * delta < 0]
    return "+".join(bad)


def tolerance(rows, t, delta, floor=CLOCK):
    """Last passing whole ppm, with the first failing check just beyond it."""
    low, high = -1, 50000
    while high - low > 1:
        mid = (low + high) // 2
        if failed(margins(rows, t, mid, floor=floor), delta):
            high = mid
        else:
            low = mid
    limit = failed(margins(rows, t, high, floor=floor), delta)
    if not limit:
        raise ValueError("outside the reduced model's variation range")
    return (None if low < 0 else low), limit


def frontier(rows):
    for t in PERIODS:
        zero, zlim = tolerance(rows, t, 0)
        shifted, slim = tolerance(rows, t, None)
        lo, hi = (None, None) if shifted is None else interval(margins(rows, t, shifted))
        yield {
            "period_ps": t,
            "zero_ppm": zero,
            "shifted_ppm": shifted,
            "shift_min_ps": lo,
            "shift_max_ps": hi,
            "zero_limit": zlim,
            "shifted_limit": slim,
        }


def slices(rows):
    target, _ = tolerance(rows, 1500, 0)
    for ppm in (0, 5000, 10000, target, 12000, 15000, 20000):
        for t in PERIODS:
            m = margins(rows, t, ppm)
            lo, hi = interval(m)
            yield dict(
                ppm=ppm,
                period_ps=t,
                shift_min_ps=lo,
                shift_max_ps=hi,
                **{k + "_ps": m[k][0] for k in KINDS},
                zero_ok=int(not failed(m, 0)),
                shifted_ok=int(not failed(m, None)),
                branch_pin=m["branch"][1],
            )


def window(rows, delta, floor):
    m = margins(rows, 1500, 0, NOMINAL, floor)
    a, b, c, d, p, i, _ = [m[k][0] for k in KINDS]
    return {
        "setup_ps": 1500 - min(a + delta, c - delta) // 2,
        "hold_ps": 1500 + min(b - delta, d + delta),
        "directional_ps": 1500 - p,
        "internal_ps": 1500 - i,
    }


def mid15(models):
    floor = models["seed_clock_ps"]
    estimates = read("offset.json")["compact_cut15"]["quantized"]
    for delta in (0, 200, 400):
        rows = models[f"mid15_{delta}"]
        saved = estimates[str(delta)] if delta else read("mid15.json")["checks"]
        limits = window(rows, delta, floor)
        if any(saved[k] != v for k, v in limits.items()):
            raise ValueError(f"mid15 {delta} ps nominal recheck failed")
        ppm, limit = tolerance(rows, 1500, delta, floor)
        yield dict(shift_ps=delta, **limits, guarded_ppm=ppm, first_failure=limit)


def verify_direct(info):
    target = read("direct_route.json")["windows"][TT]
    pulse = read("direct_pulse.json")["tt"]
    setup, hold = info["setup"], info["hold"]
    minimum = (setup["late_ps"] + max(0, setup["setup_ps"]) + 20 + 3) // 4
    maximum = (hold["early_ps"] - max(0, hold["hold_ps"]) - 20) // 3
    if (
        minimum != target["min_period_ps"]
        or info["signed_hold_ps"] // 3 != target["max_period_ps"]
        or maximum != 1470
        or pulse["min_period_ps"] != 1621
    ):
        raise ValueError("direct TT period limits changed")


def verify(rows):
    for key, expected in GUARD.items():
        if key == "clock":
            continue
        m = margins(rows, 1500, 0, NOMINAL) if key == "nominal" else margins(rows, 1500, int(key))
        for k, pair in expected.items():
            result = min(m[k + "1"], m[k + "2"]) if k in ("setup", "hold") else m[k]
            if list(result) != pair:
                raise ValueError(f"guard mismatch at {key}, {k}")
    saved = read("offset.json")["fw4_mid21"]
    m = margins(rows, 1500, 0, NOMINAL)
    if list(interval(m)) != saved["allowed_offset_ps"]:
        raise ValueError("nominal shift interval changed")
    for d, triple in saved["windows_and_slack_ps"].items():
        delta = int(d)
        w = window(rows, delta, CLOCK)
        lo, hi = interval(m)
        if [
            max(CLOCK, w["setup_ps"], w["internal_ps"], w["directional_ps"]),
            w["hold_ps"],
            min(delta - lo, hi - delta),
        ] != triple:
            raise ValueError(f"nominal window changed for shift {delta}")


def table(rows):
    f = io.StringIO()
    writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return f.getvalue()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--extract", action="store_true", help="read the original build reports")
    cli.add_argument("--write", action="store_true", help="replace the saved tables")
    args = cli.parse_args()
    if args.extract:
        from extract import extract

        models = extract()
    else:
        models = json.loads((HERE / "constraints.json").read_text())
    rows = models["fw4_mid21"]
    verify(rows)
    verify_direct(models["direct"])
    files = {
        "constraints.json": json.dumps(models, indent=2) + "\n",
        "frontier.csv": table(list(frontier(rows))),
        "slices.csv": table(list(slices(rows))),
        "mid15.csv": table(list(mid15(models))),
    }
    for name, text in files.items():
        if args.write:
            (HERE / name).write_text(text)
        elif (HERE / name).read_text() != text:
            raise ValueError(f"{name} differs")
    print("Four-wave TT anchors and variation tables passed")


if __name__ == "__main__":
    main()
