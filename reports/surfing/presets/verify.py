"""Replay code-driven time selection against the connected compact tile traces."""

from hashlib import sha256
import json
from math import ceil

if __package__:
    from . import probe
else:
    import probe

HERE, SURF = probe.HERE, probe.SURF
PVT = SURF / "lean_pvt/traces"
TAIL = SURF / "lean/traces/tail3_w095_inset_gds_tt_480_d70_s100.json"
WITNESS = probe.PHYSICAL.parent / "wave-eda/surfing/inset/tail480_witness.json"
AUTO = HERE.parent / "autoclock/evidence"


def check(valid, reason):
    if not valid:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text())


def monitor_code(record):
    """Audit the old controller's two real requests without using its older periods."""
    taps = record["taps"]
    check([r["level"] for r in taps] == [1, 0, 1, 0], "need two rise/fall probe pairs")
    levels = {r["taps"] ^ (0 if r["level"] else 3) for r in taps}
    check(len(levels) == 1, "inconsistent sensor readings")
    code = {3:1, 1:2, 0:3}.get(levels.pop(), 0)
    check(code and [b["clk_code"] for b in record["bursts"]] == [code, code], "wrong controller code")
    return code


def probe_codes(data):
    for key, value in data["includes"].items():
        check(sha256((SURF/key).read_bytes()).hexdigest() == value, "changed spine models")
    expected = set(probe.ANCHORS + probe.BLIND)
    codes = {}
    for row in data["trials"]:
        pvt = tuple(row["pvt"])
        check(pvt in expected and pvt not in codes, "unexpected or repeated probe")
        test = row["probe"]
        code = 0 if test["bad_taps"] else probe.decode(test["last_ps"])
        check(row["code"] == code, "wrong code")
        settings = {table[code][0] for table in probe.SETTINGS.values()} if code else set()
        check(set(row["bursts"]) == set(map(str, settings)), "unexpected source setting")
        for period, n, result in [(10000, 2, test)] + [(p, 6, row["bursts"][str(p)]) for p in settings]:
            deck = probe.deck(pvt, period, n)
            check(sha256(deck.encode()).hexdigest() == result["deck_sha256"], "stale monitor")
            check(not result["bad_taps"] and result["pulses"] == 12*n
                  and len(result["last_ps"]) == n, "missing or runt monitor pulse")
        codes[pvt] = code
    check(codes.keys() == expected, "missing monitor condition")
    return codes


def product(word):
    def lane(index):
        return (word >> (4*index)) & 15
    return sum(sum(lane(4*r+i)*lane(8+4*c+i) for i in range(4)) << (10*(2*r+c))
               for r in range(2) for c in range(2))


def outputs(pins, edges, vdd, words):
    """Recover the rail sequence, including pulses for repeated values."""
    check(len(pins) == 40, "need all 40 output rail pairs")
    result = [0]*len(words)
    for bit, pair in enumerate(pins):
        pulses = []
        for pin, value in zip(pair, (1, 0), strict=True):
            event = edges[pin]
            for r, f, peak in zip(event["rise_ps"], event["fall_ps"], event["peak_v"], strict=True):
                check(peak >= .9*vdd and r < f, "short output pulse")
                pulses.append((r, f, value))
        pulses.sort()
        check(len(pulses) == len(words), "missing or extra output pulses")
        for i, (r, _, value) in enumerate(pulses):
            check(i == 0 or pulses[i-1][1] < r, "output overlap")
            result[i] |= value << bit
    check(result == words, "wrong output rail")


def sample_q(wave, time, bit):
    """Distances to the surrounding 90% high or 10% low transitions."""
    trace = wave["90" if bit else "10"]
    events = sorted((t, value) for value, key in enumerate(("fall_ps", "rise_ps"))
                    for t in trace[key])
    last, state = 0, 0
    following = float("inf")
    for edge, new in events:
        if edge > time:
            following = edge
            break
        last, state = edge, new
    return min(time-last, following-time) if state == bit else None


def receiver(row, settings, raw=True):
    period, offset, delay = settings
    source = row["source"]
    words = list(map(product, source["words"]))
    tx = row["input_margins"]
    check(source["period_ps"] == period and tx["data_center_ps"] == offset
          and tx["ramp_ps"] == 30, "different source contract")
    edges = tx["tx_10pct"]
    input_slack = min(edges[key]["ps"] for key in ("fall_to_next_ramp", "ramp_end_to_rise"))
    check(input_slack >= 20 + 5 + ceil(offset/1000), "unsafe data ramp")
    if row.get("q"):
        check([q["word"] for q in row["q"]] == words, "wrong saved Q")
        spans = [q["stable_ps"] for q in row["q"]]
        lo = max(a-source["rise_ps"]-i*period for i,(a,_) in enumerate(spans))
        hi = min(b-source["rise_ps"]-i*period for i,(_,b) in enumerate(spans))
    elif "aperture" in row:
        lo, hi = row["aperture"]["raw_read_ps"]
    else:
        lo, hi = row["diagnostic"]["q"]["raw_read_ps"]
    guard = min(delay-lo, hi-delay)
    unsettled = []
    if raw:
        for i, word in enumerate(words):
            t = source["rise_ps"] + i*period + delay
            for bit in range(40):
                wave = row["q_thresholds"][f"q{bit}"]
                expected = (word >> bit) & 1
                actual = sample_q(wave, t, expected)
                if actual is None:
                    check(sample_q(wave, t, 1-expected) is None, "wrong Q")
                    unsettled.append((i, bit))
                else:
                    check(actual + .001 >= guard, "Q threshold disagrees with stable interval")
        check(unsettled == ([] if guard >= 0 else [(2, b) for b in range(0,40,10)]),
              "unexpected unsettled Q levels")
    return dict(read_ps=[lo, hi], unsettled=unsettled, input_margin_ps=input_slack, read_margin_ps=guard,
                residual_ps=guard - 20 - 5 - ceil(delay/1000))


