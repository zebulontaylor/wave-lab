"""Train a delayed sampler on a known burst. No corner label or analog data."""

from math import ceil

STEPS = 64
PHASES = range(160, 225)


def answer(word):
    def lane(i):
        return (word >> (4*i)) & 15
    return sum(sum(lane(4*r+i)*lane(8+4*c+i) for i in range(4)) << (10*(2*r+c))
               for r in range(2) for c in range(2))


def uncertainty(delay):
    return 5+ceil(delay/1000)


def train_words(period_ps, expected, observations, *, width, later=True, divisions=STEPS, phases=PHASES):
    """Return a delay in 1/64 periods or None to inhibit.

    Supply the scanned phase range in 1/64-period units. The default
    covers 2.5 to 3.5 periods. Sample at 1/divisions steps and include
    both endpoints. Each observation has one unsigned width-bit value
    per launch. A clipped suffix cannot substitute for a mismatch.
    """
    if (type(period_ps) is not int or period_ps <= 0
            or type(width) is not int or width < 1 or type(later) is not bool
            or not isinstance(expected, (tuple, list)) or not expected
            or not isinstance(observations, (tuple, list))
            or any(type(x) is not int or x < 0 or x.bit_length() > width for x in expected)
            or type(divisions) is not int or divisions not in (16,32,64)
            or not isinstance(phases, range) or phases.step != 1
            or not phases or phases.start < 0
            or (len(phases)-1) % (STEPS//divisions)
            or len(observations) != len(phases[::STEPS//divisions])):
        return None
    expected = list(expected)
    # Reject a training sequence that never toggles one or more outputs.
    transitions = 0
    for a, b in zip(expected, expected[1:]):
        transitions |= a ^ b
    if transitions.bit_count() != width:
        return None
    valid = []
    stride = STEPS//divisions
    for index, observed in enumerate(observations):
        if observed is None:
            if any(q is not None for q in observations[index:]):
                return None
            break
        if (not isinstance(observed, (list,tuple)) or len(observed) != len(expected)
                or any(type(x) is not int or x < 0 or x.bit_length() > width for x in observed)):
            return None
        if list(observed) == expected:
            valid.append(index)
    else:
        index = len(observations)
    if (not valid or valid[0] == 0 or valid[-1]+1 >= index or
            valid[-1]-valid[0]+1 != len(valid)):
        return None
    mid = (valid[0]+valid[-1])//2 + int(later)
    step = period_ps/divisions
    latest = phases.start*period_ps/STEPS+valid[-1]*step
    guard = 20 + 2*uncertainty(latest) + step
    if min(mid-valid[0], valid[-1]-mid)*step < guard:
        return None
    return phases.start + mid*stride


def select_words(period_ps, expected, observations, qualified, *, width, divisions=STEPS, phases=PHASES):
    """Require an independently qualified (period, code) for this hardware."""
    if not isinstance(qualified, (set, frozenset)):
        return None
    code = train_words(period_ps, expected, observations, width=width, divisions=divisions, phases=phases)
    # A clipped sweep may provide a diagnostic midpoint but cannot authorize use.
    if code is None or None in observations or (period_ps,code) not in qualified:
        return None
    return code

def answers(inputs, width):
    """Pack the folded dot or 2×2 tile answers from unsigned nibble products."""
    if width not in (10,40) or not isinstance(inputs,(list,tuple)):
        return None
    bits = 32 if width == 10 else 64
    if any(type(x) is not int or not 0 <= x < 1<<bits for x in inputs):
        return None
    if width == 10:
        return [sum(((x >> (4*i)) & 15)*((x >> (16+4*i)) & 15) for i in range(4))
                for x in inputs]
    return [answer(x) for x in inputs]


def train(period_ps, inputs, observations, *, width=40, later=False, divisions=STEPS):
    return train_words(period_ps, answers(inputs,width), observations, width=width,
                       later=later, divisions=divisions)


def select(period_ps, inputs, observations, qualified, *, width=40):
    return select_words(period_ps, answers(inputs,width), observations, qualified, width=width)
