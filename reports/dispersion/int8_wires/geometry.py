"""Read the twelve product routes in chip coordinates from the archived DEF."""

from functools import lru_cache
from pathlib import Path
import re
import tarfile


@lru_cache(None)
def floorplan():
    evidence = Path(__file__).resolve().parents[2] / "int8/fast24/evidence.tar.xz"
    with tarfile.open(evidence) as src:
        text = src.extractfile("surf/routed.def").read().decode()
    units, = re.findall(r"UNITS DISTANCE MICRONS (\d+)", text)
    return text, int(units)


@lru_cache(None)
def segments(name, length):
    text, dbu = floorplan()
    body, = re.findall(r"^    - " + re.escape(name) + r" .*? ;", text, re.M | re.S)
    result = []
    total = 0
    for x, y, x1, y1 in re.findall(
            r"\( (\d+) (\d+)(?: \d+)? \) \( (\*|\d+) (\*|\d+)(?: \d+)? \)", body):
        a, b = int(x), int(y)
        c, d = int(x if x1 == "*" else x1), int(y if y1 == "*" else y1)
        result.append(((a/dbu, b/dbu), (c/dbu, d/dbu)))
        total += abs(c-a) + abs(d-b)
    if total != round(length*dbu):
        raise ValueError(f"{name} wire length differs from the extracted layout")
    return result
