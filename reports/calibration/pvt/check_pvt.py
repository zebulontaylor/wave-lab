"""Compare two- and four-tap clock selection on the same tile at each Liberty point."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[3]
PHYSICAL = WORKSPACE / "wave-physical"
PVT = PHYSICAL / "pvt"
EDA = WORKSPACE / "wave-eda"
SOLVER = EDA / "calibration/pvt"
TABLE = HERE.parent / "tile_cm3100/table.json"
TILE = PVT / "datapath/tile_cm3100.json"
TAPS = PVT / "taps/results.json"
CLOCK = WORKSPACE / "wave-array/calibration"
DESIGNS = ("tile_cm3100", "tile_r3", "binary_dot")


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compare(libraries, tile, sensor, table):
    """Apply the three presets to all points, including those outside the training set."""
    require(libraries.keys() == sensor["corners"].keys() == tile["corners"].keys(),
            "tile, sensor and Liberty manifest cover different points")
    require(table["reference_ps"] == sensor["reference_ps"] == 10000 and
            table["hold_cycles"] == sensor["hold_cycles"] == 8 and
            all(table[k] == tile[k] for k in ("step_ps", "jitter_ps", "drift_ppm")),
            "different clock assumptions")
    entries = {e["clk_code"]: e for e in table["entries"]}
    require(len(table["entries"]) == 3 and
            {code: (e["lo"], e["hi"]) for code, e in entries.items()}
            == {1: (3, 3), 2: (1, 1), 3: (0, 0)}, "different sensor decoding")
    require(sensor["sha256"]["routed.v"] == table["sha256"]["sensor_routed.v"] and
            tile["sha256"]["routed.v"] == table["sha256"]["routed.v"],
            "the table belongs to another layout")
    rows = {}
    for name, lib in libraries.items():
        taps, data = sensor["corners"][name], tile["corners"][name]
        require(lib["sha256"] == taps["lib_sha256"] == data["lib_sha256"] and
                lib["in_range"] == data["in_range"],
                f"{name}: different cell libraries")
        rise, fall, code = taps["rise"], taps["fall"], taps["clk_code"]
        grid = data["grid_ps"]
        status, period = taps["decision"], None
        if status == "request":
            require(code in entries and entries[code]["lo"] == rise and fall == 3 - rise,
                    f"{name}: request disagrees with controller decoding")
            period = entries[code]["period_ps"]
            status = "inside" if period in grid else "outside"
        else:
            require(status in ("fault", "unresolved") and code is None,
                    f"{name}: spurious clock request")
        if lib["anchor"]:
            require(status == "inside" and entries[code]["corner"] == name and
                    lib["control_sha256"] == tile["sha256"][lib["file"]],
                    f"{name}: failed to reproduce the calibration point")
        rows[name] = dict(rise=rise, fall=fall, clk_code=code, period_ps=period, grid_ps=grid,
                          status=status, vcs=[], anchor=lib["anchor"], in_range=lib["in_range"])
    return rows


def check_coverage(rows, solution):
    """Disjoint grids prove a lower bound. A covering set proves the matching upper bound."""
    covered = {name: r for name, r in rows.items() if r["in_range"]}
    require(solution["sha256"] == dict(datapath=digest(TILE), taps=digest(TAPS)) and
            solution["corners"].keys() == covered.keys() and not solution["feasible"],
            "unexpected three-preset coverage")
    used = set()
    disjoint = 0
    for name, row in sorted(covered.items(), key=lambda item: max(item[1]["grid_ps"])):
        reading = solution["corners"][name]
        require(all(reading[k] == row[k] for k in ("rise", "fall", "clk_code")),
                f"{name}: sensor and solver disagree")
        grid = row["grid_ps"]
        if used.isdisjoint(grid):
            used.update(grid)
            disjoint += 1
        require(set(grid).intersection(solution["ideal_cover_ps"]),
                f"{name}: missing from the ideal clock set")
    require(disjoint == len(solution["ideal_cover_ps"]) == 8, "minimum period count changed")


def add_runs(rows, tile, sensor, report):
    """Check what the controller requested separately from what the receiver stored."""
    require(report["table_sha256"] == digest(TABLE) and
            report["controller_sha256"] == digest(CLOCK / "wave_clock.sv"),
            "VCS used another table or controller")
    nominal = {e["clk_code"]: e["period_ps"] for e in read(TABLE)["entries"]}
    require(Counter(r["corner"] for r in report["cases"] if r["preset"] == "nominal")
            == Counter(rows.keys()), "expected one original gate run per point")
    for run in report["cases"]:
        name = run["corner"]
        row, taps, data = rows[name], sensor["corners"][name], tile["corners"][name]
        require(run["lib_sha256"] == data["lib_sha256"] and
                run["sdf_sha256"] == data["sdf_sha256"] and
                run["sensor_sdf_sha256"] == taps["sdf_sha256"],
                f"{name}: VCS used different timing")
        if row["status"] == "fault":
            require(run["outcome"] == "fault" and run["period_ps"] is None and not run["checked"],
                    f"{name}: expected the controller to block startup")
        else:
            # Nominal propagation can give a definite digital reading even
            # when neither side of the guarded sampling aperture is safe.
            require(run["rise"] == taps["nominal_rise"] and run["fall"] == taps["nominal_fall"]
                    and (row["status"] == "unresolved" or run["clk_code"] == row["clk_code"]),
                    f"{name}: VCS disagrees with sensor timing")
            if run["preset"] == "nominal":
                require(run["period_ps"] == nominal[run["clk_code"]],
                        f"{name}: different original period")
            else:
                require(run["preset"] == "retuned" and run["period_ps"] in row["grid_ps"],
                        f"{name}: retuned period outside the tile grid")
        row["vcs"].append(run)


def verify(*, gate=True):
    libraries = read(PVT / "lib/manifest.json")["corners"]
    tile, sensor = read(TILE), read(TAPS)
    require(digest(TABLE) == read(HERE.parent / "results.json")["layouts"]["tile_cm3100"]["table"],
            "expected the original tile_cm3100 table")
    rows = compare(libraries, tile, sensor, read(TABLE))
    check_coverage(rows, read(SOLVER / "results.json"))
    if gate:
        add_runs(rows, tile, sensor, read(PVT / "gate/results.json"))
    return rows


def check_four_taps(rows, table, runs):
    """Verify that one table decodes the observed counts at all sixteen points."""
    presets = {tuple(e["counts"]): e for e in table["entries"]}
    require(table["feasible"] and len(presets) == len(table["entries"]) and
            rows.keys() == runs.keys(), "ambiguous or incomplete four-tap data")
    for name, row in rows.items():
        run = runs[name]
        entry = presets.get(tuple(run["counts"]))
        if row["in_range"]:
            require(entry and name in entry["corners"] and run["clk_code"] == entry["clk_code"] and
                    run["period_ps"] == entry["period_ps"] and run["period_ps"] in row["grid_ps"],
                    f"{name}: four-tap request disagrees with measured counts or tile timing")
            require(run["outcome"] == "pass" and run["checked"] == 10000 and run["restart_words"] == 4,
                    f"{name}: incomplete four-tap run")
        else:
            require(entry is None and run["outcome"] == "stopped" and run["period_ps"] is None and
                    run["clk_code"] is None and run["checked"] == run["restart_words"] == 0,
                    f"{name}: expected no clock request for the below-range control")


def compare_designs():
    """Compare the same controller's selections with each circuit's own stressed grid."""
    variation = read(EDA / "variation/pvt/results.json")
    results = {}
    for design in DESIGNS:
        path = SOLVER / ("table.json" if design == "tile_cm3100" else f"{design}.json")
        archive = PVT / "closedloop" / ("results.json" if design == "tile_cm3100" else f"{design}.json")
        runs = read(archive)["corners"]
        data = read(PVT / "datapath" / f"{design}.json")["corners"]
        check_four_taps(data, read(path), runs)
        stress = variation[design]
        require(stress["table_sha256"] == digest(path) and stress["corners"].keys() == runs.keys(),
                f"{design}: different table or points under stress")
        if results:
            reference = results["tile_cm3100"]["runs"]
            for name, run in runs.items():
                require(all(run[k] == reference[name][k]
                            for k in ("counts", "clk_code", "sensor_sdf_sha256", "lib_sha256")),
                        f"{design}/{name}: different monitor or reading")
        active = [name for name, r in data.items() if r["in_range"]]
        passed = sum(runs[n]["period_ps"] in stress["corners"][n]["grid_ps"] for n in active)
        results[design] = dict(runs=runs, passed_5pct=passed,
                               limit_ppm=min(e["selected_ppm"] for e in stress["groups"]))
    routed = read(PVT / "closedloop/routed_tile_cm3100.json")
    timing = read(PVT / "control/results.json")["corners"]
    check_stops(results["tile_cm3100"]["runs"], routed["excluded"], timing)
    results["tile_cm3100"]["excluded"] = routed["excluded"]
    return results


def check_stops(rtl, excluded, timing):
    """A simulated stop needs a working controller before it can protect the tile."""
    require({n for n, r in rtl.items() if r["outcome"] == "stopped"} == excluded.keys(),
            "different low-voltage controls")
    for name, run in excluded.items():
        require(run["counts"] == rtl[name]["counts"] and run["clk_code"] is None,
                f"{name}: changed low-voltage reading")
        require(timing[name]["0"]["controller"]["setup_ps"] < 0,
                f"{name}: controller setup evidence changed")


def check_sources():
    """Use separate processes because the physical checkers load different design modules."""
    def run(*args, cwd=PHYSICAL):
        result = subprocess.run([sys.executable, "-B", *args], cwd=cwd,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if result.returncode:
            sys.stderr.write(result.stdout)
            result.check_returncode()

    run("pvt/datapath/measure.py", "--check")
    run("pvt/taps/check.py")
    run(SOLVER / "solve.py", TILE, TAPS, "--check", SOLVER / "results.json")
    for monitor, table in (("bounds", "table"), ("tap4", "tap4")):
        archived = PVT / "monitor" / (monitor + ".json")
        run("pvt/monitor/check.py", archived)
        run(SOLVER / "table.py", TILE, archived, "--check", SOLVER / (table + ".json"))
    for design in DESIGNS[1:]:
        run(SOLVER / "table.py", PVT / "datapath" / f"{design}.json", PVT / "monitor/bounds.json",
            "--check", SOLVER / f"{design}.json")
    run(CLOCK / "pvt/check.py")
    run("pvt/closedloop/check.py", "--saved")
    run("-m", "unittest", "calibration.gaps.test_gaps", cwd=EDA)
    run("-m", "variation.pvt.study", "--check", cwd=EDA)
    for monitor in ("mixed4", "mixed4r"):
        run("pvt/monitor/check.py", PVT / "monitor" / f"{monitor}.json")
    run("-m", "variation.pvt.mixed", "--check", cwd=EDA)
    run("-m", "variation.pvt.registered", "--check", cwd=EDA)
    fastest = SOLVER / "mixed4r/tile_r3_fastest.json"
    run(SOLVER / "mixed.py", "mixed4r", "tile_r3", "--profile", "fastest", "--check", fastest)
    run(CLOCK / "mixed/check.py", *(SOLVER / "mixed4r" / f"{d}.json" for d in DESIGNS), fastest)
    run("pvt/analog/monitor.py", "check")
    for suite in ("pvt/lib", "pvt/gate", "pvt/control", "pvt/cellrc", "pvt/replica", "surfing/reference"):
        run("-m", "unittest", "discover", "-s", suite)


def show(rows, designs):
    def bits(value):
        return "??" if value is None else f"{value:02b}"

    def observed(run):
        return f"{run['period_ps'] or '-'} {run['outcome'].replace('wrong_q', 'wrong Q')}"

    runs = designs["tile_cm3100"]["runs"]
    print("tile_cm3100")
    print("Periods in ps. The static result applies to the original two-tap request.")
    print("Library          Tile grid     Taps   Static      Original VCS    Retuned VCS   Four-tap RTL VCS")
    for name, r in rows.items():
        fall = "--" if r["status"] == "fault" else bits(r["fall"])
        taps = bits(r["rise"]) + "/" + fall
        grid = r["grid_ps"]
        span = f"{grid[0]}–{grid[-1]}" if grid else "empty"
        cases = {run["preset"]: observed(run) for run in r["vcs"]}
        print(f"{name:<16} {span:<13} {taps}  {r['status']:<11} {cases['nominal']:<15} "
              f"{cases.get('retuned', '-'):<13} {observed(runs[name])}")
    extra = [r for r in rows.values() if r["in_range"] and not r["anchor"]]
    counts = Counter(r["status"] for r in extra)
    print(f"Two taps, {len(extra)} additional points at 1.40–1.95 V, " +
          ", ".join(f"{count} {status}" for status, count in sorted(counts.items())))
    print("Four taps with RTL control. Static data variation includes 20 ps extra differential clock skew.")
    for design, result in designs.items():
        outcomes = Counter(r["outcome"] for r in result["runs"].values())
        print(f"{design:<13} VCS {outcomes['pass']} passed, {outcomes['stopped']} stopped. "
              f"Static ±5% passed {result['passed_5pct']}/14. Worst bound ±{result['limit_ppm']/1e4:.4f}%.")
    for name, run in designs["tile_cm3100"]["excluded"].items():
        print(f"{name} routed controller {run['outcome']} in VCS. Controller setup failed.")


if __name__ == "__main__":
    check_sources()
    show(verify(), compare_designs())
