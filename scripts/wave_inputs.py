"""Prepare the custom gate bench from a registered SystemVerilog block."""

from graphlib import TopologicalSorter
import json
from pathlib import Path
from random import Random
import subprocess
import sys
import tempfile

WORKSPACE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(WORKSPACE / "wave-eda"))
sys.path.insert(0, str(WORKSPACE / "wave-physical"))
from frontend import check_wave, infer_region
from gate import custom as adapter


def _wave_top(rtl):
    """Select the wave root even when the source also defines a pipeline."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "hierarchy.json"
        subprocess.run(["yosys", "-q", "-f", "verilog -sv -noautowire",
                        "-p", "setattr -mod -unset top; hierarchy; proc",
                        "-o", path, rtl.absolute()], check=True)
        modules = json.loads(path.read_text())["modules"]
    children = {cell["type"] for module in modules.values() for cell in module["cells"].values()}
    # Parameter overrides instantiate a specialization of the original module.
    for name in children & modules.keys():
        if name.startswith("$paramod"):
            children.add(modules[name]["attributes"].get("hdlname", name))
    roots = sorted(name for name in modules.keys() - children if name.endswith("_wave"))
    if not roots:
        raise ValueError("expected a top module ending in _wave")
    if len(roots) > 1:
        raise ValueError(f"ambiguous wave tops ({', '.join(roots)}). Select one with --top NAME")
    return roots[0]


def _launches(width, seed):
    mask = (1 << width) - 1
    alternating = mask // 3
    low = (1 << (width // 2)) - 1
    words = [0, mask, 0, mask, alternating, mask ^ alternating, low, mask ^ low]
    for bit in range(width):
        words.extend((1 << bit, mask ^ (1 << bit)))
    if width <= 13:
        words.extend(range(1 << width))
    rng = Random(seed)
    words.extend(rng.getrandbits(width) for _ in range(adapter.WORDS - 4 - len(words)))
    return words


GATES = {
    "$_NOT_": lambda a: ~a,
    "$_AND_": lambda a, b: a & b,
    "$_NAND_": lambda a, b: ~(a & b),
    "$_ANDNOT_": lambda a, b: a & ~b,
    "$_OR_": lambda a, b: a | b,
    "$_NOR_": lambda a, b: ~(a | b),
    "$_ORNOT_": lambda a, b: a | ~b,
    "$_XOR_": lambda a, b: a ^ b,
    "$_XNOR_": lambda a, b: ~(a ^ b),
    "$_MUX_": lambda a, b, s: (a & ~s) | (b & s),
    "$_NMUX_": lambda a, b, s: ~((a & ~s) | (b & s)),
}


def _answers(module, report, spec, words):
    """Evaluate the checked Yosys cones with one bit per launch on each wire."""
    cells = module["cells"]

    def pin(path):
        instance, port = path.rsplit("/", 1)
        return cells[instance]["connections"][port][0]

    mask = (1 << len(words)) - 1
    values = {"0": 0, "1": mask}
    # The checker visits launch flops in cone order. Pack them in port order.
    for bit, name in enumerate(adapter.bits(spec["launch"])):
        wire = pin(report["launch"][name])
        values[wire] = int("".join("1" if word & (1 << bit) else "0" for word in words), 2)

    gates = {}
    for path in report["internal"]:
        cell = cells[path.rsplit("/", 1)[0]]
        pins = cell["connections"]
        gates[pin(path)] = cell["type"], [pins[p][0] for p in "ABS" if p in pins]
    for wire in TopologicalSorter({y: args for y, (_, args) in gates.items()}).static_order():
        if wire in gates:
            kind, args = gates[wire]
            values[wire] = GATES[kind](*(values[k] for k in args)) & mask

    # Read the capture D pins. The bench handles the physical capture latency.
    outputs = [values[pin(report["capture"][name]["pin"])] for name in adapter.bits(spec["capture"])]
    planes = [f"{value:0{len(words)}b}" for value in reversed(outputs)]
    return [int("".join(bits), 2) for bits in zip(*planes, strict=True)]


def prepare_inputs(rtl: Path, out: Path, *, top: str | None = None, seed: int = 1) -> tuple[Path, Path]:
    """Write a checked manifest and 10,000 input/answer pairs in a fresh directory."""
    rtl, out = Path(rtl), Path(out)
    if top is None:
        top = _wave_top(rtl)
    if not top.endswith("_wave"):
        raise ValueError("expected a top module ending in _wave")
    design = infer_region.infer_manifest([rtl], top=top)
    module = check_wave.elaborate(top, [rtl])
    report = check_wave.check(module, design)
    ports = module["ports"]
    spec = {bank: [(name, len(ports[name]["bits"])) for name in design[bank]]
            for bank in ("launch", "capture")}
    n, m = adapter.widths(spec)
    words = _launches(n, seed)
    answers = _answers(module, report, spec, words)
    # The bench repeats the first four launches after recalibration. Pick a
    # contrasting pair even for functions such as popcount(a ^ b).
    other = max(range(len(answers)), key=lambda i: (answers[i] ^ answers[0]).bit_count())
    words = [words[0], words[other]] * 2 + words
    answers = [answers[0], answers[other]] * 2 + answers

    manifest, vectors = out / "manifest.json", out / "vectors.txt"
    if any(path.exists() or path.is_symlink() for path in (manifest, vectors)):
        raise FileExistsError(f"existing manifest or vectors in {out}")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as directory:
        pending = Path(directory)
        source, rows = pending / manifest.name, pending / vectors.name
        source.write_text(json.dumps(design, indent=2) + "\n")
        with rows.open("w") as stream:
            for bank, fields in spec.items():
                print(bank, *(f"{name}:{width}" for name, width in fields), file=stream)
            for word, answer in zip(words, answers, strict=True):
                print(f"{word:0{(n+3)//4}x} {answer:0{(m+3)//4}x}", file=stream)
        adapter.validate_inputs([rtl], source, rows)
        source.rename(manifest)
        rows.rename(vectors)
    return manifest, vectors
