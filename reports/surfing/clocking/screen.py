"""Replay sensor decisions and compare the gated clock with the tested tile input."""

from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PHYSICAL = HERE.parents[3] / "wave-physical"
CAL = HERE.parents[1] / "calibration"
sys.path[:0] = [str(PHYSICAL), str(PHYSICAL.parent / "wave-eda")]
from calibration.divider import error
from sensor.check import CORNERS, REFERENCE_PS, UNCERTAINTY_PS, check, check_integrated
from timing.window import ceil_div


def read(path, digest=None):
    data = path.read_bytes()
    if digest and sha256(data).hexdigest() != digest:
        raise ValueError(f"stale calibration evidence: {path}")
    return json.loads(data)


def preset(rise, fall):
    """Both first samples must agree after normalizing the falling probe."""
    if any(type(t) is not int for t in (rise, fall)) or rise not in (0, 1, 3) or rise ^ 3 != fall:
        raise ValueError("invalid probe pair")
    return {3: 1, 1: 2, 0: 3}[rise]


def sensor_band(sensor, cycles):
    """Uniform effective delay factors (ppm) preserving both tap capture indices."""
    lo, hi = [], []
    guard = error(REFERENCE_PS, 5, 1000)
    for endpoint in sensor["endpoints"]:
        k = cycles[int(endpoint["name"][6])]
        lower = (k-1)*(REFERENCE_PS+guard) + endpoint["hold_ps"] + UNCERTAINTY_PS
        upper = k*(REFERENCE_PS-guard) - endpoint["setup_ps"] - UNCERTAINTY_PS
        lo.append(ceil_div(lower*1_000_000, endpoint["early_ps"]))
        hi.append(upper*1_000_000 // endpoint["late_ps"])
    return max(lo), min(hi)


def codes():
    report = read(CAL / "results.json")
    ctl = report["controller"]
    bridge = read(PHYSICAL / "clock/results.json", ctl["physical"])["wave_clock_bridge"]
    sensor = read(PHYSICAL / "sensor/results.json")
    joint = read(PHYSICAL / "sensor/integrated.json", ctl["joint"])
    check(sensor)
    check_integrated(joint)
    digest = report["layouts"]["tile_cm3100"]["ocv"]["measured"]
    runs = read(CAL / "tile_cm3100/ocv/measured.json", digest)["cases"]
    for name in CORNERS:
        tag = name[:2]
        cal = runs[tag]["calibration"]
        history = [(s["level"], s["taps"]) for s in cal["samples"]]
        row = sensor["corners"][tag]
        taps = row["code"]
        monitored = joint["corners"][tag]["5"]["sensor"]
        if (history != [(1, taps), (0, 3 ^ taps)]*2 or preset(taps, 3 ^ taps) != cal["clk_code"]
                or monitored["code"] != taps or monitored["guarded_margin_ps"] < 0
                or cal["drain_cycles"] != 3):
            raise ValueError(f"{tag}: sensor or control mismatch")
        limits = bridge["corners"][name]["5"]
        yield tag, cal["clk_code"], sensor_band(row, row["capture_cycles"]), limits


def gate_screen(probe, bridge):
    t = probe["period_ps"]
    high = t//2 + probe["high_bias_ps"]
    shortest_high = high - error(high, 5, 1000)
    arrival = max(output["late_ps"] for output in bridge["outputs"].values())
    sta, spice = probe["sta"], probe["spice"]
    if (not 0 < high < t or t % 2 or spice["pulses"] != 8 or
            any(sta[key] < 0 for key in ("bridge_width_ps", "bridge_setup_ps", "bridge_hold_ps",
                                         "gate_low_ps", "gate_setup_ps", "gate_hold_ps"))):
        raise ValueError("unusable gate timing or pulse count")
    return shortest_high - arrival - UNCERTAINTY_PS


def leaf_margins(probe, limits):
    """A slew outside the Liberty envelope invalidates the width screen."""
    half = probe["period_ps"] // 2 + abs(probe["high_bias_ps"])
    margin = UNCERTAINTY_PS + error(half, 5, 1000)
    leaves = probe["spice"]["leaves"]
    low, high = leaves["slew_ps"]
    if not limits["min_slew_ps"] <= low <= high <= limits["max_clock_slew_ps"]:
        raise ValueError("leaf slew outside the Liberty screen")
    return tuple(round(leaves[key+"_ps"][0] - limits["min_"+key] - margin, 2)
                 for key in ("high", "low"))


def candidates(probe, limits, loaded):
    """Compile the tested gate waveforms into a table indexed by clk_code."""
    table = {}
    for tag, code, _, bridge in codes():
        if code in table:
            raise ValueError("ambiguous clock code")
        for key in ([tag, "ss_trim"] if tag == "ss" else [tag]):
            trial = probe[key]
            gate_screen(trial, bridge)
            if min(leaf_margins(trial, limits[tag+"_tree"])) < 0:
                continue
            if key == "ss_trim":
                if (any(trial[k] != loaded[k] for k in ("period_ps", "high_bias_ps", "sta"))
                        or loaded["spice"]["checked_q_samples"] != 104*8):
                    raise ValueError("missing matching SS register test")
                gate_screen(loaded, bridge)
                if min(leaf_margins(loaded, limits["ss_tree"])) < 0:
                    continue
            period = trial["period_ps"]
            table[code] = (period, period//2 + trial["high_bias_ps"])
            break
        if code not in table:
            raise ValueError(f"{tag}: no tested duty meets both pulse constraints")
    return table


def main():
    probe = read(HERE / "gate.json")
    limits = read(PHYSICAL / "surfing/sync/limits.json")
    flops = read(HERE / "flops.json")["ss_trim"]
    table = candidates(probe, limits, flops)
    for tag, code, band, bridge in codes():
        period, high = table[code]
        print(f"{tag} code={code} T={period} ps high={high} ps  sensor scaling={band} ppm")
        for key in ([tag, "ss_trim"] if tag == "ss" else [tag]):
            trial = probe[key]
            falling = gate_screen(trial, bridge)
            margins = leaf_margins(trial, limits[tag+"_tree"])
            status = "reject" if min(margins) < 0 else "candidate"
            print(f"  {status} {key}  falling-edge budget={falling} ps  "
                  f"latch setup={trial['sta']['gate_setup_ps']} ps  leaf high/low margins={margins} ps")
    measured = leaf_margins(flops, limits["ss_tree"])
    print(f"  SS with 104 DFFs: leaf high/low margins={measured} ps")
    print("Source candidates only. Gated waveforms require a separate connected tile run.")


if __name__ == "__main__":
    main()
