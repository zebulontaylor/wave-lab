"""Read the existing PE (1,1) traces without launching a simulator."""

import csv
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile

import analyze
from analyze import ARCHIVE, HERE, PERIOD, require

PHYSICAL = HERE.parents[3] / "wave-physical"
sys.path.insert(0, str(PHYSICAL))
from surfing.tile.trace import edges, payload_sha256, read_raw

RUNS = {"surf": "transient", "target": "paired/transient", "fast": "fast/transient"}


def crossings(folder, meta, result, digital):
    """Associate every observed pulse with the corresponding active launch."""
    raw = folder / "trace.raw"
    require(payload_sha256(raw) == result["samples_sha256"], f"changed samples in {raw}")
    time, volts = read_raw(raw, meta["stop_ps"])
    require(len(time) == result["samples"] and meta["pe"] in range(4), raw)
    pe = meta["pe"]
    launches = meta["launches_ps"]
    offset = meta["scalar_launch_ps"]
    supply = meta["supply_v"]
    period = meta["period_ps"]
    for stage, bank in enumerate(meta["stages"]):
        for pulse in bank["pulses"]:
            name = f"pe{pe}_" + pulse["name"]
            data = digital[name]
            active = [i for i, bit in enumerate(pulse["values"]) if bit]
            e = edges(time, volts[pulse["e"]], .5 * supply)["rise_ps"]
            fast = edges(time, volts[pulse["fast"]], .5 * supply)["fall_ps"]
            require(len(e) == len(fast) == len(launches), name)
            events = {threshold: edges(time, volts[pulse["x"]], threshold / 100 * supply)
                      for threshold in (10, 50, 90)}
            for event in events.values():
                require(len(event["rise_ps"]) == len(event["fall_ps"]) == len(active), name)
            remote = None
            if stage:
                port = pulse["output"]
                require(port == data["label"], name)
                remote = edges(time, volts[port], .5 * supply)["rise_ps"]
                require(len(remote) == len(active), port)
            for j, i in enumerate(active):
                start = launches[i] - offset
                up, down = events[50]["rise_ps"][j], events[50]["fall_ps"][j]
                require(e[i] < up < fast[i] < down < launches[i] + bank["close_ps"] + period,
                        f"{name} launch {i}")
                sample = min(range(len(time)), key=lambda k: abs(time[k] - e[i]))
                require(volts[pulse["d"]][sample] >= .9 * supply, f"{name} D not high at E")
                row = dict(period_ps=period, pe=pe, stage=stage, launch=i, relay=name,
                           label=data["label"], load_ff=data["load_ff"],
                           e50_ps=round(e[i] - start, 3), fast_fall50_ps=round(fast[i] - start, 3))
                for threshold, event in events.items():
                    row[f"x{threshold}_ps"] = round(event["rise_ps"][j] - start, 3)
                    row[f"fall{threshold}_ps"] = round(event["fall_ps"][j] - start, 3)
                row.update(width50_ps=round(down - up, 3), e_to_x50_ps=round(up - e[i], 3),
                           receiver50_ps=round(remote[j] - start, 3) if remote else None,
                           sdf_e_ps=data["e_rise_ps"] if period == PERIOD else None,
                           sdf_x_ps=data["x_rise_ps"] if period == PERIOD else None,
                           sdf_e_to_x_ps=data["x_delay_ps"] if period == PERIOD else None,
                           model_ready_ps=data["x_ready_ps"] if period == PERIOD else None)
                yield row


def summarize(rows):
    for period in (PERIOD, 3200, 3000):
        for stage in (0, 1):
            active = [r for r in rows if r["period_ps"] == period and r["stage"] == stage]
            match = period == PERIOD
            for launch in ("all", *sorted({r["launch"] for r in active})):
                group = [r for r in active if launch in ("all", r["launch"])]
                result = dict(period_ps=period, pe=3, stage=stage, launch=launch,
                              highs=len(group), pins=len({r["relay"] for r in group}))
                for field in ("e50", "x50", "x90", "width50", "e_to_x50", "sdf_e", "sdf_x",
                              "sdf_e_to_x"):
                    values = [r[field + "_ps"] for r in group if r[field + "_ps"] is not None]
                    result[field + "_min_ps"] = min(values) if values else None
                    result[field + "_max_ps"] = max(values) if values else None
                    result[field + "_span_ps"] = round(max(values) - min(values), 3) if values else None
                result["latest_vs_ready_ps"] = (max(round(r["x90_ps"] - r["model_ready_ps"], 3)
                                                     for r in group) if match else None)
                yield result


def build(root):
    digital = {r["relay"]: r for r in analyze.build()["relays.csv"] if r["pe"] == 3}
    rows = []
    with tarfile.open(ARCHIVE) as archive:
        for run, path in RUNS.items():
            folder = root / path
            meta_bytes = archive.extractfile(f"{run}/transient/meta.json").read()
            result = json.load(archive.extractfile(f"{run}/transient/results.json"))
            require(sha256(meta_bytes).hexdigest() == result["meta_sha256"], run)
            meta = json.loads(meta_bytes)
            require(result["passed"] and result["observed_words"] == meta["expected_words"], run)
            require(meta["scalar_launch_ps"] == 1588 and meta["period_ps"] == result["period_ps"], run)
            rows.extend(crossings(folder, meta, result, digital))
    return {"pulses.csv": rows, "transient.csv": list(summarize(rows))}


if __name__ == "__main__":
    for name, rows in build(PHYSICAL / "build/int8_fast24").items():
        with (HERE / name).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(name, len(rows), "rows")
