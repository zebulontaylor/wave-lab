"""Measure an isolated 12-tap timing spine before selecting a burst period."""

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
PHYSICAL = HERE.parents[3] / "wave-physical"
SURF = PHYSICAL / "surfing"
sys.path.insert(0, str(PHYSICAL))
from surfing.pulses.sizing import tapered

# Delay and high width at tap 11, in ps. The input to decode is two
# successive pulse measurements, with no PVT tag or voltage.
BANDS = {1: ((550, 660), (100, 180)), 2: ((900, 1050), (190, 260)), 3: ((2700, 3100), (650, 840))}
# Period, center of the 30 ps input ramp, asynchronous read delay (ps).
SETTINGS = {
    "cut2": {1: (330, 40, 950), 2: (520, 70, 1520), 3: (1800, 120, 4700)},
    "tail3": {1: (330, 40, 970), 2: (480, 70, 1540), 3: (1800, 120, 4800)},
}
ANCHORS = (("ff", 1.95, -40), ("tt", 1.8, 25), ("ss", 1.4, -40), ("tt", 1.8, 100))
BLIND = (("tt", 1.75, 25), ("tt", 1.85, 25), ("ff", 1.8, -40),
         ("ff", 1.65, -40), ("tt", 1.95, 25), ("tt", 1.65, 25), ("tt", 1.55, 25),
         ("ss", 1.5, -40), ("ss", 1.65, -40), ("ss", 1.8, -40))


def decode(samples):
    """Return 0 to inhibit the source on an invalid or ambiguous probe."""
    if len(samples) != 2:
        return 0
    matches = []
    for pair in samples:
        if len(pair) != 2 or not all(math.isfinite(x) and 0 < x < 10000 for x in pair):
            return 0
        quantized = [10 * math.floor(value/10 + .5) for value in pair]
        codes = [code for code, box in BANDS.items() if all(
            lo <= value - 10 and value + 10 <= hi
            for value, (lo, hi) in zip(quantized, box, strict=True))]
        if len(codes) != 1:
            return 0
        matches.extend(codes)
    return matches[0] if matches[0] == matches[1] else 0


def deck(pvt, period, n):
    model, vdd, temp = pvt
    # Lump each of the two balanced first-branch slots at the 8.5 fF
    # dummy load used in the connected circuit. Retain its 1 fF wire.
    network = tapered(12, prefix="b0_", wn=.95)
    pads = "\n".join(f"Cload{i} b0_{i} 0 17f" for i in range(12))
    nodes = " ".join(f"v(b0_{i})" for i in range(12))
    pulse = ["Vclk clk 0 PWL(0 0"]
    for i in range(n):
        r = 200 + period*i
        f = r + period//2
        pulse.append(f"+ {r-15}p 0 {r+15}p {vdd} {f-15}p {vdd} {f+15}p 0")
    clock = "\n".join(pulse) + ")"
    # Avoid a roundoff-sized last solver step at an integer stop time.
    stop = max(r+4200, f+200) + 0.37
    return f"""Isolated traveling pulse monitor
.option scale=1u klu
.temp {temp}
.param sky130_fd_pr__nfet_01v8__dlc_rotweak=0 sky130_fd_pr__pfet_01v8__dlc_rotweak=0
.include "lod.spice"
.include "sky130_fd_pr__nfet_01v8__{model}.corner.spice"
.include "sky130_fd_pr__pfet_01v8__{model}.corner.spice"
.include "sky130_fd_pr__nfet_01v8__mismatch.corner.spice"
.include "sky130_fd_pr__pfet_01v8__mismatch.corner.spice"
.include "and.spice"
.include "chain.spice"
Vdd vdd 0 {vdd}
{clock}
{network}{pads}
.control
set num_threads=1
set wr_singlescale
set numdgt=16
save v(clk) {nodes}
tran 2p {stop}p 0 2p
wrdata trace.dat v(clk) {nodes}
quit
.endc
.end
"""


