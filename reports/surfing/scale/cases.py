"""Generate registered regions with independently computed packed answers."""

from dataclasses import dataclass
from hashlib import sha256
import json
from random import Random
from typing import Callable

WIDTHS = (4, 8, 16, 32, 64)
SEED = 1031


@dataclass(frozen=True)
class Region:
    name: str
    inputs: dict[str, int]
    outputs: dict[str, int]
    equations: tuple[str, ...]
    reference: Callable[..., tuple[int, ...]]

    @property
    def top(self):
        return self.name + "_wave"

    @property
    def widths(self):
        return sum(self.inputs.values()), sum(self.outputs.values())

    def rtl(self):
        def port(name, width):
            return (f"[{width-1}:0] " if width > 1 else "") + name

        ports = ["input logic clk"]
        ports.extend("input logic " + port(k, w) for k, w in self.inputs.items())
        ports.extend("output logic " + port(k, w) for k, w in self.outputs.items())
        lines = [f"module {self.top} (", "    " + ",\n    ".join(ports), ");"]
        lines.extend(f"    logic {port(k, w)}_q;" for k, w in self.inputs.items())
        lines.extend(["", "    always_ff @(posedge clk) begin"])
        lines.extend(f"        {k}_q <= {k};" for k in self.inputs)
        lines.extend(f"        {k} <= {expr};"
                     for k, expr in zip(self.outputs, self.equations, strict=True))
        return "\n".join([*lines, "    end", "endmodule", ""])

    def expected(self, word):
        """Pack the first declared port into the low bits of each bank."""
        fields = []
        for width in self.inputs.values():
            fields.append(word & ((1 << width) - 1))
            word >>= width
        if word:
            raise ValueError("input outside launch bank")
        result = shift = 0
        for value, width in zip(self.reference(*fields), self.outputs.values(), strict=True):
            if not 0 <= value < 1 << width:
                raise ValueError("answer outside capture bank")
            result |= value << shift
            shift += width
        return result

    def burst(self):
        """Include zero, full scale and transitions on every result bit."""
        ni, no = self.widths
        rng = Random(SEED)
        full = (1 << ni) - 1
        words = [0, full]
        pending = ((1 << no) - 1) ^ (self.expected(0) ^ self.expected(full))
        for _ in range(1024):
            if not pending:
                break
            word = rng.getrandbits(ni)
            changed = pending & (self.expected(word) ^ self.expected(0))
            if changed:
                words.append(word)
                pending ^= changed
        if pending:
            raise ValueError(f"{self.name} uncovered output mask {pending:x}")
        while len(words) < 6:
            words.append(rng.getrandbits(ni))
        return "".join(f"{word:x} {self.expected(word):x}\n" for word in words)

    def files(self, *, vectors=True):
        manifest = dict(top=self.top, clock="clk", launch=list(self.inputs),
                        capture=list(self.outputs))
        files = {"region.json": json.dumps(manifest, indent=2) + "\n", "region.sv": self.rtl()}
        if vectors:
            files["train.hex"] = self.burst()
        return files


def suite():
    for w in WIDTHS:
        yield Region(f"adc{w}", dict(a=w, b=w, cin=1), dict(y=w+1),
                     ("a_q + b_q + cin_q",), lambda a, b, c: (a+b+c,))
    for w in WIDTHS:
        yield Region(f"mask{w}", dict(a=w, b=w, mask=w), dict(y=w),
                     ("a_q ^ (b_q & mask_q)",), lambda a, b, m: (a ^ (b & m),))
    for a, b in ((3, 5), (5, 7)):
        yield Region(f"mul{a}x{b}", dict(a=a, b=b), dict(p=a+b),
                     ("a_q * b_q",), lambda x, y: (x*y,))
    yield Region("split", dict(a=9, b=5, c=13), dict(total=10, odd=1),
                 ("a_q + b_q", "^c_q"), lambda a, b, c: (a+b, c.bit_count() & 1))
    yield Region("broadcast31", dict(bits=31, flip=1), dict(y=31, odd=1),
                 ("bits_q ^ {31{flip_q}}", "^bits_q"),
                 lambda x, f: (x ^ (f*((1 << 31)-1)), x.bit_count() & 1))


def freeze(cases, *, vectors=True):
    """Bind the suite to exact source, manifest and optional stimulus bytes."""
    return {case.name: {path: sha256(body.encode()).hexdigest()
                        for path, body in case.files(vectors=vectors).items()}
            for case in cases}
