"""Stage the routed dot product's SKY130 HD cells and control variants."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[2] / "build/dispersion-fork-cells"
CACHE = BUILD / "cache"
sys.path.insert(0, str(HERE.parents[3] / "wave-physical"))
from surfing.reference import hd


def inventory():
    """Read the PDK hashes and the measured pins and gate sizes."""
    geometry = json.loads((HERE / "cell_geometry.json").read_text())
    hashes = {}
    for line in (HERE / "cell_model.sha256").read_text().splitlines():
        digest, name = line.split()
        if name in hashes or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(f"invalid SHA-256 record for {name}")
        hashes[name] = digest
    expected = {hd.PREFIX + name + suffix for name in geometry for suffix in (".spice", ".gds")}
    if hashes.keys() != expected:
        raise ValueError("cell hashes and geometry cover different models")
    return geometry, hashes


def fingers(entry, polarity):
    """Index GDS finger counts by (width, length) in nanometres."""
    return {(w, length): count for w, length, count in entry[polarity]}


def store(path, data, digest):
    """Publish a complete verified file even when two decks stage together."""
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"unexpected SKY130 source for {path.name}")
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(path)


def source(name, digest):
    """Reuse verified inputs, downloading only missing files into the lab cache."""
    path = CACHE / name
    if path.is_file():
        if hd.digest(path) != digest:
            raise ValueError(f"unexpected SKY130 source for {name}")
        return path
    if (hd.CACHE / name).is_file():
        data = (hd.CACHE / name).read_bytes()
    else:
        family = name.removeprefix(hd.PREFIX).split("_")[0]
        with urlopen(f"{hd.HD}/cells/{family}/{name}", timeout=30) as response:
            data = response.read()
    store(path, data, digest)
    return path


def summary(geometry):
    """Convert the full GDS width and length histogram to hd.translate's format."""
    result = {}
    for polarity in "np":
        sizes = geometry[polarity]
        result[polarity] = dict(
            fingers=sum(count for _, _, count in sizes),
            width_nm=sum(width * count for width, _, count in sizes),
            max_width_nm=max((width for width, _, _ in sizes), default=0),
            lengths_nm=sorted({length for _, length, _ in sizes}),
        )
    return result


def latch_source():
    """Apply the reference flop's pass-device substitution to the two latch gates."""
    text = (CACHE / (hd.PREFIX + "dlxtn_1.spice")).read_text()
    special = hd.PR + "special_nfet_01v8"
    device = special + " w=360000u l=150000u"
    if text.count(device) != 2 or text.count(special) != 2:
        raise ValueError("unexpected dlxtn_1 pass devices")
    return text.replace(special, hd.PR + "nfet_01v8")


def validate(name, pins, body, geometry):
    """Check the translated pin order and every gate size, including long channels."""
    if pins != geometry["pins"]:
        raise ValueError(f"unexpected pin order for {name}")
    sizes = {"n": Counter(), "p": Counter()}
    for row in body.splitlines():
        if row.startswith("M"):
            _, _, _, _, _, model, width, length, *_ = row.split()
            polarity = model.removeprefix(hd.PR)[0]
            size = round(float(width[2:]) * 1000), round(float(length[2:]) * 1000)
            sizes[polarity][size] += 1
    for polarity in "np":
        if sizes[polarity] != fingers(geometry, polarity):
            raise ValueError(f"SPICE/GDS gate mismatch at {name} {polarity}")


def prepare_reference():
    """Seed the private cache with verified copies of available reference inputs."""
    for manifest, original, private in (
        (hd.sweep.HERE / "models.sha256", hd.shared.CACHE, BUILD / "models"),
        (hd.HERE / "models.sha256", hd.CACHE, CACHE),
    ):
        private.mkdir(exist_ok=True)
        for line in manifest.read_text().splitlines():
            digest, name = line.split()
            path = original / Path(name).name
            if path.is_file() and not (private / path.name).exists():
                store(private / path.name, path.read_bytes(), digest)
    hd.sweep.BUILD = BUILD
    hd.shared.CACHE = BUILD / "models"
    hd.CACHE = CACHE


def _stage(dest, corner):
    """Run in a separate interpreter so the reference helper uses a private cache."""
    geometry, hashes = inventory()
    CACHE.mkdir(parents=True, exist_ok=True)
    for name, digest in hashes.items():
        if name.endswith(".spice"):
            source(name, digest)
    prepare_reference()
    ports = hd.stage(dest, corner)
    extra = []
    for name, entry in geometry.items():
        if name == "dlxtn_1":
            with TemporaryDirectory(dir=BUILD) as tmp:
                hd.CACHE = Path(tmp)
                (hd.CACHE / (hd.PREFIX + name + ".spice")).write_text(latch_source())
                pins, body = hd.translate(name, summary(entry))
            hd.CACHE = CACHE
        else:
            pins, body = hd.translate(name, summary(entry))
        validate(name, pins, body, entry)
        if name in ports:
            if ports[name] != pins:
                raise ValueError(f"inconsistent reference pins for {name}")
        else:
            ports[name] = pins
            extra.append(body)
    with (dest / "hd.spice").open("a") as output:
        output.write("\n" + "\n".join(extra))
    return ports


def stage(dest: Path, corner: str = "tt") -> dict[str, list[str]]:
    """Write models.spice, and.spice and hd.spice and return ordered cell pins."""
    if corner not in hd.sweep.CORNERS:
        raise ValueError(f"unknown SKY130 corner {corner}")
    output = subprocess.check_output([sys.executable, "-B", str(HERE / "cells.py"), str(dest), corner])
    return json.loads(output)


def check_layout():
    """Remeasure the pinned GDS finger histograms with KLayout."""
    import klayout.db as db

    geometry, hashes = inventory()
    CACHE.mkdir(parents=True, exist_ok=True)
    for name, entry in geometry.items():
        filename = hd.PREFIX + name + ".gds"
        layout = db.Layout()
        layout.read(str(source(filename, hashes[filename])))
        cell = layout.top_cell()
        if cell.name != hd.PREFIX + name or layout.dbu != .001:
            raise ValueError(f"unexpected GDS cell or units for {name}")

        def layer(number):
            return db.Region(cell.begin_shapes_rec(layout.layer(number, 20)))

        well = layer(64)
        gates = layer(65) & layer(66)
        for polarity, region in (("n", gates - well), ("p", gates & well)):
            sizes = Counter()
            for gate in region.each():
                if not gate.is_box():
                    raise ValueError(f"nonrectangular gate in {name}")
                box = gate.bbox()
                sizes[box.height(), box.width()] += 1
            if sizes != fingers(entry, polarity):
                raise ValueError(f"GDS gate mismatch at {name} {polarity}")
    print(f"Checked {len(geometry)} HD layouts")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-layout"]:
        check_layout()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("dest", type=Path)
        parser.add_argument("corner", choices=hd.sweep.CORNERS, default="tt", nargs="?")
        args = parser.parse_args()
        print(json.dumps(_stage(args.dest, args.corner), indent=2))
