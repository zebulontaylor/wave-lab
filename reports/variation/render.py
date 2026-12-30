"""Build the offline spatial timing and receiver replay comparison."""

from hashlib import sha256
import json

from audit import BOUNDS, CORNERS, EDA, HERE, LIMIT, check_replay, error, read, require

REFERENCE = "tile_joint2"
LAYOUTS = ("tile_cm3100", "tile_cm2700", "tile_clone_robust", REFERENCE)
FIELDS = ("nominal", "upper_fast", "split")
OUT = HERE.parents[1] / "build/variation.html"


def screen(record):
    """Keep period bounds in ps. A setup bound already divides path time by two."""
    b = record["bounds_ps"]
    limit = max(("setup", "internal", "directional"), key=b.get)
    low, high = b[limit], b["hold"]
    # Show only the active lower bound. Check the independent clock pulse
    # constraint as well before accepting either archived set of codes.
    for step, key in ((100, "codes_ps"), (50, "fine_codes_ps")):
        codes = [t for t in range(step, LIMIT + 1, step)
                 if t - error(t) >= low and t + error(t) <= high]
        require(codes == record[key] and
                all(t - 2 * error(t // 2) >= b["clock"] for t in codes),
                f"{step} ps codes disagree with spatial limits")
    return dict(low=low, high=high, limit=limit, codes=record["fine_codes_ps"])


def corners(data):
    require((data["grid_step_ps"], data["max_ps"], data["jitter_ps"], data["drift_ppm"],
             data["uncertainty_ps"]) == (100, 25600, 5, 1000, 20), "changed clock model")
    require(set(data["corners"]) == {"ss_n40C_1v40", "tt_025C_1v80", "ff_n40C_1v95"},
            "missing or changed cell corners")
    return {tag: dict(preset=c["preset_ps"],
                      rows=[screen(c["deterministic"][field]) for field in FIELDS])
            for tag, c in data["corners"].items()}


def witness(data, replay):
    """Use only isolated pairs replayed at these exact periods on the reference route."""
    require(replay["trial"] == data["layout"] == REFERENCE and
            (replay["latency"], replay["phase_ps"]) == (2, 0), "unexpected replay")
    rows = []
    for field, period in (("ss_nominal_0", 18200), ("ss_upper_-5", 18200), ("ss_upper_-5", 17650)):
        group = replay["fields"][field]
        require(group["routed_def_sha256"] == data["sha256"]["routed.def"] and
                group["netlist_sha256"] == data["sha256"]["routed.v"], "replay layout differs")
        run = group["runs"][str(period)]
        require(group["tag"] == "ss" and group["mode"] == "upper"
                and group["percent"] == (0 if field == "ss_nominal_0" else -5)
                and run["period_ps"] == period, "replay operating point differs")
        pair = run["pair"]
        dt = pair["fall_fs"] - pair["capture_fs"]
        require(dt == pair["dt_fs"] and dt != 0 and pair["actual"] == int(dt > 0)
                and pair["expected"] == pair["repeated_actual"] == 1, "inconsistent D transition")
        if not rows:
            first = pair
        require(all(pair[key] == first[key] for key in ("words", "pin", "bit")),
                "different replay inputs or receiver")
        rows.append(dict(period=period, dt=dt, actual=pair["actual"]))
    return dict(rows=rows, bit=first["bit"], pin=first["pin"], words=first["words"])


def surfing():
    model = read(BOUNDS / "surfing.json")
    source = EDA.parent / "wave-physical/surfing/results.json"
    require(sha256(source.read_bytes()).hexdigest() == model["source_sha256"]
            and model["stages"] == 36 and set(model["curves"]) == set(CORNERS),
            "surfing model differs from the saved sweep")
    spans = {tag: dict(launch=c["tracked_2pct"]["phase_span_ps"]["0"],
                       fixed=c["fixed_tt_2pct"]["phase_span_ps"]["36"],
                       tracked=c["tracked_2pct"]["phase_span_ps"]["36"])
             for tag, c in model["curves"].items()}
    stages = model["curves"]["ss"]["stage_6_hop_pct"]
    return dict(spans=spans, predicted=stages["100"]["predicted_span_ps"],
                connected=stages["100"]["cascade_span_ps"], tuned=stages["115"]["cascade_span_ps"])


def render():
    check_replay()
    archives = {name: read(BOUNDS / f"spatial_{name}.json") for name in LAYOUTS}
    require(all(data["layout"] == name for name, data in archives.items()), "unexpected layout")
    layouts = {name: corners(data) for name, data in archives.items()}
    pair = witness(archives[REFERENCE], read(EDA / f"replay/results/variation_{REFERENCE}.json"))
    payload = json.dumps(dict(layouts=layouts, pair=pair, surf=surfing()), separators=(",", ":"))
    return (HERE / "viewer.html").read_text().replace("__DATA__", payload.replace("<", r"\u003c"))


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(render())
    print(OUT)
