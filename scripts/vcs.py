#!/usr/bin/env python3
"""Run one WavePipe testbench in the matching source tree on CAE."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

BASELINE = "Y-2026.03_Full64"
GATE_CASES = [("tt", 900, 2), ("ff", 570, 2), ("ss", 3576, 2), ("tt", 2000, 1)]
TESTS = {
    "wave-physical": ("parity_gate_tb", ("gate/cells.v", "build/route/parity_wave/routed.v",
                                         "gate/parity_gate_tb.sv")),
    "wave-array": ("dot4_tb", ("rtl/dot4.sv", "rtl/dot4_tile.sv", "tb/dot4_tb.sv")),
    "wave-rv32": ("rv32_tb", ("rtl/sll.sv", "rtl/rv32_core.sv", "tb/rv32_tb.sv")),
}


def run(folder, name, *cmd):
    path = folder / (name + ".log")
    with path.open("w") as log:
        result = subprocess.run(["synopsys-run", *cmd], cwd=folder, stdout=log,
                                stderr=subprocess.STDOUT)
    text = path.read_text(errors="replace")
    if result.returncode:
        print(text, file=sys.stderr)
        raise SystemExit(result.returncode if result.returncode > 0 else 128 - result.returncode)
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", choices=TESTS)
    parser.add_argument("--sources", action="store_true", help="list files to stage from the project")
    args = parser.parse_args()
    top, sources = TESTS[args.project]
    gate = args.project == "wave-physical"
    if args.sources:
        print(*sources, sep="\n")
        if gate:
            for corner in sorted({case[0] for case in GATE_CASES}):
                print(f"build/gate/{corner}.sdf")
        return
    root = Path(__file__).resolve().parents[1]
    folder = root / "build" / "vcs"
    folder.mkdir(parents=True, exist_ok=True)
    version = run(folder, "version", "vcs", "-full64", "-ID")
    match = re.search(r"Compiler version\s*=\s*VCS\s+(\S+)", version)
    if not match or match[1] != BASELINE:
        raise SystemExit(f"Expected VCS {BASELINE}. See version.log")
    print(f"VCS {BASELINE}  top {top}", flush=True)
    shared = ["vcs", "-full64", "-sverilog", "-top", top, *[str(root / path) for path in sources]]
    if gate:
        # Each binary must contain exactly one SDF annotation for this instance.
        compiled = set()
        for corner, period, latency in GATE_CASES:
            binary = "simv_" + corner
            if corner not in compiled:
                log = run(folder, "compile_" + corner, *shared, "-timescale=1ps/1fs", "+maxdelays",
                          "+sdfverbose", "+define+CORNER_" + corner.upper(),
                          "-Mdir=csrc_" + corner, "-o", binary)
                if (not re.search(r"Total warnings:\s*0\b", log)
                        or not re.search(r"Total errors:\s*0\b", log)
                        or re.search(r"Warning-\[SDF|Error-\[", log, re.I)):
                    raise SystemExit(f"Check SDF annotation in compile_{corner}.log")
                compiled.add(corner)
            name = f"{corner}_{period}"
            print(f"Simulating {name} ps", flush=True)
            text = run(folder, name, "./" + binary, "-exitstatus", "+sdfverbose",
                       f"+period_ps={period}", f"+expect_cycles={latency}", f"+trace={name}_events.log")
            marker = f"PASS {top} period_ps={period} expect_cycles={latency}"
            if (marker not in text or "checked=10000 " not in text
                    or re.search(r"Warning-\[SDF|Error-\[|Timing violation", text, re.I)):
                raise SystemExit(f"Inspect {name}.log for an annotation or capture failure")
            print(next(line for line in text.splitlines() if marker in line))
        return
    run(folder, "compile", *shared, "-timescale=1ns/1ps", "-o", "simv")
    output = run(folder, "simulation", "./simv", "-exitstatus")
    print(output, end="")
    if not re.search(rf"^PASS {top}\b", output, re.MULTILINE):
        raise SystemExit(f"Missing PASS {top} in simulation.log")


if __name__ == "__main__":
    main()
