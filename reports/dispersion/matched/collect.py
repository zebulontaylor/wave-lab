"""Read existing CAE traces, verify the gate checks and archive receiver events."""

from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

from analyze import FIRST_FS, HERE, WORDS, require, stream

PHYSICAL = HERE.parents[3] / "wave-physical"
sys.path.insert(0, str(PHYSICAL))
from gate import check
from vcs import BASELINE


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def layouts():
    """Tie each run to the corresponding routed netlist, extraction and timing."""
    root = HERE.parent
    result = check.read(root / "tree_sta/sources.json")["layouts"]
    result.update(check.read(root / "low_bits/sources.json")["layouts"])
    archive = root / "compressors/routes.json.gz"
    require(digest(archive) == archive.with_name("routes.sha256").read_text().strip(),
            "compressor archive hash")
    trials = json.loads(gzip.decompress(archive.read_bytes()))
    result["csax_group_mux_mix"] = json.loads(trials["group_mux_mix"]["trial.json"])
    return result


def controls():
    """Earlier TT runs of the same routes, using the original operating periods."""
    sources = check.read(HERE.parent / "low_bits/sources.json")["layouts"]
    runs = {key: info["logs"] for key, info in sources.items() if "logs" in info}
    runs.update(cut="run.9c04goGd", csa5="run.1hAXUGyh", csax_group_mux_mix="run.F5ldC26k")
    build = PHYSICAL / "build"
    return {key: dict(gate=build / "gate" / ("power_cut" if key == "cut" else key),
                      logs=build / "vcs" / run, status=0) for key, run in runs.items()}


def events(path, expected, period_fs):
    """Group D changes by the next capture. Keep warmup and post-capture events."""
    bins = [[] for _ in range(WORDS + 1)]
    index, previous, value = 0, -1, None
    for line in path.read_text().splitlines():
        kind, time, *fields = line.split()
        time = int(time)
        require(previous < time, f"{path.name}: unordered events at {time} fs")
        previous = time
        if kind == "D":
            require(fields in (["0"], ["1"]) and fields[0] != value and (value or fields == ["0"]),
                    f"{path.name}: invalid D at {time} fs")
            value = fields[0]
            bins[index].append(time - FIRST_FS - index * period_fs)
        elif kind == "C":
            require(index < WORDS and fields == [str(index), str(expected[index])] and fields[1] == value,
                    f"{path.name}: capture {index} differs from D")
            index += 1
        else:
            require(kind == "E" and index == WORDS, f"{path.name}: invalid end")
    require(index == WORDS, f"{path.name}: incomplete captures")
    return bins


