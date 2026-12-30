"""Sweep a rising D transition across closure of the routed bit 4 latch."""

import argparse
import csv
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import subprocess
from tempfile import mkdtemp

import numpy as np

from fixture import HERE, fixture, stage_models

VDD = 1.4
# Begin with D high and the latch transparent. The first receiver edge
# captures that one before D falls. The second edge should capture zero.
BUILD = HERE.parents[2] / "build"


@dataclass(frozen=True)
class Case:
    name: str
    offset: float
    step: int = 4
    data_scale: float = 1.0
    gate_scale: float = 1.0
    extra_ff: float = 0.0
    period: int = 14700


def cases(events):
    observed = events[14700]["d_rise"]
    for period in (14300, 15100):
        for step in (4, 1):
            yield Case("replay", events[period]["d_rise"], step=step, period=period)
    # The two controls lie outside the signed setup and hold limits.
    phases = [-1200, -950, -800, -600, -400, -300, -250, -200, -150, -125,
              -100, -75, -50, observed, -25, 0, 25, 50, 75, 100, 150, 200, 400, 800]
    for offset in phases:
        yield Case("nominal", offset)
    for offset in (-150, -100, -50, observed, 0, 50, 100):
        yield Case("fine", offset, step=1)
    for offset in (-100, observed, 0, 100):
        for scale in (.75, 1.25):
            yield Case("data", offset, data_scale=scale)
            yield Case("gate", offset, gate_scale=scale)
        yield Case("load", offset, extra_ff=2)
    # Refine the observed 200 ps bracket. Keep the original case order
    # so the earlier transients can be reused without changing the decks.
    for offset in range(-775, -600, 25):
        yield Case("nominal", offset)
    for offset in range(-800, -599, 25):
        yield Case("fine", offset, step=1)
    for offset in (-750, -700, -650):
        for scale in (.75, 1.25):
            yield Case("data", offset, data_scale=scale)
            yield Case("gate", offset, gate_scale=scale)
        yield Case("load", offset, extra_ff=2)
    for offset in (-750, -700, -650, observed):
        yield Case("early_fall", offset)


def source(pin, initial, edges):
    """Make a linear full-swing ramp around each 50% crossing in ps."""
    points = [f"0 {initial*VDD}"]
    for center, slew, rise in edges:
        half = slew/1.2
        points.append(f"{center-half:.6f}p {VDD*(not rise)} {center+half:.6f}p {VDD*rise}")
    return f"V{pin} {pin} 0 PWL(" + " ".join(points) + ")"


def stimulus(case, inputs):
    times, slew = inputs["events_ps"][case.period], inputs["slew_ps"]
    # Start both clocks high to establish the stored one at DC. At 15.1 ns
    # the first D fall occurs during the low phase before the next opening.
    gate = [(-case.period, False), (times["open"], True), (0, False), (times["reopen"], True)]
    close = 3000 - gate[0][0]
    stop = close + times["sample"] + 5300
    data = [(t, slew["d_fall"], False) for t in times["d_falls"]]
    if case.name == "early_fall":
        data = [(times["open"] - 1000, slew["d_fall"], False)]
    data.append((case.offset, slew["d_rise"] * case.data_scale, True))
    gate_rise = slew["gate_rise"]
    gate_fall = slew["gate_fall"] * case.gate_scale
    return close, stop, {
        "d": sorted(data),
        "gate": [(t, gate_rise if rise else gate_fall, rise) for t, rise in gate],
        "clk": [(t - (.012 if rise else .008), gate_rise if rise else gate_fall, rise)
                for t, rise in gate],
    }


