"""Compare pulse timing across the same dot4 graph at fixed fanout."""
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT / "wave-eda"), str(ROOT / "wave-array/surfing")]
import graph
from surfing import model, operating

GRAPH = graph.build("dot4")
NODES = GRAPH["nodes"]
OUTPUTS = GRAPH["outputs"]
INPUTS = GRAPH["inputs"]
LEVELS = [INPUTS] + [[n["id"] for n in NODES if n["level"] == d]
                     for d in range(1, GRAPH["depth"] + 1)]
SIZE = len(INPUTS) + len(NODES)
TT = operating.PHYSICAL / "fitted/tt.json"
CELLS = json.loads(TT.read_bytes())
TABLE, LOADS = model.validate(GRAPH, CELLS)
IO = json.loads(operating.BOUNDARY.read_bytes())["envelope"]["tt"]
CHAIN = operating.measured("repair", "tt")[1]
PERIOD = CHAIN["period_ps"]
TAPS = np.array(CHAIN["leaves"][-1]["rise_ps"][:len(LEVELS)]) - CHAIN["root_ps"][-1]
TX = TAPS[0] + IO["tx_delay_ps"]
CUT = 8
OFFSETS = (-35, 0, 35)


@dataclass(frozen=True)
class Design:
    name: str
    fast: frozenset[int]
    cut: int = 0
    cycles: float = 1.5
    relaunch_shift: float = 0
    taps: tuple = tuple(TAPS)


def select(name, test, **kw):
    return Design(name, frozenset(g["id"] for g in NODES if test(g)), **kw)


def cases():
    # Control for the number of assisted gates on each timing level.
    rng = Random(471)
    shuffled = set()
    for ids in LEVELS[1:]:
        count = sum(NODES[n-len(INPUTS)]["op"] != "sbuf" for n in ids)
        shuffled.update(rng.sample(ids, count))
    return [
        select("grounded", lambda g: False),
        select("full", lambda g: True),
        select("even", lambda g: g["level"] % 2 == 0),
        select("odd", lambda g: g["level"] % 2 == 1),
        select("arithmetic", lambda g: g["op"] != "sbuf"),
        select("shuffled", lambda g: g["id"] in shuffled),
        select("fanout2", lambda g: LOADS[g["id"]] == 2),
        select("reduction", lambda g: g["op"] != "sbuf" and g["level"] > 2),
        select("buffers", lambda g: g["op"] == "sbuf"),
        select("majority", lambda g: g["op"] == "smaj"),
        select("majority_inputs", lambda g: g["id"] in MAJORITY_INPUTS),
        select("register", lambda g: False, cut=CUT),
        select("hybrid", lambda g: True, cut=CUT),
        select("hybrid_sparse", lambda g: g["op"] != "sbuf", cut=CUT),
        select("hybrid_2t", lambda g: True, cut=CUT, cycles=2),
    ]


MAJORITY_INPUTS = {pin for g in NODES if g["op"] == "smaj" for pin in g["args"]}


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def curve(op, load):
    """Index fitted responses by the binary word in pin order."""
    arity = model.ARITY[op]
    rows = [TABLE[op, format(i, f"0{arity}b"), load] for i in range(1 << arity)]
    fields = ("unassisted_ps", "unassisted_width_ps", "phase_ps", "delay_ps", "width_ps",
              "delay_per_ps", "width_per_ps", "min_overlap_ps", "recovery_ps", "width_range")
    if op == "sbuf":
        rows = [dict(row, delay_per_ps=[0], width_per_ps=[0]) for row in rows]
    return {key: np.array([r[key] for r in rows]) for key in fields}


CURVES = {k: curve(*k) for k in {(g["op"], max(1, LOADS[g["id"]])) for g in NODES}}
if {r["skew_limit_ps"] for r in TABLE.values() if "skew_limit_ps" in r} != {40}:
    raise ValueError("Expected a common 40 ps skew limit at TT")


