"""Stress timing margins on the balanced tile under the lab clock and data derates."""
from dataclasses import replace

from hybrid import LAB, TT, graph, pulse_bound, screen, trial
from variation.bounds import available

ROOT = LAB / "build/four_wave/fw4_mid21"


def derate(g, clocks, fraction):
    """Scale the data component of launch Q and each subsequent routed arc."""
    launch = {}
    for (pin, edge), (lo, hi) in g.launch.items():
        clk = clocks[pin.removesuffix("/Q") + "/CLK"]
        if lo <= clk:
            raise ValueError(f"invalid launch clock at {pin}")
        launch[pin, edge] = lo - fraction * (lo - clk), hi + fraction * (hi - clk)
    inputs = {v: [replace(a, early=a.early * (1-fraction), late=a.late * (1+fraction))
                  for a in arcs] for v, arcs in g.inputs.items()}
    return replace(g, launch=launch, inputs=inputs)


def margins(g, period, clock_floor, **clock):
    budget = {k: v // 1000 for k, v in available(period, 2, **clock).items()}
    data = g.estimate([])
    setup = min((budget["setup"] - p["late_ps"] - max(0, p["setup_ps"]) - g.uncertainty,
                 p["name"]) for p in data["endpoints"])
    hold = min((budget["hold"] + p["early_ps"] - max(0, p["hold_ps"]) - g.uncertainty,
                p["name"]) for p in data["endpoints"])
    internal = min((budget["internal"] + p["early_ps"] - p["late_ps"] - p["guard_ps"]
                    - g.uncertainty, p["name"]) for p in data["internal"])
    pulse = pulse_bound(g)
    return dict(setup=setup, hold=hold, internal=internal,
                branch=(budget["directional"] - pulse["min_period_ps"], pulse["sink"]),
                clock=(budget["pulse"] - clock_floor, "clock width"))


if __name__ == "__main__":
    g = graph(ROOT.name, ROOT / "guard")
    clocks = {}
    for line in (ROOT / "guard" / TT / "clock.tsv").read_text().splitlines()[1:]:
        pin, lo, hi = line.split()
        if lo != hi:
            raise ValueError("expected fixed clock arrivals")
        clocks[pin] = float(lo) * 1000
    floor = trial.read(ROOT / "bounds.json")[TT]["clock"]
    clock = dict(jitter_ps=5, drift_ppm=1000, skew_ps=20)
    checks = dict(clock=clock, nominal=margins(g, 1500, floor, jitter_ps=0, drift_ppm=0, skew_ps=0))
    for ppm in (0, 5000, 10000, 15000, 20000, 30000, 50000):
        scaled = derate(g, clocks, ppm / 1_000_000)
        checks[ppm] = margins(scaled, 1500, floor, **clock)
    for key, row in checks.items():
        print(key, row)
    screen.dump(ROOT / "guard.json", checks)
