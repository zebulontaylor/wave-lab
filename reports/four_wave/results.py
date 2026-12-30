"""Summarize checked CAE logs and compare changed-bit arrival spreads on identical words."""
import json
from math import ceil
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
VCS = LAB.parent / "wave-physical/build/vcs"
BUILD = LAB / "build/four_wave"


def spread(path):
    """Group the last transition on every changed bit by output dot and launch ID."""
    times = [[] for _ in range(4 * 10000)]
    for bit in range(40):
        last, prev = None, None
        for line in (path / f"tt_1500_bit{bit}_events.log").read_text().splitlines():
            row = line.split()
            if row[0] == "D":
                last = int(row[1])
            if row[0] == "C":
                i = int(row[2])
                if i and prev != row[3]:
                    if last is None or last >= int(row[1]):
                        raise ValueError(f"missing transition at {bit}, {i}")
                    times[4*i + bit//10].append(last)
                last, prev = None, row[3]
    values = sorted(max(v)-min(v) for v in times if len(v) >= 2)
    return dict(dots=len(values), median_ps=values[ceil(len(values)/2)-1]/1000,
                p99_ps=values[ceil(len(values)*0.99)-1]/1000, max_ps=values[-1]/1000)


def collect(label, matched):
    summary = (BUILD / (label + ".log")).read_text().splitlines()
    run = VCS / Path(summary[0]).name
    info = json.loads((run / "manifest.json").read_text())
    checks = json.loads((run / "pin_checks.json").read_text())
    if "Log transfer exit code 0, validation exit code 0" not in (run / "summary.log").read_text():
        raise ValueError(f"failed validation for {label}")
    result = dict(run=run.name, trial=info["depth"]["trial"], offset_ps=info["depth"]["phase_ps"])
    for key, row in checks.items():
        if (not row["passed"] or row["expected_latency"] != 4 or row["words"] != 10000
                or len(row["pins"]) != 40 or row["fill"]["overlap_fs"] <= 0):
            raise ValueError(f"failed four-wave run {run}, {key}")
        if info["middles"]:
            bank, = row["midpoints"]
            if (bank["stage"], bank["flops"], bank["captures"]) != (2, 84, 840000):
                raise ValueError(f"wrong bank in {label}")
        result[key] = dict(words=row["words"], outputs=len(row["pins"]), midpoint=row["midpoints"],
                           overlap_fs=row["fill"]["overlap_fs"], hashes=row["sha256"],
                           sdf=row["annotation"]["sdf_sha256"])
        if key == "tt_1500" and not result["offset_ps"]:
            stream = label.split("_")[-1]
            words = [r.split()[2:] for r in (run / "tt_1500_stimulus.log").read_text().splitlines()]
            if matched.setdefault(stream, words) != words:
                raise ValueError(f"{stream} words differ")
            result[key]["spread"] = spread(run)
            print(label, result[key]["spread"])
    return result


if __name__ == "__main__":
    streams = {}
    labels = ["direct_target", "mid21_target", "direct_stress", "mid21_stress",
              "mid21_ff", "late17", "early24"]
    data = {key: collect("fw4_" + key, streams) for key in labels}
    print(json.dumps(list(data)))
    (BUILD / "simulation.json").write_text(json.dumps(data, indent=2) + "\n")