def response(curves, pattern, phase, fast, leads):
    delay = curves["unassisted_ps"][pattern]
    width = curves["unassisted_width_ps"][pattern]
    outside = np.zeros_like(pattern, dtype=bool)
    if fast:
        for code, points in enumerate(curves["phase_ps"]):
            use = pattern == code
            if not use.any():
                continue
            x = phase[use]
            outside[use] = (x < points[0]) | (x > points[-1])
            d = curves["unassisted_ps"][code]
            w = curves["unassisted_width_ps"][code]
            delay[use] = np.interp(x, points, curves["delay_ps"][code], d, d)
            width[use] = np.interp(x, points, curves["width_ps"][code], w, w)
    for pin, lead in enumerate(leads):
        advance = np.minimum(lead, 40)
        delay += advance * curves["delay_per_ps"][pattern, pin]
        width += advance * curves["width_per_ps"][pattern, pin]
    if np.any(delay <= 0) or np.any(width <= 0):
        raise ValueError("Nonpositive pulse response")
    return delay, width, outside


def enable(op, bits, arrivals):
    """Choose the first two agreeing majority inputs, breaking ties by pin."""
    if op == "smaj":
        out = bits.sum(axis=0) >= 2
        agree = bits == out
        latest = np.argmax(np.where(agree, arrivals, -np.inf)[::-1], axis=0)
        # Only a unanimous vote has an unused agreeing pin.
        active = agree & ~((agree.sum(axis=0) == 3) &
                           (np.arange(3)[:, None] == 2 - latest))
    else:
        out = bits.all(axis=0) if op == "sand" else bits.sum(axis=0) % 2
        active = np.ones_like(bits, dtype=bool)
    return out, active


