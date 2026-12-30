"""Recompute the bounds for each saved 4×4 route, including failing trials."""
from hashlib import sha256
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
TRIALS = ("profile", "control", "balanced", "tree", "tree_balanced", "pulse_default", "pulse")
FULL = {"balanced", "tree_balanced", "pulse_default", "pulse"}


def read(folder, name):
    return json.loads((folder / (name + ".json")).read_text())


def check_route(folder):
    route = (folder / "route.log").read_text()
    for block in ["gen", "dot", "array4"] + (["cluster4"] if folder.name.startswith("pulse") else []):
        if f"{block}/openroad.log ROUTE routed=1 drc=0 antenna=0" not in route:
            raise ValueError(f"Missing clean route for {folder.name}/{block}")
    manifest = {}
    for line in (folder / "route.sha256").read_text().splitlines():
        digest, name = line.split()
        manifest[name] = digest
    with tarfile.open(folder / "routed.tar.xz") as archive:
        if set(archive.getnames()) != set(manifest):
            raise ValueError("Unexpected files in routed archive")
        for name, digest in manifest.items():
            if sha256(archive.extractfile(name).read()).hexdigest() != digest:
                raise ValueError(f"Hash mismatch for {folder.name}/{name}")
        for name in ["fast.json", "array4/summary.json", "gen/gen_meta.json"]:
            if archive.extractfile(name).read() != (folder / Path(name).name).read_bytes():
                raise ValueError(f"Changed metadata in {folder.name}/{name}")
        cells = archive.extractfile("dot/cells.tsv").read().decode().splitlines()
        if folder.name.startswith("pulse"):
            shell = archive.extractfile("array4/cells.tsv").read().decode().splitlines()
            count = sum(line.startswith("delaybuf_") for line in shell)
            if count != (3 if folder.name == "pulse" else 7):
                raise ValueError("Unexpected register clock tree")
    proof = (folder / "cec.log").read_text()
    tree = folder.name.startswith("tree")
    if tree:
        if manifest["dot/comb_proof.v"] not in proof or "PASS 4294967296" not in proof:
            raise ValueError("Incomplete tree proof")
    elif "Networks are equivalent" not in proof:
        raise ValueError("Missing ABC proof")
    counts = [line.split()[1].split("__")[-1] for line in cells]
    expected = 104 if folder.name.startswith("pulse") else 36 if tree else 35
    if counts.count("dlxtp_1") != expected or sum(c.startswith("dfxtp_") for c in counts) != 32:
        raise ValueError(f"Unexpected storage in {folder.name}")


def check_timing(folder, prefix, count):
    rows = read(folder, prefix)
    slots = [read(folder, f"{prefix}_slot{i}") for i in range(2)]
    if len(rows) != count or len({r["corner"] for r in rows}) != count:
        raise ValueError(f"Missing corner in {folder.name}/{prefix}")
    for row, a, b in zip(rows, *slots, strict=True):
        audit = row["audit_at_1500_ps"]
        if not row["corner"] == a["corner"] == b["corner"] == audit["corner"]:
            raise ValueError("Corner mismatch")
        if not row["ocv"] == audit["ocv"] == (0 if prefix == "tt" else 0.05):
            raise ValueError("Wrong variation")
        floors, ceilings, margins = [], [], []
        for i, bank in enumerate((a, b)):
            if bank["capture_cycles"] != 5 or bank["slot"] != i:
                raise ValueError("Incorrect capture schedule")
            if len(bank["front"]) != (2 if folder.name.startswith("pulse") else 0):
                raise ValueError("Unexpected number of compressor pulses")
            floors.append(bank["t_lo_ps"])
            ceilings.append(bank["t_hi_ps"])
            margins.extend(bank[k] for k in ("s0_su_m_ps", "s1_su_m_ps", "pw_m_ps", "wtog_m_ps"))
            for stage in bank["front"]:
                margins.extend([stage["setup_ps"], stage["pulse_margin_ps"]])
                if stage["hold_floor_ps"] > bank["t_lo_ps"] + 0.051:
                    raise ValueError("Missing compressor hold constraint")
        lo = max(*floors, audit["setup_floor_ps"])
        hi = min(*ceilings, audit["overwrite_ceiling_ps"])
        hold = audit["groups"]["all_ff"]["hold"]["slack_ps"]
        passed = min(margins) > 0 and hold >= 0 and hi > 1.15 * lo
        if (round(lo, 2), round(hi, 2), passed) != (row["lo_ps"], row["hi_ps"], row["passed"]):
            raise ValueError(f"Incorrect timing verdict for {folder.name}/{prefix}")
    tt = next(r for r in rows if r["corner"] == "tt_025C_1v80")
    print(f"{folder.name:15} {prefix:7} TT lower {tt['lo_ps']:7.1f} ps  upper {tt['hi_ps']:7.1f} ps  "
          f"pass {sum(r['passed'] for r in rows)}/{count}")


def main():
    result = read(HERE, "ng1500")
    expected = [0, 615, 511, 512, 511, 615, 357, 332]
    if (result["verdict"] != "pass" or result["errors"] or result["capture_cycles"] != 5
            or set(result["periods_ps"]) != {1500} or result["g1_slots"] != [0, 1] * 6
            or result["observed_setup"] != expected or result["observed_hold"] != expected):
        raise ValueError("Extracted fixture failed")
    pulses = result["compressor_pulses"]
    if len(pulses) != 15 or any(p["min_peak_v"] < 0.9 * result["vdd"] or p["count"] < 12
                                or p["min_width_ps"] <= 0 for p in pulses.values()):
        raise ValueError("Missing or weak compressor pulses")
    for name in TRIALS:
        folder = HERE / name
        check_route(folder)
        check_timing(folder, "tt", 1)
        if name in FULL:
            check_timing(folder, "ocv", 16)
        else:
            check_timing(folder, "tt_ocv", 1)


if __name__ == "__main__":
    main()