def deck(case, inputs):
    close, stop, edges = stimulus(case, inputs)
    link = inputs["link"]
    sources = [source(pin, 1, [(close+t, slew, rise) for t, slew, rise in seq])
               for pin, seq in edges.items()]
    lines = [
        "SS bit 4 latch and receiver",
        ".option scale=1u",
        ".temp -40",
        ".param sky130_fd_pr__nfet_01v8__dlc_rotweak=0 sky130_fd_pr__pfet_01v8__dlc_rotweak=0",
        '.include "models.spice"',
        '.include "hd.spice"',
        f"Vdd vdd 0 {VDD}",
        *sources,
        "Xstore d gate 0 0 vdd vdd q dlxtp_1",
        f"Csource q 0 {link['q_ff']:.6f}f",
        f"Rline q rx {link['ohm']}",
        f"Csink rx 0 {link['d_ff'] + case.extra_ff:.6f}f",
        "Xreceiver clk rx 0 0 vdd vdd out dfxtp_1",
        f"Cout out 0 {link['sum_ff']}f",
        ".control", "set num_threads=1", "set wr_singlescale", "set numdgt=12",
        f"tran {case.step}p {stop}p 0 {case.step}p",
        "wrdata trace.dat v(d) v(gate) v(clk) v(q) v(rx) v(out)",
        "quit", ".endc", ".end", "",
    ]
    return "\n".join(lines)


def crossings(t, wave, level):
    left = np.flatnonzero((wave[:-1] < level) != (wave[1:] < level))
    fraction = (level-wave[left]) / (wave[left+1]-wave[left])
    return t[left] + fraction*(t[left+1]-t[left])


def level(voltage):
    if voltage <= .1*VDD:
        return "0"
    if voltage >= .9*VDD:
        return "1"
    return "mid"


def measure(case, inputs, trace):
    if trace.shape[1] != 7 or not np.isfinite(trace).all():
        raise ValueError("bad trace columns or samples")
    t, d, gate, clk, q, rx, out = trace.T
    close, stop, edges = stimulus(case, inputs)
    t = t*1e12 - close
    if (np.min(np.diff(t)) <= 0 or np.max(np.diff(t)) > case.step + 0.001 or
            t[-1] < stop - close - 0.001):
        raise ValueError("incomplete transient or invalid timestep")
    times, slew = inputs["events_ps"][case.period], inputs["slew_ps"]
    sample = times["sample"]
    for wave, seq in zip((d, gate, clk), edges.values(), strict=True):
        expected = [t for t, _, _ in seq]
        measured = crossings(t, wave, VDD/2)
        if len(measured) != len(expected) or not np.allclose(measured, expected, atol=.001, rtol=0):
            raise ValueError(f"unexpected pulse times {measured} for {expected}")

    def at(wave, time):
        return round(float(np.interp(time, t, wave)), 6)

    if (level(at(q, times["open"]-1000)) != "1" or level(at(q, -2000)) != "0"
            or level(at(out, -2000)) != "1"):
        raise ValueError("failed to initialize the preceding word")
    # A crossing after the receiver edge can come from reopening. Keep it
    # separate from crossings in the interval that decides this word.
    changes = crossings(t, q, VDD/2)
    before = changes[(changes >= -2000) & (changes <= sample)]
    q_sample, rx_sample, captured = at(q, sample), at(rx, sample), at(out, sample+5000)
    return dict(case=case.name, period_ps=case.period, d_minus_close_ps=case.offset, max_step_ps=case.step,
                d_rise_ps=round(slew["d_rise"]*case.data_scale, 3),
                gate_fall_ps=round(slew["gate_fall"]*case.gate_scale, 3),
                extra_ff=case.extra_ff, q_at_close_v=at(q, 0), q_after_2ns_v=at(q, 2000),
                q_crossings=len(before), first_q50_ps=round(before[0], 3) if len(before) else "",
                q_at_sample_v=q_sample, receiver_d_v=rx_sample, receiver_q_v=captured,
                captured=level(captured))


