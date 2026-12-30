"""Independent input bursts for the manifest-free comparison."""

from hashlib import sha256
from random import Random

if __package__:
    from .cases import Region
else:
    from cases import Region


def hazard(a, b, ex, mem, valid, load_ex, shift_ex, shift_id, shift_mem):
    sources = {a, b} - {0}
    reads = int(ex in sources) + 2*int(mem in sources)
    pending = set()
    if load_ex or shift_ex:
        pending.add(ex)
    if shift_mem:
        pending.add(mem)
    blocked = bool(sources & pending) or (shift_ex and not shift_id)
    return int(valid and blocked), reads


def regions():
    # The RV32 core computes reads_ex, reads_mem and stall in decode.
    hit = "((ex_q != 0) && (ex_q == a_q || ex_q == b_q))"
    older = "((mem_q != 0) && (mem_q == a_q || mem_q == b_q))"
    stall = (f"valid_q && ((load_ex_q && {hit}) || (shift_ex_q && (!shift_id_q || {hit}))"
             f" || (shift_mem_q && {older}))")
    yield Region("interlock", dict(a=5, b=5, ex=5, mem=5, valid=1, load_ex=1, shift_ex=1,
                                   shift_id=1, shift_mem=1), dict(stall=1, reads=2),
                 (stall, "{" + older + ", " + hit + "}"), hazard)
    yield Region("gain", dict(sample=4, gain=3, bias=5), dict(out=8),
                 ("sample_q * gain_q + bias_q",), lambda x, g, b: (x*g+b,))
    yield Region("distance", dict(a=5, b=5), dict(magnitude=5, negative=1),
                 ("a_q < b_q ? b_q - a_q : a_q - b_q", "a_q < b_q"),
                 lambda a, b: (abs(a-b), int(a < b)))
    yield Region("rotate", dict(data=8, amount=3), dict(result=8),
                 ("{data_q, data_q} >> amount_q",),
                 lambda x, n: ((x >> n) | ((x & ((1 << n)-1)) << (8-n)),))
    yield Region("blend", dict(x=6, y=5, z=4), dict(out=8),
                 ("x_q + (y_q << 1) + (z_q << 2)",), lambda x, y, z: (x+2*y+4*z,))


def burst(case, seed, exclude=()):
    """Pick six distinct inputs, preferring new changes on untested output bits."""
    ni, no = case.widths
    rng = Random(seed)
    pool = dict.fromkeys([0, (1 << ni)-1, *(rng.getrandbits(ni) for _ in range(2048))])
    choices = {w: case.expected(w) for w in pool if w not in exclude}
    pending = (1 << no) - 1
    words = [next(iter(choices))]
    first = choices.pop(words[0])
    while len(words) < 6:
        word = max(choices, key=lambda w: ((choices[w] ^ first) & pending).bit_count())
        pending &= ~(choices.pop(word) ^ first)
        words.append(word)
    if pending:
        raise ValueError(f"{case.name} uncovered output mask {pending:x}")
    return words


def inputs(case):
    train = burst(case, 271)
    held = burst(case, 272, train)

    def encode(words):
        return "".join(f"{w:x} {case.expected(w):x}\n" for w in words)

    return {"region.sv": case.rtl(), "train.hex": encode(train), "holdout.hex": encode(held)}


def hashes():
    return {case.name: {name: sha256(body.encode()).hexdigest()
                        for name, body in inputs(case).items()} for case in regions()}
