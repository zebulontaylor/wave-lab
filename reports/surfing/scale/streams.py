"""Fixed unsigned reductions on complete sample windows and reference words."""

from hashlib import sha256

if __package__:
    from .cases import Region
else:
    from cases import Region


def regions():
    yield Region("fir3", dict(left=6, center=6, right=6), dict(filtered=8),
                 ("left_q + (center_q << 1) + right_q",),
                 lambda a, b, c: (a + 2*b + c,))
    yield Region("weighted4", dict(x0=4, x1=4, x2=4, x3=4, w0=3, w1=3, w2=3, w3=3, bias=4),
                 dict(total=9),
                 ("x0_q*w0_q + x1_q*w1_q + x2_q*w2_q + x3_q*w3_q + bias_q",),
                 lambda *args: (sum(x*w for x, w in zip(args[:4], args[4:8], strict=True)) + args[8],))
    terms = [f"(a{i}_q >= b{i}_q ? a{i}_q - b{i}_q : b{i}_q - a{i}_q)" for i in range(4)]
    total = "(" + " +\n            ".join(terms) + ")"
    yield Region("sad4", dict(a0=5, a1=5, a2=5, a3=5, b0=5, b1=5, b2=5, b3=5),
                 dict(distance=6, clipped=1),
                 (f"{total} > 7'd63 ? 6'd63 : {total}", f"{total} > 7'd63"), saturated)


def saturated(*samples):
    magnitude = sum(abs(a-b) for a, b in zip(samples[:4], samples[4:], strict=True))
    return min(magnitude, 63), int(magnitude > 63)


# Each row follows the RTL port order. The first six words train. The last
# six are disjoint, including the carry and clipping boundaries.
WORDS = {
    "fir3": [
        (0, 0, 0), (63, 63, 63), (63, 32, 0), (0, 33, 62), (1, 0, 2), (22, 51, 9),
        (63, 0, 0), (0, 63, 63), (0, 1, 0), (63, 31, 2), (1, 63, 1), (46, 12, 61),
    ],
    "weighted4": [
        (0,)*9, (15,)*4 + (7,)*4 + (15,), (15, 15, 15, 0, 7, 7, 3, 0, 0),
        (15, 15, 15, 0, 7, 7, 3, 0, 1), (1, 14, 9, 5, 4, 7, 0, 5, 15),
        (15, 0, 15, 0, 0, 7, 0, 7, 0),
        (15,)*4 + (0,)*5, (0,)*4 + (7,)*4 + (15,), (15, 15, 15, 15, 5, 4, 5, 3, 0),
        (12, 15, 13, 10, 6, 5, 3, 7, 0), (0, 3, 13, 8, 1, 2, 4, 6, 9),
        (15, 14, 15, 15, 7, 7, 7, 7, 14),
    ],
    "sad4": [
        (0,)*8, (31,)*4 + (0,)*4, (0,)*4 + (31,)*4, (31, 31, 1, 0, 0, 0, 0, 0),
        (0, 0, 0, 0, 31, 31, 1, 1), (16, 9, 18, 27, 12, 15, 18, 25),
        (31,)*8, (31, 0, 31, 0, 0, 31, 0, 31), (0, 31, 0, 31, 31, 0, 31, 0),
        (2, 31, 0, 3, 2, 0, 31, 4), (3, 31, 0, 3, 2, 0, 31, 4), (0, 0, 0, 0, 1, 3, 7, 15),
    ],
}


def inputs(case):
    lines, seen = [], set()
    for samples in WORDS[case.name]:
        word = shift = 0
        for value, width in zip(samples, case.inputs.values(), strict=True):
            if not 0 <= value < 1 << width:
                raise ValueError(f"{case.name} input out of range")
            word |= value << shift
            shift += width
        if word in seen:
            raise ValueError(f"{case.name} repeated input")
        seen.add(word)
        lines.append(f"{word:x} {case.expected(word):x}\n")
    return {"region.sv": case.rtl(), "train.hex": "".join(lines[:6]), "holdout.hex": "".join(lines[6:])}


def hashes():
    return {case.name: {name: sha256(body.encode()).hexdigest()
                        for name, body in inputs(case).items()} for case in regions()}
