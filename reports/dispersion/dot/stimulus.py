"""Save 64 consecutive words from the fitted model's held-out stream."""

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT / "wave-array/surfing"), str(ROOT / "wave-eda")]
import graph
from surfing.native import SEED, words


def generate():
    first, count, prior = 1024, 64, 2
    traffic = words(graph.build("dot4"), first+count)
    return dict(seed=hex(SEED), start=first, count=count, previous=prior,
                words=[f"0x{w:08x}" for w in traffic[first-prior:]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    expected = HERE / "stimulus.json"
    values = json.dumps(generate(),indent=2)+"\n"
    if parser.parse_args().write:
        expected.write_text(values)
    elif values != expected.read_text():
        raise SystemExit(f"Stimulus differs from {expected}")