def run(folder, case, inputs, reuse):
    text = deck(case, inputs)
    path = folder / "run.sp"
    if reuse:
        if path.read_text() != text:
            raise ValueError(f"stale deck in {folder}")
    else:
        folder.mkdir(exist_ok=True)
        path.write_text(text)
        (folder / "trace.dat").unlink(missing_ok=True)
        subprocess.run(["ngspice", "-b", "-n", "run.sp", "-o", "run.log"], cwd=folder,
                       stdout=subprocess.DEVNULL, check=True)
    log = (folder / "run.log").read_text().lower()
    if any(word in log for word in ("aborted", "warning", "error", "failed")):
        raise RuntimeError(f"check {folder}/run.log")
    return measure(case, inputs, np.loadtxt(folder / "trace.dat"))


def write_waveforms(work, schedule, inputs, rows):
    """Keep the witness and the closest sampled offsets on either side of capture."""
    nominal = {r["d_minus_close_ps"]: i for i, r in enumerate(rows) if r["case"] == "nominal"}
    high = max(t for t, i in nominal.items() if rows[i]["captured"] == "1")
    low = min(t for t, i in nominal.items() if rows[i]["captured"] == "0")
    observed = inputs["events_ps"][14700]["d_rise"]
    times = np.arange(-7500, 12001, 20)
    with (HERE / "waveforms.csv").open("w", newline="") as file:
        table = csv.writer(file, lineterminator="\n")
        table.writerow(["d_minus_close_ps", "time_ps", "d_v", "gate_v", "clk_v",
                        "latch_q_v", "receiver_d_v", "receiver_q_v"])
        for offset in (high, low, observed):
            i = nominal[offset]
            close, _, _ = stimulus(schedule[i], inputs)
            trace = np.loadtxt(work / f"{i:02d}/trace.dat")
            time = trace[:, 0]*1e12 - close
            volts = [np.interp(times, time, wave).round(6) for wave in trace[:, 1:].T]
            for values in zip(times, *volts, strict=True):
                table.writerow([offset, *values])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lib-dir", type=Path, default=os.environ.get("SKY130HD"))
    replay = parser.add_mutually_exclusive_group()
    replay.add_argument("--reuse", type=Path, help="rescore the saved transients in this directory")
    replay.add_argument("--extend", type=Path, help="reuse saved transients and run missing cases")
    args = parser.parse_args()
    if not args.lib_dir:
        parser.error("set SKY130HD or pass --lib-dir")
    inputs = fixture(args.lib_dir)
    BUILD.mkdir(parents=True, exist_ok=True)
    work = args.reuse or args.extend or Path(mkdtemp(prefix="dispersion-latch-race-", dir=BUILD))
    print(work, flush=True)
    rows = []
    with open("/tmp/wavepipe-csa-explore.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        inputs["models"] = stage_models(work)
        if not args.reuse and not args.extend:
            version = subprocess.check_output(["ngspice", "--version"], text=True)
            (work / "version.txt").write_text(version)
        inputs["simulator"] = (work / "version.txt").read_text().splitlines()[1].split()[1]
        schedule = list(cases(inputs["events_ps"]))
        for i, case in enumerate(schedule):
            folder = work / f"{i:02d}"
            reuse = args.reuse or (args.extend and (folder / "trace.dat").is_file())
            if not reuse:
                folder.mkdir(exist_ok=True)
                for model in ("models.spice", "hd.spice"):
                    (folder / model).write_bytes((work / model).read_bytes())
            rows.append(run(folder, case, inputs, reuse))
    controls = {r["d_minus_close_ps"]: r["captured"] for r in rows if r["case"] == "nominal"}
    if controls[-1200] != "1" or controls[800] != "0":
        raise ValueError("early and late controls failed")
    write_waveforms(work, schedule, inputs, rows)
    with (HERE / "results.csv").open("w", newline="") as file:
        table = csv.DictWriter(file, fieldnames=rows[0], lineterminator="\n")
        table.writeheader()
        table.writerows(rows)
    (HERE / "inputs.json").write_text(json.dumps(inputs, indent=2) + "\n")
    print(f"{len(rows)} transients in {work}")


if __name__ == "__main__":
    main()
