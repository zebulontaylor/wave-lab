"""Connected SKY130 pulse chain. All times are in ps."""

import argparse
import csv
from dataclasses import dataclass, asdict
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
SURFING = LAB.parent / "wave-physical/surfing"
sys.path.insert(0, str(SURFING))
import sweep

DEPTH = 24
VDD = sweep.VDD
OFFSETS = (0, -80, 80, -60, 60, -40, 40, -20, 20)
FIELDS = (
    "run", "corner", "stride", "step_ps", "hop_ps", "launch", "role",
    "offset_ps", "depth", "reference_ps", "fast_ps", "rise_ps", "fall_ps",
    "width_ps", "peak_v", "low_v", "phase_ps", "latency_ps", "propagation_ps",
    "residual_ps", "reset_margin_ps",
)


@dataclass(frozen=True)
class Case:
    name: str
    stride: int
    hop: float
    corner: str = "tt"
    step: int = 2
    offsets: tuple = OFFSETS
    period: float = 960
    center: float = -27.5

    def launches(self):
        # The first pulse conditions the floating midpoint. Keep a second
        # warmup and a final zero-offset pulse to check for history effects.
        return (0, 0, *self.offsets, 0)

    def grid(self, launch, depth):
        return 300 + launch * self.period + depth * self.hop

    def active(self, depth):
        return depth > 0 and self.stride and depth % self.stride == 0


def isolated_case(stride):
    """Set the ideal schedule from the isolated gate, before connecting it."""
    curve = json.loads((SURFING / "results.json").read_text())["curves"]["tt"]
    hop, _ = sweep.operating_point(curve)
    slow = curve["unassisted_ps"]
    gaps = (stride - 1) * slow
    interval = math.sqrt((gaps + min(curve["delay_ps"])) * stride * slow)
    target = interval - gaps
    delays = curve["delay_ps"]
    i = next(i for i, delay in enumerate(delays) if delay < target)
    root = sweep.PHASE[i - 1] + (sweep.PHASE[i] - sweep.PHASE[i - 1]) * (
        (target - delays[i - 1]) / (delays[i] - delays[i - 1])
    )
    center = (stride - 1) * interval / stride - gaps + root
    return Case(f"tt_isolated{stride}", stride, interval / stride, period=24 * hop,
                center=center, offsets=(0, -hop / 2, hop / 2))


def cases():
    for label, stride, hop in (("ground", 0, 57), ("every", 1, 57),
                               ("every2", 2, 66), ("every4", 4, 69),
                               ("stale", 1, 54)):
        yield Case(f"tt_{label}", stride, hop)
        yield Case(f"tt_{label}_1ps", stride, hop, step=1)
        if stride and label != "stale":
            yield Case(f"tt_{label}_reverse", stride, hop, offsets=OFFSETS[::-1])
    yield Case("tt_wide", 1, 57, offsets=tuple(2 * offset for offset in OFFSETS))
    for corner in ("ff", "ss"):
        yield Case(f"{corner}_ground", 0, 57, corner)
        yield Case(f"{corner}_every", 1, 57, corner)
    for stride in (1, 2, 4):
        yield isolated_case(stride)


def stimulus(case):
    launches = case.launches()
    times = [case.grid(i, 0) + case.center + offset for i, offset in enumerate(launches)]
    body = sweep.source("data", "y0 0", times, sweep.DATA)
    for j in range(1, DEPTH + 1):
        body += f"Xg{j} y{j-1} y{j-1} f{j} y{j} vdd surf\n"
        body += f"Cl{j} y{j} 0 {1 if j < DEPTH else 6}f\n"
        if case.active(j):
            markers = [case.grid(i, j - 1) for i in range(len(launches))]
            body += sweep.source(f"f{j}", f"f{j} 0", markers, sweep.FAST)
        else:
            body += f"Vf{j} f{j} 0 0\n"
    return body


def edges(time, volts):
    """Pair each rising edge with its fall, including every crossing in the drain."""
    hits = []
    if volts[0] >= VDD / 2:
        raise ValueError("initial high")
    for i in range(1, len(time)):
        a, b = volts[i - 1], volts[i]
        if (a < VDD / 2) != (b < VDD / 2):
            stamp = time[i - 1] + (VDD / 2 - a) * (time[i] - time[i - 1]) / (b - a)
            hits.append((stamp, i))
    if len(hits) % 2:
        raise ValueError("incomplete pulse")
    return [(rise, fall, start, stop) for (rise, start), (fall, stop)
            in zip(hits[::2], hits[1::2])]


