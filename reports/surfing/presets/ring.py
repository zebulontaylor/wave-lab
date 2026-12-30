"""Evaluate a pulse-count veto for the middle surfing preset."""

from hashlib import sha256
from pathlib import Path
import json
import os
import re
import subprocess
from tempfile import TemporaryDirectory

if __package__:
    from . import probe
else:
    import probe

IO = probe.SURF / "io/io.spice"
START = 10_000
GATE = 320_000


def source(vdd, temp, shift_mv=0):
    # Raise both threshold magnitudes together on the ring only.
    commands = []
    if shift_mv:
        devices = [(f"xi{i}", pol) for i in range(4) for pol in "np"]
        devices += [("xstart", pol + str(k)) for pol in "np" for k in (1, 2)]
        for device, transistor in devices:
            kind = transistor[0]
            shift = (shift_mv if kind == "n" else -shift_mv) / 1000
            param = f"@m.{device}.x{transistor}.xfet.msky130_fd_pr__{kind}fet_01v8[delvto]"
            commands.extend([f"alter {param} = {shift}", f"print {param}"])
    body = "\n".join(commands)
    return f"""Gated TT oscillator
.option scale=1u klu
.temp {temp}
.param sky130_fd_pr__nfet_01v8__dlc_rotweak=0 sky130_fd_pr__pfet_01v8__dlc_rotweak=0
.include "lod.spice"
.include "sky130_fd_pr__nfet_01v8__tt.corner.spice"
.include "sky130_fd_pr__pfet_01v8__tt.corner.spice"
.include "sky130_fd_pr__nfet_01v8__mismatch.corner.spice"
.include "sky130_fd_pr__pfet_01v8__mismatch.corner.spice"
.include "and.spice"
.include "io.spice"
Vdd vdd 0 {vdd}
Ven en 0 PWL(0 0 185p 0 215p {vdd})
Xstart n4 en n0 vdd io_nand wn=1.35 wp=1.15
Xi0 n0 n1 vdd inv wn=.95
Xi1 n1 n2 vdd inv wn=.95
Xi2 n2 n3 vdd inv wn=.95
Xi3 n3 n4 vdd inv wn=.95
Cc0 n0 0 16f
Cc1 n1 0 16f
Cc2 n2 0 16f
Cc3 n3 0 16f
Cc4 n4 0 16f
Xsense n0 out vdd inv wn=.95
Cload out 0 5f
.control
set num_threads=1
set wr_singlescale
set numdgt=16
save v(out)
{body}
tran 4p {START+GATE+1000}.37p 0 4p
wrdata trace.dat v(out)
quit
.endc
.end
"""


def simulate(directory, vdd, temp, shift_mv=0):
    deck = source(vdd, temp, shift_mv)
    (directory / "ring.sp").write_text(deck)
    subprocess.run(["nice", "-n", "10", "ngspice", "-n", "-b", "ring.sp", "-o", "ring.log"],
                   cwd=directory, env={**os.environ, "OPENBLAS_NUM_THREADS":"1", "OMP_NUM_THREADS":"1"},
                   stdout=subprocess.DEVNULL, check=True)
    log = (directory / "ring.log").read_text().lower()
    if any(s in log for s in ("warning", "error", "aborted")):
        raise ValueError(log[-1000:])
    values = re.findall(r"@m\.\S+\[delvto\]\s*=\s*(\S+)", log)
    shifts = sorted(float(x)*1000 for x in values)
    if shifts != sorted([shift_mv, -shift_mv]*6 if shift_mv else []):
        raise ValueError((shifts, log[-700:]))
    raw = directory/"trace.dat"
    contents = raw.read_bytes()
    raw.unlink()
    rows = [tuple(map(float, line.split())) for line in contents.splitlines()]
    events = []
    for (a, va), (b, vb) in zip(rows, rows[1:]):
        if not 0 < b-a <= 4.001e-12:
            raise ValueError("bad step")
        for level in ((1,5,9) if va < vb else (9,5,1)):
            if min(va, vb) < level*vdd/10 <= max(va, vb):
                t = a+(b-a)*(level*vdd/10-va)/(vb-va)
                events.append((level if va < vb else -level, round(t*1e12, 3)))
    pattern = [1,5,9,-9,-5,-1]
    if not events or any(event != pattern[i%6] for i,(event,t) in enumerate(events)):
        raise ValueError(f"runt pulse {events[:6]}")
    rises = [t for level,t in events if level == 5 and t >= START - 1000]
    return dict(vdd=vdd, temperature_c=temp, shift_mv=shift_mv, deck_sha256=sha256(deck.encode()).hexdigest(),
                samples_sha256=sha256(contents).hexdigest(), rises_ps=rises)


def stage(directory):
    probe.stage(directory)
    (directory / "io.spice").symlink_to(IO)


# Fit to the nominal and hot anchors and both false accepts. The unknown
# supplies and oscillator-only offsets below are outside this fit.
FIT = ((1.80,25,0), (1.80,100,0), (1.75,25,0), (1.85,25,0))
HOLDOUT = tuple((v,25,0) for v in (1.76, 1.77, 1.78, 1.79, 1.81, 1.82, 1.83, 1.84)) + ((1.8,75,0),)
OFFSETS = tuple((v,t,mv) for v,t,_ in FIT for mv in (-25,25))


def permit(code, count):
    """Apply the count veto only to the middle preset."""
    if code == 2:
        return 2 if type(count) is int and 321 <= count <= 330 else 0
    return code if code in (1, 3) else 0


def counts(rises):
    # Allow 15 ps per reference cycle through each boundary and one
    # count of uncertainty for reading the counter.
    def between(start, stop):
        return sum(start <= t < stop for t in rises)
    end = START+GATE
    return (between(START+15, end-33*15)-1, between(START, end),
            between(START-15, end+33*15)+1)


def run():
    output = []
    with TemporaryDirectory() as folder:
        directory = Path(folder)
        stage(directory)
        for trial in FIT + HOLDOUT + OFFSETS:
            row = simulate(directory, *trial)
            if trial in HOLDOUT:
                row["tap"] = probe.simulate(directory, ("tt",trial[0],trial[1]), 10000, 2)
            print(trial, counts(row["rises_ps"]), flush=True)
            output.append(row)
    return dict(io_sha256=sha256(IO.read_bytes()).hexdigest(), trials=output)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    path = probe.HERE/"ring.json"
    result = json.dumps(run(), separators=(",",":"), allow_nan=False) + "\n"
    if args.save:
        path.write_text(result)
    elif path.read_text() != result:
        raise SystemExit("ring result differs")