def collect_case(gate, logs, info, case, period, report, vectors, midpoint_check=None):
    """Cross-check the observed stream, including every launch and the wrong epoch."""
    stimulus = logs / f"{case}_stimulus.log"
    step = period * 1000
    drives, expected = check.stimulus(stimulus, info["top"], WORDS, step)
    actual = [int(line.split()[3], 16) for line in stimulus.read_text().splitlines()]
    require(list(zip(actual, expected)) == vectors, f"{case}: stimulus differs from seed")
    clocks = check.load_clocks(gate, logs, case.split("_")[0], info)
    anchor = FIRST_FS + clocks[info["captures"][0]]
    require(drives == [1000] + [anchor + i * step - step // 2 for i in range(1, WORDS)],
            f"{case}: incorrect drive times")
    mismatches = sum(a != b for a, b in zip(expected, expected[1:-1]))
    marker = (f"PASS gate_tb period_ps={period} expect_cycles=2 checked={WORDS} "
              f"other_epoch_mismatches={mismatches}")
    simulation = logs / f"{case}.log"
    require(marker in simulation.read_text().splitlines() and marker in
            (logs / "summary.log").read_text().splitlines(), f"{case}: missing Q pass")
    paths = [stimulus, simulation, logs / f"compile_{case.split('_')[0]}.log"]
    bins = []
    for bit, inst in enumerate(info["captures"]):
        path = logs / f"{case}_bit{bit}_events.log"
        pin = report["pins"][inst + "/D"]
        require(pin["bit"] == bit and pin["insertion_fs"] == clocks[inst],
                f"{case}: incorrect capture pin {bit}")
        bins.append(events(path, [(word >> bit) & 1 for word in expected], step))
        paths.append(path)
    data = dict(clocks_fs=clocks, mismatches=mismatches, transitions=bins)
    if info.get("storage"):
        # Check storage clocks, latch paths and the wire from each Q to the receiver.
        sys.path.insert(0, str(PHYSICAL / "csa_explore/gates"))
        if midpoint_check is None:
            from midpoints import verify as midpoint_check
        tag = case.split("_")[0]
        data["midpoints"] = midpoint_check(gate, logs, info, check.read(gate / "timing.json"), tag, period)
        paths.append(logs / f"{case}_probe.log")
    data["log_sha256"] = {path.name: digest(path) for path in paths}
    return data


def collect_run(design, run, layout, control=False, midpoint_check=None):
    gate = Path(run["gate"])
    logs = Path(run["logs"]) if run["logs"] else None
    status = run["status"]
    require(type(status) is int and gate.is_absolute() and (logs is None or logs.is_absolute()),
            f"{design}: expected absolute run directories and an exit status")
    info = check.read(gate / "manifest.json")
    hashes = layout["sha256"]
    require(info["top"] == layout["top"] and info["words"] == WORDS and
            info["seed"] == "0xd1b54a32d192ed03" and (control or info.get("check_launch_clocks")),
            f"{design}: wrong bench")
    require(all(hashes.get(key) == value for key, value in info["source_sha256"].items())
            and hashes["timing.json"] == info["sha256"]["timing.json"], f"{design}: stale route")
    for name, expected in info["sha256"].items():
        require(digest(gate / name) == expected, f"{gate.name}: changed {name}")
    cases = check.gate_cases(gate / "cases.json")
    require(all(latency == 2 for _, _, latency in cases), f"{design}: expected two cycles")
    reports = {}
    summary = []
    if logs and (logs / "pin_checks.json").exists():
        summary = (logs / "summary.log").read_text().splitlines()
        require(f"VCS {BASELINE}  top gate_tb" in summary, f"{design}: unexpected compiler")
        require((logs / "inputs.sha256").is_file(), f"{design}: missing staged input hashes")
        reports = check.read(logs / "pin_checks.json")
        require(reports == check.check(gate, logs), f"{design}: stale pin checks")
    require(status != 0 or (reports and all(row["passed"] for row in reports.values())),
            f"{design}: missing or failed checks after successful run")
    vectors = stream()
    for tag, period, _ in cases:
        if control and tag != "tt":
            continue
        case = f"{tag}_{period}"
        report = reports.get(case, dict(passed=False, errors=[f"run exit {status}, no case report"]))
        item = dict(design=design, corner=tag, period_ps=period, control=control,
                    gate=gate.name, run=logs.name if logs else None, status=status,
                    area_um2=layout["area_um2"], delay_cells=layout["delay_cells"],
                    source_sha256=info["source_sha256"], gate_sha256=info["sha256"],
                    launch_monitors=bool(info.get("check_launch_clocks")), report=report, summary=summary)
        if report.get("passed"):
            require(f"PASS {case} 10 pins × {WORDS} captures" in summary, f"{case}: missing D pass")
            item.update(collect_case(gate, logs, info, case, period, report, vectors, midpoint_check))
            for name in ("summary.log", "version.log", "pin_checks.json", "inputs.sha256"):
                item["log_sha256"][name] = digest(logs / name)
        yield item


def collect(mapping, include_controls, midpoint_check=None):
    routes = layouts()
    require(mapping, "empty run ledger")
    previous = controls()
    for design, run in sorted(mapping.items()):
        yield from collect_run(design, run, routes[design], midpoint_check=midpoint_check)
        if include_controls and design in previous:
            yield from collect_run(design, previous[design], routes[design], control=True)