def inspect(rows, column, vdd, n):
    """Count ordered 10–50–90% transitions and interpolate half-supply events."""
    crossings = []
    for i in range(1, len(rows)):
        a, b = rows[i-1][column], rows[i][column]
        for threshold in ((1, 5, 9) if b > a else (9, 5, 1)):
            target = vdd * threshold/10
            if min(a, b) < target <= max(a, b):
                t = rows[i-1][0] + (rows[i][0]-rows[i-1][0])*(target-a)/(b-a)
                crossings.append((threshold if a < b else -threshold, 1e12*t))
    if [level for level, _ in crossings] != [1, 5, 9, -9, -5, -1]*n:
        return []
    return [(crossings[i+1][1], crossings[i+4][1]) for i in range(0, n*6, 6)]


def simulate(directory, pvt, period, n):
    source = deck(pvt, period, n)
    (directory / "probe.sp").write_text(source)
    subprocess.run(["nice", "-n", "10", "ngspice", "-b", "-n", "probe.sp", "-o", "run.log"],
                   cwd=directory, env={**os.environ, "OPENBLAS_NUM_THREADS":"1", "OMP_NUM_THREADS":"1"},
                   stdout=subprocess.DEVNULL, check=True)
    log = (directory / "run.log").read_text().lower()
    if any(s in log for s in ("warning", "error", "aborted")):
        raise ValueError(log[-600:])
    trace = directory / "trace.dat"
    rows = [list(map(float, line.split())) for line in trace.read_text().splitlines()]
    result = dict(deck_sha256=sha256(source.encode()).hexdigest(), samples_sha256=sha256(trace.read_bytes()).hexdigest())
    trace.unlink()
    # ngspice can emit an additional endpoint closer than the printed
    # precision of time. Collapse it only for an unchanged waveform.
    if rows[-1][0] == rows[-2][0] and max(abs(a-b) for a,b in zip(rows[-1], rows[-2])) < 1e-8:
        rows.pop()
    if (any(len(row) != 14 or not all(map(math.isfinite, row)) for row in rows)
            or any(not 0 < b[0]-a[0] <= 2.001e-12 for a,b in zip(rows, rows[1:]))):
        raise ValueError("invalid transient grid")
    clk, *taps = [inspect(rows, j, pvt[1], n) for j in range(1, 14)]
    if len(clk) != n or any(abs(r - 200 - period*i) > .001 or abs(f-r-period/2) > .001
                            for i, (r, f) in enumerate(clk)):
        raise ValueError("wrong input pulses")
    bad = [j for j, tap in enumerate(taps) if len(tap) != n]
    last = [[round(r-c, 3), round(f-r, 3)] for (r, f), (c, _) in zip(taps[-1], clk)]
    return dict(result, bad_taps=bad, last_ps=last, pulses=(12-len(bad))*n)


def stage(directory):
    files = [SURF / "and.spice", SURF / "pulses/chain.spice"]
    for digest, name in (line.split() for line in (SURF / "models.sha256").read_text().splitlines()):
        path = PHYSICAL / "build/surfing/models" / Path(name).name
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"changed {path.name}")
        files.append(path)
    for path in files:
        (directory / path.name).symlink_to(path)


def run():
    with TemporaryDirectory() as name:
        directory = Path(name)
        stage(directory)
        output = []
        for pvt in BLIND[:1] + ANCHORS + BLIND[1:]:
            test = simulate(directory, pvt, 10000, 2)
            code = 0 if test["bad_taps"] else decode(test["last_ps"])
            bursts = {}
            if code:
                for period in sorted({table[code][0] for table in SETTINGS.values()}):
                    bursts[str(period)] = simulate(directory, pvt, period, 6)
            print(pvt, test["samples_sha256"], test["last_ps"], code, {k: v["bad_taps"] for k,v in bursts.items()}, flush=True)
            output.append(dict(pvt=pvt, probe=test, code=code, bursts=bursts))
    return dict(version=subprocess.check_output(["ngspice", "-v"], text=True).splitlines()[1],
                includes={str(p.relative_to(SURF)):sha256(p.read_bytes()).hexdigest()
                          for p in (SURF/"and.spice", SURF/"pulses/chain.spice", SURF/"models.sha256")},
                trials=output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    path = HERE/"probe.json"
    result = json.dumps(run(), indent=2, allow_nan=False) + "\n"
    if args.save:
        path.write_text(result)
    elif path.read_text() != result:
        raise SystemExit("probe result differs")