def connected(row, code, tile, burst):
    settings = probe.SETTINGS[tile][code]
    period = settings[0]
    check(row["spine_wn_um"] == .95 and row["profile"] == "inset_gds", "wrong timing chain")
    pins, wave = row["pins"], row["edges"]
    vdd, source = row["supply_v"], row["source"]
    roots = wave["clk"]["rise_ps"]
    check(roots == [source["rise_ps"] + i*period for i in range(6)], "launch sequence")
    outputs(pins["outputs"], wave, vdd, list(map(product, source["words"])))
    differences = []
    check(len(pins["spines"]) == 4, "need all timing chains")
    for chain in pins["spines"]:
        check(len(chain) == 12, "wrong spine length")
        for tap in chain:
            clock = wave[tap]
            for root, r, f, peak, (d, w) in zip(roots, clock["rise_ps"], clock["fall_ps"],
                                                clock["peak_v"], burst, strict=True):
                check(root < r < f and peak >= .9*vdd, "missing timing pulse")
                if tap == chain[-1]:
                    differences.append((abs(r-root-d), abs(f-r-w)))
    data = receiver(row, settings)
    return dict(data, tap_error_ps=[round(max(col), 3) for col in zip(*differences)])


def requests(codes):
    cae = read(AUTO / "cae.json")
    manifest = cae["manifest"]
    check(sha256((probe.PHYSICAL / "sensor/results.json").read_bytes()).hexdigest()
          == manifest["sensor_sha256"], "wrong sensor monitor")
    for pvt in probe.ANCHORS[:3]:
        tag = pvt[0]
        record = cae["cases"][tag]
        log = (AUTO / f"{tag}.events").read_bytes()
        check(sha256(log).hexdigest() == record["log_sha256"], "changed controller events")
        lines = [line.split() for line in log.decode().splitlines()]
        check([int(row[2]) for row in lines if row[0] == "REQUEST"] == [codes[pvt]]*2
              and monitor_code(record) == codes[pvt], "different clock request")
        for tap in record["taps"]:
            check(["R", str(tap["observation_fs"]), str(tap["level"]), f"{tap['taps']:02b}"] in lines,
                  "missing registered sample")


def verify():
    data = read(HERE / "probe.json")
    codes = probe_codes(data)
    requests(codes)
    blind = [key for key in probe.BLIND if codes[key]]
    check(blind == [("tt", 1.75, 25), ("tt", 1.85, 25)], "different blind selections")
    print(f"14 probes, {len(probe.BLIND)-len(blind)} inhibited, CAE codes agree at all three anchors")
    paths = {
        "cut2": [PVT / f"{name}.json" for name in ("ff_w095", "tt_w095", "ss1800_w095", "tt100", "tt175", "tt185")],
        "tail3": [PVT / "ff330_tail3_w095.json", TAIL, PVT / "ss1800_tail3_w095.json"],
    }
    summary = {}
    for tile, cases in paths.items():
        nominal = read(cases[1])
        evidence = {}
        for path in cases:
            row = read(path)
            check(all(row[k] == nominal[k] for k in ("graph_sha256","pins","profile","inventory")),
                  "different tile")
            key = row["timing"]["corner"], row["supply_v"], row["temperature_c"]
            code = codes[key]
            trial, = [t for t in data["trials"] if tuple(t["pvt"]) == key]
            period = str(probe.SETTINGS[tile][code][0])
            stats = connected(row, code, tile, trial["bursts"][period]["last_ps"])
            ok = stats["residual_ps"] >= 0
            check(ok == row["accepted"] == (key not in blind), "unexpected qualification")
            evidence[path.stem] = stats
            print(f"{tile} {path.stem} code {code}, read reserve {stats['residual_ps']:+g} ps"
                  + ("" if ok else " (false accept)"))
        split_name = "tt_w095" if tile == "cut2" else "tt480_tail3_w095"
        split = read(SURF / f"lean_ocv/{split_name}.json")
        stressed = split["split"]
        check(split["nominal"]["samples_sha256"] == nominal["samples_sha256"]
              and stressed["graph_sha256"] == nominal["graph_sha256"]
              and split["verified_devices_by_mv"] == {"25":3032, "-25":3032}
              and stressed["accepted"] and not any(stressed["pulses"].values()),
              "mismatched row split")
        tt = probe.SETTINGS[tile][codes[probe.ANCHORS[1]]]
        evidence["split"] = receiver(dict(stressed, source=split["source"]), tt, raw=False)
        check(evidence["split"]["residual_ps"] > 0, "split read timing")
        witness = read(WITNESS if tile == "tail3" else WITNESS.with_name("trim520_witness.json"))
        check(witness["graph_sha256"] == nominal["graph_sha256"], "different witness")
        outputs(nominal["pins"]["outputs"], witness["outputs"], 1.8,
                list(map(product, witness["source"]["words"])))
        evidence["witness"] = receiver(witness, tt)
        check(evidence["witness"]["residual_ps"] > 0, "witness read timing")
        summary[tile] = evidence
    columns = zip(*(stats["tap_error_ps"] for cases in summary.values()
                    for stats in cases.values() if "tap_error_ps" in stats))
    check(list(map(max, columns)) == [1.925, .93], "different loaded tap delay or width")
    return summary


if __name__ == "__main__":
    verify()
