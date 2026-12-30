#!/usr/bin/env python3
"""Copy and verify a compiler for repeated runs, keeping physical locks on the host."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = Path("wave-physical/build")
LOCKS = ("route.lock", "surfing/spice.lock")
CACHES = ("surfing/models", "surfing/reference/cache", "surfing/assembly/hd")
LAYOUT_TOOLS = ("surfing/layout/tools", "surfing/layout/pdk")

# Copy the compiler packages, model inputs and public examples. User RTL,
# transient directories and the held-out input for a new design stay outside.
SOURCES = {
    "wave-lab": (
        "scripts/surf_block.py", "scripts/surf_run.py", "scripts/surf_sampling.py",
        "scripts/surf_snapshot.py", "scripts/surf_explore.py",
        "reports/surfing/training/**/*.py", "reports/surfing/scale/*.py",
        "examples/surf_block/train.hex", "examples/surf_block/holdout.hex", "examples/surf_block/mix24.sv"),
    "wave-array": ("rtl/*.sv", "surfing/*.py"),
    "wave-rv32": ("surfing/exec/operation.json", "surfing/exec/operation.sv"),
    "wave-eda": (
        "frontend/*.py", "frontend/*.json", "surfing/**/*.py", "surfing/lower/*.json",
        "surfing/lower/*.sv", "surfing/energy/probes.json", "surfing/energy/weak_probes.json",
        "surfing/transfer/compiled/fitted.json"),
    "wave-physical/surfing": (
        "**/*.py", "**/*.cpp", "**/*.tcl", "**/*.spice", "**/*.lef", "**/*.sha256",
        "autocell/narrow.json", "autocell/tight.json", "cell_shrink/folded.json", "boost_power/weak.json",
        "area/hd.json",
        "compile/evidence/*_wave_??.json", "compile_io/clock_limits.json", "sync/limits.json",
        "registered_pvt/tables.json", "compact/constraints.json", "assembly/bank_sites.json", "layout/setup.sh",
        "compile_rc/sharing.json", "pre_rc/inset.json", "pre_rc/guide_inset.json"),
}


def inventory(root):
    names = set()
    for base, patterns in SOURCES.items():
        for pattern in patterns:
            found = {p.relative_to(root) for p in (root / base).glob(pattern)
                     if not p.name.startswith("test_")}
            if not found:
                raise ValueError(f"missing compiler input {base}/{pattern}")
            names.update(found)
    return sorted(names)


def fingerprint(root, names):
    hashes = {}
    for name in names:
        file = root / name
        if not file.is_file() or file.is_symlink():
            raise ValueError(f"expected a regular source file at {file}")
        hashes[str(name)] = sha256(file.read_bytes()).hexdigest()
    return hashes


def create(root, out):
    names = inventory(root)
    if any(out.is_relative_to(root / name.parent) for name in names):
        raise ValueError("put snapshots outside the compiler packages, for example under wave-lab/build")
    expected = fingerprint(root, names)
    out.mkdir(parents=True)
    for name in names:
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((root / name).read_bytes())
        target.chmod(0o444)
    for name in (*LOCKS, *CACHES, *LAYOUT_TOOLS):
        shared = root / BUILD / name
        if name in LAYOUT_TOOLS and not shared.is_dir():
            continue
        shared.parent.mkdir(parents=True, exist_ok=True)
        if name in LOCKS:
            shared.open("a").close()
        else:
            shared.mkdir(exist_ok=True)
        link = out / BUILD / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(shared, target_is_directory=name not in LOCKS)
    (out / "wave-lab/build").mkdir()
    if fingerprint(root, inventory(root)) != expected:
        raise ValueError("source changed while copying, retry in a new directory")
    manifest = out / "snapshot.json"
    manifest.write_text(json.dumps(expected, sort_keys=True, indent=2) + "\n")
    manifest.chmod(0o444)
    return check(root, out)


def check(root, out, expect=None):
    raw = (out / "snapshot.json").read_bytes()
    key = sha256(raw).hexdigest()
    if expect is not None and expect != key:
        raise ValueError("unexpected snapshot manifest hash")
    expected = json.loads(raw)
    names = set()
    for repo in {Path(path).parts[0] for path in SOURCES}:
        directory = out / repo
        if directory.is_symlink() or (directory / "build").is_symlink():
            raise ValueError(f"expected private source and build directories under {directory}")
        for folder in directory.iterdir():
            if folder.name == "build":
                continue
            for p in (folder, *folder.rglob("*")):
                if p.is_symlink():
                    raise ValueError(f"unexpected source link {p}")
                if p.is_file():
                    names.add(p.relative_to(out))
    measured = fingerprint(out, sorted(names))
    for name in sorted(set(expected) | set(measured)):
        if expected.get(name) != measured.get(name):
            raise ValueError(f"missing, changed or unexpected snapshot file {name}")
    for name in (*LOCKS, *CACHES, *LAYOUT_TOOLS):
        link = out / BUILD / name
        if name in LAYOUT_TOOLS and not link.exists() and not (root / BUILD / name).is_dir():
            continue
        if not link.is_symlink() or not link.samefile(root / BUILD / name):
            raise ValueError(f"incorrect shared lock, cache or layout tool {name}")
    return key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "check"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--expect", help="require a saved SHA-256 on check")
    args = parser.parse_args()
    out = args.directory.resolve()
    if args.expect and args.action != "check":
        parser.error("use --expect with check")
    try:
        key = create(ROOT, out) if args.action == "create" else check(ROOT, out, args.expect)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(f"Snapshot SHA-256 {key}")
    print(f"Driver {out / 'wave-lab/scripts/surf_block.py'}")


if __name__ == "__main__":
    main()