class Replay:
    """Track modeled pulses even after failed guards, preserving the offending words."""

    def __init__(self, words, design, offset):
        self.words = words
        self.design = design
        self.offset = offset
        self.count = len(words)
        self.rise = np.empty((SIZE, self.count))
        self.width = np.empty_like(self.rise)
        self.bit = np.empty_like(self.rise, dtype=np.uint8)
        self.bad = np.zeros_like(self.rise, dtype=bool)
        self.outside = np.zeros_like(self.bad)
        self.clipped = np.zeros_like(self.bad)
        self.phase = np.full_like(self.rise, np.nan)
        self.margin = np.full_like(self.rise, np.nan)
        self.guard_counts = Counter()
        self.guard_words = {}
        self.limits = {}
        self.captures = {}
        self.bit[INPUTS] = (np.asarray(words, np.uint32) >> np.arange(32)[:, None]) & 1
        self.rise[INPUTS] = TX + offset
        self.width[INPUTS] = IO["tx_width_ps"]
        for gate in NODES:
            self.gate(gate)
        self.capture(OUTPUTS, 2*design.cycles if design.cut else 2)
        value = (self.bit[OUTPUTS].T @ (1 << np.arange(10))).tolist()
        self.settled_mismatches = sum(v != graph.reference("dot4", int(w))
                                      for v, w in zip(value, words, strict=True))
        if self.settled_mismatches:
            raise ValueError("Incorrect settled sum")

    def mark(self, key, node, failed, start):
        self.bad[node, start:] |= failed
        self.guard_counts[key] += int(failed.sum())
        if key not in self.guard_words:
            self.guard_words[key] = np.zeros(self.count, dtype=bool)
        self.guard_words[key][start:] |= failed

    def check(self, key, node, margins, start=0, strict=False):
        failed = margins <= 0 if strict else margins < 0
        self.mark(key, node, failed, start)
        i = int(np.argmin(margins))
        worst = float(margins[i])
        if key not in self.limits or worst < self.limits[key]["margin_ps"]:
            self.limits[key] = dict(node=node, launch=start+i, margin_ps=worst)

    def gate(self, g):
        node, op, level, pins = g["id"], g["op"], g["level"], g["args"]
        bits = self.bit[pins]
        pattern = (1 << np.arange(len(pins)-1, -1, -1)) @ bits
        curve = CURVES[op, max(1, LOADS[node])]
        if self.design.cut and level > self.design.cut:
            epoch = self.design.cycles * PERIOD
            tap = self.design.taps[level-self.design.cut] + epoch + self.design.relaunch_shift
        else:
            epoch = 0
            tap = self.design.taps[level]
        if self.design.cut and level == self.design.cut + 1:
            if epoch not in self.captures:
                self.capture(LEVELS[level-1], self.design.cycles)
            rises = np.full_like(self.rise[pins], epoch + TX + self.design.relaunch_shift)
            widths = np.full_like(rises, IO["tx_width_ps"])
        else:
            rises = self.rise[pins]
            widths = self.width[pins]
        falls = rises + widths
        self.bit[node], active = enable(op, bits, rises)
        trigger = np.max(np.where(active, rises, -np.inf), axis=0)
        overlap = np.min(np.where(active, falls, np.inf), axis=0) - trigger
        leads = np.where(active, trigger - rises, 0)
        fast = node in self.design.fast
        phase = trigger - tap
        if fast:
            self.phase[node] = phase
            self.check("phase", node, PERIOD / 2 - abs(phase), strict=True)
        delay, width, self.outside[node] = response(curve, pattern, phase, fast, leads)
        self.clipped[node] = np.any(leads > 40, axis=0)
        self.rise[node] = trigger + delay
        self.width[node] = width
        self.margin[node] = overlap - curve["min_overlap_ps"][pattern]
        self.check("overlap", node, self.margin[node])
        lo, hi = curve["width_range"][pattern].T
        self.check("input_width", node, np.minimum(widths.min(axis=0)-lo, hi-widths.max(axis=0)))
        if self.count > 1:
            self.check("separation", node, PERIOD + rises[:, 1:].min(axis=0) - falls[:, :-1].max(axis=0), 1)
            self.check("recovery", node, PERIOD + np.diff(trigger) - curve["recovery_ps"][pattern[:-1]], 1)
            self.check("output_gap", node, PERIOD + np.diff(self.rise[node]) - width[:-1], 1, strict=True)

    def capture(self, pins, cycles):
        """Check all pulse inputs at an ideal sample after the modeled RX latch."""
        sample = PERIOD * cycles
        earliest = self.rise[pins].max() + IO["max_settle_ps"]
        latest = self.rise[pins, 1:].min() + PERIOD + IO["min_contamination_ps"]
        self.captures[sample] = dict(earliest_ps=float(earliest), latest_ps=float(latest),
                                     slack_ps=float(min(sample-earliest, latest-sample)))
        for node in pins:
            rise, width = self.rise[node], self.width[node]
            self.check("rx_width", node, width - IO["min_width_ps"])
            self.check("rx_gap", node, PERIOD + np.diff(rise) - width[:-1] - IO["min_gap_ps"], 1)
            self.check("setup", node, sample - rise - IO["max_settle_ps"])
            self.check("hold", node, PERIOD + rise[1:] + IO["min_contamination_ps"] - sample, 1)
            settled = rise + IO["max_settle_ps"] + PERIOD*np.arange(self.count)
            order = np.argsort(settled, kind="stable")
            found = np.searchsorted(settled[order], sample + PERIOD*np.arange(self.count), side="right")
            ids = np.where(found, order[found-1], -1)
            wrong = ids != np.arange(self.count)
            self.mark("launch_index", node, wrong, 0)

    def witness(self, node, i):
        g = NODES[node-len(INPUTS)]
        pins = g["args"]
        rises, widths = self.rise[pins, i], self.width[pins, i]
        if self.design.cut and g["level"] == self.design.cut + 1:
            rises = np.full_like(rises, self.design.cycles*PERIOD+TX+self.design.relaunch_shift)
            widths = np.full_like(widths, IO["tx_width_ps"])
        bits = self.bit[pins, i]
        _, active = enable(g["op"], bits[:, None], rises[:, None])
        active = active[:, 0]
        start = rises[active].max()
        end = (rises + widths)[active].min()
        return dict(node=node, level=g["level"], op=g["op"], launch=i,
                    word=f"{self.words[i]:08x}", pins=pins, pattern="".join(map(str, bits)),
                    enabled=[p for p, yes in zip(pins, active) if yes],
                    rises_ps=rises.tolist(), widths_ps=widths.tolist(),
                    skew_ps=float(np.ptp(rises[active])), overlap_ps=float(end-start),
                    margin_ps=float(self.margin[node, i]))
