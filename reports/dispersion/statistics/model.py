"""Compare clock-relative and pulse-relative timing noise in a 36-hop chain."""

from bisect import bisect_right
import csv
import json
from math import sqrt
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "wave-eda"))
from variation.surfing import Pulse, SOURCE, STAGES


PULSE = Pulse.from_sweep(json.loads(SOURCE.read_bytes()), "tt")
STABLE, _ = PULSE.crossings(PULSE.hop)
right = bisect_right(PULSE.phase, STABLE)
GAIN = 1 + (PULSE.delay[right] - PULSE.delay[right - 1]) / (
    PULSE.phase[right] - PULSE.phase[right - 1]
)

# Data delay noise is 1 ps rms. Each tuple gives pulse-hop rms in ps,
# data-to-hop correlation, and correlation between distinct hops.
CASES = (
    (0.0, 0.0, 0.0),
    (0.5, 0.0, 0.0),
    (1.0, 0.0, 0.0),
    (1.25, 0.0, 0.0),
    (1.25, 0.8, 0.0),
    (1.0, 0.0, 0.5),
    (1.0, 1.0, 1.0),
)
ARCHITECTURES = {
    "wave": (1.0, STAGES),
    "surf": (GAIN, STAGES),
    "hybrid": (GAIN, 6),
    "registered": (1.0, 1),
}
SAMPLES = 100_000
SEED = 42017
METRICS = ("arrival", "phase", "pair")


def weights(length, gain, coherence):
    """Covariance-weighted inner products of data and timing contributions."""
    data = gain ** np.arange(length)
    timing = 1 - data

    def inner(u, v):
        return (1 - coherence) * (u @ v) + coherence * u.sum() * v.sum()

    return inner(data, data), inner(timing, timing), inner(data, timing)


def deviation(length, gain, hop_rms, rho, coherence):
    """Rms deviations in ps for a section launched on an exact clock edge."""
    a, b, c = weights(length, gain, coherence)
    arrival = a + hop_rms**2 * b + 2 * rho * hop_rms * c
    phase = a * (1 + hop_rms**2 - 2 * rho * hop_rms)
    pair = 2 * a * (1 - rho**2)
    return sqrt(arrival), sqrt(phase), sqrt(pair)


def crossover(length, rho, coherence):
    """Pulse-hop rms where surfing and the plain wave have equal arrival variance."""
    a, b, c = weights(length, GAIN, coherence)
    # The wave variance is a + b + 2c since the two weight vectors sum to one.
    return (sqrt((rho * c)**2 + b * (b + 2 * c)) - rho * c) / b


def simulate(case):
    """Sample the recurrence directly, including two paths sharing one tap."""
    hop_rms, rho, coherence = case
    rng = np.random.default_rng(SEED)
    common = sqrt(coherence) * rng.standard_normal((3, SAMPLES))
    arrivals = {name: np.zeros((2, SAMPLES)) for name in ARCHITECTURES}
    taps = {name: 0 for name in ARCHITECTURES}
    curved = np.zeros(SAMPLES)
    rows = []
    for stage in range(1, STAGES + 1):
        noise = common + sqrt(1 - coherence) * rng.standard_normal((3, SAMPLES))
        data = rho * noise[0] + sqrt(1 - rho**2) * noise[1:]
        hop = hop_rms * noise[0]
        # Replay the sampled response without linearizing it about STABLE.
        phase = STABLE + curved - taps["surf"]
        if phase.min() < PULSE.phase[1] or phase.max() > PULSE.phase[-2]:
            raise ValueError("phase outside the measured gate sweep")
        curved += np.interp(phase, PULSE.phase, PULSE.delay) - PULSE.hop + data[0]
        for name, (gain, section) in ARCHITECTURES.items():
            length = 1 + (stage - 1) % section
            paths = arrivals[name]
            if length == 1:
                paths.fill(0)
                taps[name] = 0
            reference = taps[name]
            paths += data + (gain - 1) * (paths - reference)
            taps[name] = reference + hop
            samples = (paths[0], paths[0] - taps[name], paths[0] - paths[1])
            row = dict(architecture=name, stage=stage, section_hops=length,
                       hop_rms_ps=hop_rms, rho=rho, coherence=coherence)
            predicted = deviation(length, gain, *case)
            for metric, theory, values in zip(METRICS, predicted, samples):
                if name == "registered" and metric == "phase":
                    row["phase_sd_ps"] = row["phase_mc_ps"] = ""
                    continue
                row[f"{metric}_sd_ps"] = round(theory, 6)
                row[f"{metric}_mc_ps"] = round(float(values.std(ddof=1)), 6)
            rows.append(row)
    return rows, dict(hop_rms_ps=hop_rms, rho=rho, coherence=coherence,
                      arrival_sd_ps=round(float(curved.std(ddof=1)), 6),
                      phase_sd_ps=round(float((curved - taps["surf"]).std(ddof=1)), 6))


def write(name, rows):
    with (HERE / name).open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    curves, nonlinear = [], []
    for case in CASES:
        rows, endpoint = simulate(case)
        curves.extend(rows)
        nonlinear.append(endpoint)
    write("curves.csv", curves)
    write("nonlinear.csv", nonlinear)
    write("crossovers.csv", [
        dict(section_hops=length, rho=rho, coherence=coherence,
             hop_rms_ps=round(crossover(length, rho, coherence), 6))
        for length in (2, 6, 12, STAGES)
        for coherence in (0, 0.5, 1)
        for rho in (-1, -0.5, 0, 0.5, 1)
    ])


if __name__ == "__main__":
    main()
