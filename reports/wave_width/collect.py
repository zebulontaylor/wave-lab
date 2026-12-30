"""Bundle the original dot SDF and the two binary-dot CAE runs for replay."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
FORK = HERE.parent / "dispersion/fork_circuit"


def checked(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"hash mismatch for {path}")
    return raw.decode()


def sdf(folder, tag):
    manifest = json.loads((folder / "manifest.json").read_text())
    return checked(folder / f"{tag}.sdf", manifest["annotation"][tag]["sdf_sha256"])


def original(folder):
    """The SPEF date changes when the same layout is extracted again."""
    with gzip.open(FORK / "circuit_inputs.json.gz") as f:
        reference = json.load(f)
    gate = folder / "gate"
    manifest = json.loads((gate / "manifest.json").read_text())
    route = folder / "trial/route/dot4csa_wave"
    for name in ("routed.v", "routed.spef"):
        actual = checked(route / name, manifest["source_sha256"][name])
        if re.sub(r"^\*DATE .*", "", actual, flags=re.M) != re.sub(
                r"^\*DATE .*", "", reference[name], flags=re.M):
            raise ValueError(f"different physical input for {name}")
    return dict(manifest=manifest, sdf={"tt": sdf(gate, "tt")})


def gate_run(folder, tags):
    manifest = json.loads((folder / "manifest.json").read_text())
    vectors = checked(folder / "vectors.hex", manifest["sha256"]["vectors.hex"])
    checks = json.loads((folder / "pin_checks.json").read_text())
    results = {}
    for tag in tags:
        point = manifest["integrated"]["cases"][tag]
        prefix = f"{tag}_{point['period_ps']}"
        case = checks[prefix]
        stop = None
        if not case["passed"]:
            log = (folder / f"{prefix}.log").read_text()
            stop = int(re.search(r"\$finish at simulation time\s+(\d+)", log)[1])
        hashes = [sha256((folder / f"{prefix}_bit{b}_events.log").read_bytes()).hexdigest()
                  for b in range(len(manifest["captures"]))]
        results[tag] = dict(stop_fs=stop, bad=case["first_bad_launch"], log_sha256=hashes)
    return dict(run=folder.name, manifest=manifest, vectors=vectors,
                sdf={tag: sdf(folder, tag) for tag in tags}, vcs=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("original", "stopped", "retuned", "out"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    data = dict(csa=original(args.original), stopped=gate_run(args.stopped, ["ss"]),
                retuned=gate_run(args.retuned, ["ff", "tt", "ss"]))
    data["vectors"] = data["retuned"].pop("vectors")
    if data["stopped"].pop("vectors") != data["vectors"]:
        raise ValueError("binary-dot vectors changed")
    args.out.write_bytes(gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0))
