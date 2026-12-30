"""Time a speculative latch gate attached to the extracted wave_clock_bridge."""

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PHYSICAL = HERE.parents[3] / "wave-physical"
sys.path.insert(0, str(PHYSICAL))
from sensor.check import CORNERS
from surfing.sync.limits import bound

BRIDGE = json.loads((PHYSICAL / "clock/results.json").read_text())["wave_clock_bridge"]


def verified(path):
    data = path.read_bytes()
    expected = BRIDGE["sha256"][path.name]
    if path.name == "routed.spef":
        # An otherwise identical extraction gets a fresh timestamp.
        data = re.sub(br'^\*DATE "[^"\n]*"$', b'*DATE ""', data, flags=re.M)
        expected = "d89ed4c6dca101a2295773b22d52dcc3a7b1321fad1488b93b229ca01740bd5b"
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"does not match the archived bridge: {path}")
    return path


def attach(route, work):
    """Add the permit = !rst && (launch_enable || !drained) path at the ports."""
    netlist = verified(route / "routed.v").read_text()
    spef = verified(route / "routed.spef").read_text()
    netlist = netlist.replace("(drained,", "(burst, drained,", 1).replace(
        " output drained;", " output drained;\n output burst;\n wire idle, permit;")
    (work / "burst.v").write_text(netlist.replace("endmodule", """\
 sky130_fd_sc_hd__inv_1 stop (.A(launch_enable), .Y(idle));
 sky130_fd_sc_hd__a21oi_1 mask (.A1(idle), .A2(drained), .B1(rst), .Y(permit));
 sky130_fd_sc_hd__dlclkp_4 gate (.CLK(tile_clk), .GATE(permit), .GCLK(burst));
endmodule"""))
    # Only the old nets have extracted RC. Attach each new pin via a 15 Ω stub.
    for port, pin, cell in (("drained", "mask:A2", "a21oi_1"), ("launch_enable", "stop:A", "inv_1"),
                            ("tile_clk", "gate:CLK", "dlclkp_4"), ("rst", "mask:B1", "a21oi_1")):
        i = spef.index("*CAP", spef.index("*P " + port + " "))
        j = spef.index("*END", i)
        spef = (spef[:i] + f"*I {pin} I *D sky130_fd_sc_hd__{cell}\n" +
                spef[i:j] + f"999 {port} {pin} 15\n" + spef[j:])
    for net, driver, load in (("idle", "stop:Y", "mask:A1"), ("permit", "mask:Y", "gate:GATE")):
        spef += f"""
*D_NET {net} 0.001
*CONN
*I {driver} O
*I {load} I
*CAP
1 {driver} 0.0005
2 {load} 0.0005
*RES
1 {driver} {load} 15
*END
"""
    (work / "burst.spef").write_text(spef)


def timing(work, lib, period, bias):
    short = period - 5 - math.ceil(period / 1000)
    proc = subprocess.run(["sta", "-no_init", "-exit", str(HERE / "gate.tcl")],
                          cwd=work, text=True, capture_output=True, check=True,
                          env=dict(os.environ, LIB=str(verified(lib)), PERIOD=str(short / 1000),
                                   HIGH=str((short/2 + bias) / 1000)))
    log = proc.stdout + proc.stderr
    if (re.search("Warning|Error|VIOLATED", log) or "Found 0 partially unannotated" not in log
            or "Found 2 unannotated drivers." not in log or "gate/GCLK" not in log
            or "clkload0/Y" not in log):
        raise ValueError(log)
    # The five bridge flops have high and low checks.
    widths = [float(line.split()[-2]) for line in (work / "widths.rpt").read_text().splitlines()
              if "/CLK (" in line]
    if len(widths) != 10:
        raise ValueError("missing bridge pulse checks")
    short_half = period/2 - 5 - math.ceil((period/2+abs(bias))/1000)
    result = dict(bridge_width_ps=math.floor(min(widths)*1000 - 20 - (short/2 - short_half)))
    for label, count in (("bridge", 24), ("gate", 8)):
        checks = json.loads((work / f"{label}.json").read_text())["checks"]
        if len(checks) != count:
            raise ValueError(f"incomplete {label} timing")
        for sense, kind in (("max", "setup"), ("min", "hold")):
            rows = [c for c in checks if c["path_type"] == sense]
            result[f"{label}_{kind}_ps"] = math.floor(min(c["slack"] for c in rows)*1e12)
    # OpenSTA omits the gate CLK low-width check from the ten DFF rows.
    # Use the first Liberty interval for the assumed 10-20 ps input slew.
    cell = lib.read_text().split('cell ("sky130_fd_sc_hd__dlclkp_4") {', 1)[1]
    section = cell.split('timing_type : "min_pulse_width"', 1)[0].rsplit("timing () {", 1)[1]
    if 'related_pin : "CLK"' not in section or "fall_constraint" not in section:
        raise ValueError("missing clock gate pulse constraint")
    low = period//2 - bias
    result["gate_low_ps"] = low - 5 - math.ceil(low/1000) - 20 - math.ceil(bound(section, None, 20))
    if min(result.values()) < 0:
        raise ValueError(result)
    pins = [c["source_path"][1] for c in checks if c["path_type"] == "max"]
    for net in ("launch_enable", "drained"):
        result[net] = {key + "_ps": math.ceil(1e12*max(p[key] for p in pins if p["net"] == net))
                       for key in ("arrival", "slew")}
    return result


def main():
    from burst import waveform, stage
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", type=Path, help="Original extracted bridge route")
    parser.add_argument("--periods", nargs=3, type=int, required=True, metavar=("TT", "FF", "SS"))
    parser.add_argument("work", type=Path, help="Fresh directory for decks and logs")
    parser.add_argument("--ss-bias", default=120, type=int, help="Additional SS high time in ps")
    parser.add_argument("--ss-flops", action="store_true",
                        help="Run only the biased SS case with 104 transistor DFFs")
    args = parser.parse_args()
    pdk = Path(os.environ["SKY130HD"]).resolve()
    results = {}
    if any(t <= 60 or t % 2 for t in args.periods) or abs(args.ss_bias)+30 >= args.periods[-1]/2:
        parser.error("use even periods with high and low phases longer than 30 ps")
    args.work.mkdir()
    stage(args.work)
    runs = [(name, t, name[:2]) for name, t in zip(CORNERS, args.periods, strict=True)]
    runs.append((CORNERS[-1], args.periods[-1], "ss_trim"))
    if args.ss_flops:
        runs = runs[-1:]
    for name, period, tag in runs:
        work = args.work / tag
        work.mkdir()
        attach(args.route, work)
        lib = pdk / f"sky130_fd_sc_hd__{name}.lib"
        bias = args.ss_bias if tag == "ss_trim" else 0
        row = timing(work, lib, period, bias)
        results[tag] = dict(period_ps=period, high_bias_ps=bias, sta=row,
                            spice=waveform(work, tag[:2], period, row, bias, args.ss_flops))
        (work / "result.json").write_text(json.dumps(results[tag], indent=2)+"\n")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
