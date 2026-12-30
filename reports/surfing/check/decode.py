"""Recover whole words from dual-rail pulses. All times are absolute ps."""

from bisect import bisect_right
from dataclasses import dataclass
from math import isfinite


WIDTHS = {"fa": (3, 2), "add2": (4, 3), "mul2": (4, 4), "dot4": (32, 10), "tile": (64, 40)}


def require(condition, error):
    if not condition:
        raise ValueError(error)


def finite(x):
    return type(x) in (int, float) and isfinite(x)


def result(name, word):
    """Unsigned arithmetic on packed operands. A tile stores rows before columns."""
    if name == "fa":
        return word.bit_count()
    if name == "add2":
        return (word >> 2) + (word & 3)
    if name == "mul2":
        return (word >> 2) * (word & 3)
    side = {"dot4": 1, "tile": 2}[name]
    vectors = [[(word >> (16*i + 4*k)) & 15 for k in range(4)] for i in range(2*side)]
    sums = [sum(a*b for a, b in zip(row, col))
            for row in vectors[:side] for col in vectors[side:]]
    return sum(dot << (10*i) for i, dot in enumerate(sums))


def train(label, pulses, stop, count=None):
    """Validate every edge before assigning launch numbers."""
    if count is not None:
        require(len(pulses) == count, f"{label} has {len(pulses)} pulses, expected {count}")
    previous = 0
    for i, (rise, fall) in enumerate(pulses):
        require(finite(rise) and finite(fall) and previous < rise < fall < stop,
                f"{label} pulse {i} has invalid edges {rise}, {fall} ps after {previous} ps")
        previous = fall


def spine(taps, count, period, stop, root=None):
    """Follow the same edge down the chain, including the first and last launch."""
    previous = root
    if root is not None:
        train("root", root, stop, count)
    for level, tap in enumerate(taps):
        train(f"tap {level}", tap, stop, count)
        for i, (rise, _) in enumerate(tap):
            require(abs(rise - tap[0][0] - i*period) < period/2,
                    f"tap {level} slipped at launch {i}")
            if previous is not None:
                delay = rise - previous[i][0]
                require(0 < delay < period/2,
                        f"tap {level} at launch {i} advanced by {delay:g} ps")
        previous = tap


@dataclass(frozen=True)
class Word:
    value: int
    first_rise: float
    last_rise: float
    first_fall: float
    last_fall: float


def decode(label, bus, width, anchors, period, stop, *, stored=False, bit_anchors=None, staggered=False):
    """Merge both rail trains by time, without consulting expected data."""
    require(len(bus) == width, f"{label} has {len(bus)} bits, expected {width}")
    if bit_anchors is not None:
        require(len(bit_anchors) == width and all(len(a) == len(anchors) for a in bit_anchors),
                f"incomplete {label} timing leaves")
    bits = []
    require(not staggered or (stored and bit_anchors is not None),
            "staggered outputs need individual timing leaves and storage")
    for bit, rails in enumerate(bus):
        key = f"{label} bit {bit}"
        require(len(rails) == 2, f"{key} requires both rails")
        events = []
        for value, pulses in enumerate(rails):
            train(f"{key} rail {value}", pulses, stop)
            events.extend((rise, fall, value) for rise, fall in pulses)
        require(len(events) == len(anchors),
                f"{key} has {len(events)} pulses for {len(anchors)} launches")
        events.sort()
        times = anchors if bit_anchors is None else bit_anchors[bit]
        for i, (rise, fall, _) in enumerate(events):
            require(abs(rise - times[i]) < period/2,
                    f"{key} launch {i} rose at {rise:g} ps outside its timing slot")
            require(i == 0 or rise > events[i-1][1], f"{key} launch {i} has no spacer")
        bits.append(events)
    words = []
    for i, events in enumerate(zip(*bits, strict=True)):
        rises, falls, values = zip(*events)
        word = Word(sum(v << j for j, v in enumerate(values)),
                    min(rises), max(rises), min(falls), max(falls))
        # A bank of independent receiving latches need not see all bits high
        # together. Its stored Q values must instead agree on the read edge.
        require(stored or word.last_rise < word.first_fall,
                f"{label} launch {i} has no common valid interval")
        require(staggered or not words or words[-1].last_fall < word.first_rise,
                f"{label} launch {i} has no common spacer")
        words.append(word)
    return words


def check(name, kind, corner, period, stop, words, inputs, outputs, taps, *,
          root=None, links=0, require_two=None, input_bits=None, input_anchors=None, output_anchors=None):
    """Use each pin's physical launch or capture stage to number pulses."""
    ni, no = WIDTHS[name]
    require(finite(period) and period > 0 and finite(stop) and stop > 0, "invalid trace duration")
    count = len(words)
    require(count >= 3 and all(type(x) is int and 0 <= x < 1 << ni for x in words),
            "need at least three packed launch words")
    require(all(any(words[i] != words[i-p] for i in range(p, count))
                for p in range(1, count//2 + 1)),
            "periodic launch history can hide a wave slip")
    spine(taps, count, period, stop, root)
    if input_bits is None:
        input_bits = range(ni)
    require(set(input_bits) == set(range(ni)), "missing input bits")
    src = decode("input", inputs, len(input_bits), [r for r, _ in taps[0]], period, stop,
                 bit_anchors=input_anchors)
    dst = decode("output", outputs, no, [r for r, _ in taps[-1]], period, stop,
                 stored=kind == "native" or name in ("dot4", "tile"), bit_anchors=output_anchors,
                 staggered=output_anchors is not None)
    for i, (word, a, b) in enumerate(zip(words, src, dst, strict=True)):
        physical = sum((word >> bit & 1) << j for j, bit in enumerate(input_bits))
        require(a.value == physical, f"launch {i} drove {a.value:#x}, expected {physical:#x}")
        expected = result(name, word)
        require(expected == b.value,
                f"launch {i} of {word:#x} returned {b.value:#x}, expected {expected:#x}")
        require(a.last_rise < b.first_rise, f"launch {i} result precedes completed input")

    # Count only fully launched words for which no result bit has appeared.
    completed = [b.first_rise for b in dst]
    peak = max(i + 1 - bisect_right(completed, a.last_rise) for i, a in enumerate(src))
    if require_two is None:
        require_two = (kind != "sync" and name in ("dot4", "tile")) or links
    if require_two:
        require(peak >= 2, f"{name} never had two waves in flight")
    latency = [b.last_rise - a.first_rise for a, b in zip(src, dst)]
    return dict(operation=name, kind=kind, corner=corner, period_ps=period, width=no, links=links,
                launches=count, peak_inflight=peak,
                min_aperture_ps=min(b.first_fall - b.last_rise for b in dst),
                min_spacer_ps=min(b.first_rise - a.last_fall for a, b in zip(dst, dst[1:])),
                min_latency_ps=min(latency), max_latency_ps=max(latency))