def measure(case, time, outputs, dynamic, resets):
    rows = []
    inputs = case.launches()
    preceding = []
    for depth, volts in enumerate(outputs):
        pulses = edges(time, volts)
        if len(pulses) != len(inputs):
            raise ValueError(f"{case.name} y{depth}: {len(pulses)} of {len(inputs)} pulses")
        prev_stop = 0
        for launch, (rise, fall, start, stop) in enumerate(pulses):
            offset = inputs[launch]
            reference = case.grid(launch, depth)
            fast = case.grid(launch, depth - 1) if case.active(depth) else None
            nominal = case.grid(launch, 0) + case.center
            peak = max(volts[start:stop])
            low = min(volts[prev_stop:start])
            if peak < 0.9 * VDD or low > 0.1 * VDD:
                raise ValueError(f"{case.name} y{depth} launch {launch}: invalid swing")
            margin = None
            if depth:
                previous_rise = preceding[launch][0]
                # Each output must follow the same input's rise by less than
                # one data pulse. This prevents a dropped edge shifting all IDs.
                if not 0 < rise - previous_rise < sweep.DATA:
                    raise ValueError(f"{case.name} y{depth} launch {launch}: unmatched edge")
                before = min(previous_rise, fast if fast is not None else previous_rise)
                onset = before - sweep.SLEW / 2
                g = dynamic[depth - 1]
                pre = resets[depth - 1]
                i = start - 1
                while time[i] >= onset:
                    i -= 1
                while i > 0 and volts[i] <= 0.1 * VDD and min(g[i], pre[i]) >= 0.9 * VDD:
                    i -= 1
                # Keep crossings even if a new FAST pulse arrives before
                # the previous output and reset nodes have settled.
                margin = max(0.0, onset - time[i + 1])
            elif abs(rise - nominal - offset) > 0.001:
                raise ValueError(f"{case.name} launch {launch}: incorrect input phase")
            role = "warmup" if launch < 2 else "tail" if launch == len(inputs) - 1 else "trial"
            rows.append(dict(run=case.name, corner=case.corner, stride=case.stride,
                             step_ps=case.step, hop_ps=case.hop, launch=launch,
                             role=role, offset_ps=offset, depth=depth, reference_ps=reference,
                             fast_ps=fast, rise_ps=rise, fall_ps=fall, width_ps=fall-rise,
                             peak_v=peak, low_v=low, phase_ps=rise-reference,
                             latency_ps=rise-nominal,
                             propagation_ps=rise-rows[launch]["rise_ps"] if depth else 0,
                             reset_margin_ps=margin))
            prev_stop = stop
        preceding = pulses
    center = {r["depth"]: r["latency_ps"] for r in rows
              if r["role"] == "trial" and r["offset_ps"] == 0}
    for row in rows:
        row["residual_ps"] = row["latency_ps"] - center[row["depth"]]
    return rows


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def stage(build):
    cache = SURFING.parent / "build/surfing/models"
    (build / "models").mkdir()
    for entry in (SURFING / "models.sha256").read_text().splitlines():
        checksum, name = entry.split()
        path = cache / Path(name).name
        if digest(path) != checksum:
            raise ValueError(f"model digest mismatch in {path}")
        shutil.copyfile(path, build / "models" / path.name)
    shutil.copyfile(SURFING / "and.spice", build / "and.spice")


def simulate(case, build):
    outputs = [f"y{i}" for i in range(DEPTH + 1)]
    dynamic = [f"xg{i}.g" for i in range(1, DEPTH + 1)]
    resets = [f"xg{i}.pre" for i in range(1, DEPTH + 1)]
    # End between grid points to avoid a vanishing last integration step.
    stop = case.grid(len(case.launches()) - 1, 0) + 2911.234567
    time, *signals = sweep.simulate(case.corner, case.name, stimulus(case),
                                    outputs + dynamic + resets, stop, step_ps=case.step)
    return extract(case, build, time, signals)


def extract(case, build, time, signals):
    if any(b <= a for a, b in zip(time, time[1:])):
        raise ValueError(f"{case.name}: invalid sample times")
    rows = measure(case, time, signals[:DEPTH + 1], signals[DEPTH + 1:2 * DEPTH + 1],
                   signals[2 * DEPTH + 1:])
    stem = f"{case.corner}_{case.name}"
    source = {ext: digest(build / f"{stem}.{ext}") for ext in ("sp", "dat", "log")}
    data = dict(case=asdict(case), samples=len(time), sha256=source,
                reset_failures=sum(r["reset_margin_ps"] == 0 for r in rows),
                min_g_v=min(min(trace) for trace in signals[DEPTH + 1:2 * DEPTH + 1]),
                max_y_v=max(max(trace) for trace in signals[:DEPTH + 1]))
    return rows, data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="*", help="optional subset of named cases")
    args = parser.parse_args()
    matrix = {case.name: case for case in cases()}
    selected = [matrix[name] for name in args.runs] if args.runs else list(matrix.values())
    build = Path(tempfile.mkdtemp(prefix="dispersion-chain-", dir=LAB / "build"))
    print(build, flush=True)
    stage(build)
    sweep.BUILD = build
    record(build, selected, simulate)


def record(build, selected, run_case):
    version = subprocess.check_output(["ngspice", "-v"], text=True)
    info = {
        "model": "sky130_fd_pr", "revision": sweep.REV,
        "ngspice": next(line.split()[1] for line in version.splitlines() if "ngspice-" in line),
        "depth": DEPTH, "supply_v": VDD, "temperature_c": 25,
        "slew_ps": sweep.SLEW, "data_width_ps": sweep.DATA, "fast_width_ps": sweep.FAST,
        "source_sha256": {str(path.relative_to(LAB.parent)): digest(path)
                          for path in (Path(__file__).resolve(), SURFING / "and.spice",
                                       SURFING / "models.sha256", SURFING / "results.json",
                                       SURFING / "sweep.py")},
        "runs": {},
    }
    with (build / "events.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for case in selected:
            rows, info["runs"][case.name] = run_case(case, build)
            for row in rows:
                writer.writerow({k: round(v, 9) if isinstance(v, float) else v
                                 for k, v in row.items()})
            file.flush()
            endpoint = [row["latency_ps"] for row in rows
                        if row["depth"] == DEPTH and row["role"] == "trial"]
            failures = info["runs"][case.name]["reset_failures"]
            print(f"{case.name} spread {max(endpoint) - min(endpoint):.4f} ps, "
                  f"{failures} reset failures", flush=True)
    info["events_sha256"] = digest(build / "events.csv")
    (build / "manifest.json").write_text(json.dumps(info, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
