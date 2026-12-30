"""Write 10,000 packed input words and their expected results for the gate bench."""

from itertools import islice
from random import Random


def launches():
    # The bench repeats these after recalibration. Both pairs toggle every result bit.
    yield 0x00, 0xff, 0
    yield 0xff, 0xff, 7
    yield 0xaa, 0x55, 7
    yield 0x55, 0x55, 0

    for bit in range(8):
        mask = 1 << bit
        yield mask, 0, 0
        yield 0, mask, 7
        yield mask, mask, 0
        yield mask, 0xff ^ mask, 7

    # Cross every possible count with every bias, including carries into bit 3.
    for count in range(9):
        for bias in range(8):
            yield 0xff, (1 << count) - 1, bias

    rng = Random(0xB1A5)
    while True:
        yield rng.getrandbits(8), rng.getrandbits(8), rng.getrandbits(3)


def lines():
    yield "launch a:8 b:8 bias:3"
    yield "capture result:4"
    for a, b, bias in islice(launches(), 10_000):
        word = a | (b << 8) | (bias << 16)
        score = 8 - (a ^ b).bit_count() + bias
        yield f"{word:05x} {score:x}"


if __name__ == "__main__":
    for line in lines():
        print(line)
