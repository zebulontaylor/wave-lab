"""Generate a second burst of dot products for the K4 tile."""
from itertools import combinations
from pathlib import Path
from random import Random

HERE = Path(__file__).parent
start = (HERE / "carry.hex").read_text().splitlines()
pair = (HERE.parents[2] / "wave-eda/replay/adversarial/k3d.hex").read_text().splitlines()
words = start + pair
for first, second in (start[:2], pair):
    # Present each transition to all four physical copies on the same two launches.
    value = 0
    for i, item in enumerate((first, second)):
        n = int(item, 16)
        value |= ((n >> 16 & 65535) | (n >> 48) << 16) << (32 * i)
    for count in range(3):
        for flips in combinations(range(64), count):
            v = value ^ sum(1 << bit for bit in flips)
            for w in (v, v >> 32):
                a, b = w & 65535, (w >> 16) & 65535
                words.append(f"{b:04x}{b:04x}{a:04x}{a:04x}")
rng = Random(41500)
while len(words) < 9984:
    x = rng.getrandbits(64)
    words.extend([f"{x:016x}", f"{x ^ (2**64 - 1):016x}"])
print("\n".join(words))
