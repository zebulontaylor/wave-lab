"""Recompute the saved 4×4 timing windows and check the RTL and pulse results."""
from hashlib import sha256
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
ARRAY = HERE.parents[3] / "wave-array"


def load(name):
    return json.loads((HERE / name).read_text())


def check_timing(prefix, variation, count):
    rows = load(f"{prefix}.json")
    if len(rows) != count or len({row["corner"] for row in rows}) != count:
        raise ValueError(f"Expected {count} distinct {prefix} corners")
    slots = [load(f"{prefix}_slot{slot}.json") for slot in (0, 1)]
    for row, left, right in zip(rows, *slots, strict=True):
        corner = row["corner"]
        audit = row["audit_at_1500_ps"]
        if not (corner == left["corner"] == right["corner"] == audit["corner"]):
            raise ValueError("Mismatched corners")
        if row["ocv"] != variation or audit["ocv"] != variation:
            raise ValueError(f"{corner} has the wrong variation setting")
        for i, bank in enumerate((left, right)):
            if bank["slot"] != i or not bank["passed"]:
                raise ValueError(f"{corner} failed slot {i}")
            if min(bank[k] for k in ("s0_su_m_ps", "s1_su_m_ps", "pw_m_ps", "wtog_m_ps")) <= 0:
                raise ValueError(f"{corner} failed a pulse constraint")
        groups = audit["groups"]
        if set(groups) != {"all_ff", "dot", "weight", "shell", "rtog", "slot0", "slot1"}:
            raise ValueError(f"{corner} is missing a path group")
        lo = max(left["t_lo_ps"], right["t_lo_ps"],
                 *(group["setup"]["min_period_ps"] for group in groups.values()))
        hi = min(left["t_hi_ps"], right["t_hi_ps"],
                 *(groups[s]["hold"]["max_period_ps"] for s in ("slot0", "slot1")))
        if (not row["passed"] or groups["all_ff"]["hold"]["slack_ps"] < 0 or
                hi <= 1.15 * lo or (round(lo, 2), round(hi, 2)) != (row["lo_ps"], row["hi_ps"])):
            raise ValueError(f"{corner} has an invalid combined interval")
    tt = next(row for row in rows if row["corner"] == "tt_025C_1v80")
    print(f"{prefix} passed {count} corner{'s' if count > 1 else ''}. TT interval {tt['lo_ps']} to {tt['hi_ps']} ps.")
    return tt


def check_spice(period_ps, fast_corner=False):
    row = load(f"ng{'ff' if fast_corner else ''}{period_ps}.json")
    corner, temp, vdd = ("ff", 100, 1.95) if fast_corner else ("tt", 25, 1.8)
    if not (row["n_corner"] == row["p_corner"] == corner and row["temp_c"] == temp and row["vdd"] == vdd):
        raise ValueError(f"Expected {corner} at {temp} C and {vdd} V")
    if min(row["e0_peak_v"], row["e1_peak_v"], *row["g1_peaks_v"]) < 0.9 * vdd:
        raise ValueError("Weak local pulse")
    expected = [0, 615, 511, 512, 511, 615, 357, 332]
    if (row["verdict"] != "pass" or row["errors"] or row["capture_cycles"] != 5 or
            row["periods_ps"] != [period_ps] * 12 or
            any(row[key] != expected for key in ("expected_dots", "observed_setup", "observed_hold"))):
        raise ValueError(f"Invalid extracted dot results at {period_ps} ps")
    slots = row["g1_slots"]
    if len(slots) < 10 or slots != [i % 2 for i in range(len(slots))]:
        raise ValueError("Missing or out-of-order writes")
    print(f"Extracted dot passed at {corner} {period_ps} ps with {len(slots)} alternating writes.")


def main():
    with tarfile.open(HERE / "routed.tar.xz") as archive:
        for line in (HERE / "route.sha256").read_text().splitlines():
            digest, name = line.split()
            if sha256(archive.extractfile(name).read()).hexdigest() != digest:
                raise ValueError(f"Incorrect route artifact {name}")
    if "Status: PASSED" not in (HERE / "formal.log").read_text():
        raise ValueError("Missing bounded equivalence result")
    if "Networks are equivalent" not in (HERE / "cec.log").read_text():
        raise ValueError("Missing combinational equivalence result")
    for line in (HERE / "inputs.sha256").read_text().splitlines():
        digest, path = line.split()
        if sha256((ARRAY / path).read_bytes()).hexdigest() != digest:
            raise ValueError(f"RTL source differs from the CAE run in {path}")
    if "PASS ws4_m2_fast_tb cycles=13421 outputs=4004" not in (HERE / "simulation.log").read_text().splitlines():
        raise ValueError("Missing CAE result")
    check_timing("v4/tt", 0, 1)
    check_timing("v4/ocv", 0.05, 16)
    tt = check_timing("tt", 0, 1)
    check_timing("ocv", 0.05, 16)
    area = load("summary.json")
    if area["macs_per_cycle"] != 16 or area["n_gens"] != 1 or area["n_dots"] != 4:
        raise ValueError("Expected one 4×4 array")
    if not tt["lo_ps"] <= 1500 <= tt["hi_ps"]:
        raise ValueError("1.5 ns is outside the nominal timing window")
    check_spice(1500, fast_corner=True)
    check_spice(1500)
    print(f"At 1.5 ns the peak is {area['macs_per_cycle'] / 1.5:.3f} GMAC/s")


if __name__ == "__main__":
    main()
