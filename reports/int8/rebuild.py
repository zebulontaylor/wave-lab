"""Run a fresh matched PPA trial in the five-checkout WavePipe workspace."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import mkdtemp


HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
PHYSICAL = LAB.parent / "wave-physical"
MODEL = LAB.parent / "wave-array/build/int8/region.sv"


def physical(step, *args):
    subprocess.run([sys.executable, "-B", "-m", "int8." + step, *args], cwd=PHYSICAL, check=True)


def cae(project, *args):
    result = subprocess.run([LAB / "scripts/cae.sh", project, *args], cwd=LAB,
                            stdout=subprocess.PIPE, text=True)
    print(result.stdout, end="", flush=True)
    if result.returncode:
        raise SystemExit(result.returncode)
    path, = re.findall(r"^Local results in (.+)$", result.stdout, re.M)
    return Path(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sliced", action="store_true", help="pipeline the accumulator in four-bit digits")
    mode.add_argument("--fast24", action="store_true", help="test 24-bit accumulators and interleaved lanes")
    args = parser.parse_args()
    target = "wave-int8-fast" if args.fast24 else "wave-int8-sliced" if args.sliced else "wave-int8"
    root = PHYSICAL / "build"
    root.mkdir(exist_ok=True)
    build = Path(mkdtemp(prefix="int8_", dir=root))
    print(f"Array build {build}", flush=True)
    rtl = cae(target)
    flags = ["--fast24"] if args.fast24 else ["--sliced"] if args.sliced else []
    physical("build", build, "--model", MODEL, *flags)
    mapped = cae(target + "-mapped")
    pipe, surf = (build / "route" / name for name in ("pipe", "surf"))
    physical("timing", pipe, surf)
    # At the shared period the solver also computes the multiplier's own
    # period bound, which can exceed the ordinary one-cycle path limit.
    def grid(route, pulse_min=0):
        timing = json.loads((route / "timing.json").read_text())
        minimum = max(timing["static"]["min_period_ps"], pulse_min)
        return str(100 * ((minimum + 99) // 100))

    physical("pulses", surf, "--period-ps", grid(pipe))
    def schedule(name, period):
        alt = build / name / "route/surf"
        alt.mkdir(parents=True)
        (build / name / "mul").symlink_to("../mul", target_is_directory=True)
        for filename in ("routed.v", "routed.spef", "timing.json", "mapped.json", "cells.tsv"):
            shutil.copyfile(surf / filename, alt / filename)
        physical("pulses", alt, "--period-ps", period)
        physical("power", "--build", build / name, "prepare", "--variant", "surf",
                 "--name", build.name + "_" + name)

    plan = json.loads((surf / "pulses.json").read_text())
    schedule("fast", grid(surf, plan["min_period_ps"]))
    physical("power", "--build", build, "prepare")
    suffixes = ["power_pipe", "power_surf", "fast_surf"]
    if args.fast24:
        schedule("paired", "3200")
        suffixes.append("paired_surf")
    trials = [f"{build.name}_{suffix}" for suffix in suffixes]
    logs = [cae("wave-int8-gate", trial) for trial in trials]
    pairs, extra = [], []
    if args.fast24:
        pairs = ["--pairs", logs[3]]
        extra = ["--target", logs[3]]
        for trial in trials:
            physical("pair", PHYSICAL / "build/gate" / trial, trial + "_pair")
            pairs.append(cae("wave-int8-gate", trial + "_pair"))
        physical("transient", build / "paired")
    physical("power", "--build", build, "analyze", *logs[:2], "--fast", logs[2], *extra)
    physical("transient", build)
    physical("transient", build / "fast")
    subprocess.run([sys.executable, "-B", HERE / "compare.py", "--dir", build / "report",
                    "--record", build, rtl, mapped, *logs[:3], *pairs], check=True)
    print(build / "report/comparison.json")


if __name__ == "__main__":
    main()
