"""Freeze a phase prediction from one emitter burst and challenge it on another."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from . import extract, search
    from .replay import require
else:
    import extract
    import search
    from replay import require

# Include the integer cycle count when circuit latency is unknown.
GRID = range(32,289)
FIELDS = ("samples_sha256","deck_sha256","graph_sha256","includes_sha256","source",
          "expected","common_q_bands_ps","errors","verdict","read_ps")


def certificate(path):
    report = extract.read(path)
    return {k:report[k] for k in FIELDS}


def grid(hardware):
    """Legacy sweeps stop at 4.5 T. Extended sweeps reserve 0.5 T for drain."""
    return range(GRID.start,hardware.get("last_code",GRID.stop-1)+1)


def capture(folder):
    """Digitize only Q. The training procedure never opens the pulse report."""
    meta = extract.read(folder/"meta.json")
    require(sha256((folder/"run.sp").read_bytes()).hexdigest() == meta["deck_sha256"],
            "deck hash mismatch")
    pins = meta["pins"]["q"]
    hardware = {k:meta[k] for k in ("name","graph_sha256","corner","supply_v","temperature_c",
                                     "data_offset_ps","profile","padfree","annotation")}
    # Each ideal deck embeds its own input waveform.
    hardware["annotation"].pop("ideal_deck_sha256",None)
    hardware.update(q=pins,period_ps=meta["source"]["period_ps"],rise_ps=meta["source"]["rise_ps"])
    src = meta["source"]
    if "high_ps" in src:
        tail = (src["stop_ps"]-src["rise_ps"])//src["period_ps"]-len(src["words"])+1
        require(tail >= 5, "short observation interval")
        hardware.update(high_ps=src["high_ps"],last_code=tail*search.STEPS-search.STEPS//2)
    data = extract.scan(folder/"trace.raw", dict(meta,coverage={"receivers":len(pins)}),
                        grid(hardware))
    require(len(meta["source"]["words"]) == len(meta["expected"]), "missing expected word")
    require(all(type(v) is int and 0 <= v < 1<<len(pins) for v in meta["expected"]),
            "answer exceeds output width")
    return dict(hardware=hardware, words=data["source"]["words"], expected=meta["expected"],
                samples_sha256=data["samples_sha256"], deck_sha256=data["deck_sha256"], q=data["q"])


def buses(row):
    return [None if obs is None else [int(x,16) for x in obs] for obs in row["q"]]


def prediction(row):
    spec = row["hardware"]
    period = spec["period_ps"]
    q = buses(row)
    expected = row["expected"]
    code = search.train_words(period,expected,q,width=len(spec["q"]),phases=grid(spec))
    return dict(code=code, delay_ps=None if code is None else period*code/search.STEPS,
                matching=[k for k,bus in zip(grid(spec),q,strict=True) if bus==expected])


def qualify(row, result, code):
    require(row["samples_sha256"] == result["samples_sha256"] and
            row["deck_sha256"] == result["deck_sha256"], "changed qualification input")
    require(row["expected"]==result["expected"] and row["words"]==result["source"]["words"] and
            row["hardware"]["graph_sha256"]==result["graph_sha256"], "different stimuli or logic")
    if code is None:
        return dict(ok=False, reason="no proposal")
    delay = row["hardware"]["period_ps"]*code/search.STEPS
    guard = 20+search.uncertainty(delay)
    margin = max((min(delay-a,b-delay)-guard for a,b in result["common_q_bands_ps"]), default=None)
    failures = sorted(result["errors"])
    valid = result["verdict"] == "pass"
    match = buses(row)[code-GRID.start] == row["expected"]
    return dict(ok=valid and match and not failures and margin is not None and margin>=0,
                match=match, failures=failures, reserve_ps=margin)


def audit(plan, challenge, reports):
    train = plan["training"]
    require(prediction(train) == plan["prediction"], "unreproducible proposal")
    hardware = train["hardware"]
    require(hardware == challenge["hardware"], "changed model or launch condition")
    require(set(train["words"]).isdisjoint(challenge["words"]), "challenge repeats training inputs")
    require(reports[0]["includes_sha256"] == reports[1]["includes_sha256"], "changed model files")
    k = plan["prediction"]["code"]
    if k is not None:
        require(reports[1]["read_ps"] == plan["prediction"]["delay_ps"],
                "challenge audit did not exercise the frozen delay")
    checks = [qualify(row, result, k) for row,result in zip((train,challenge),reports,strict=True)]
    period = hardware["period_ps"]
    mask = {(period,k)} if all(item["ok"] for item in checks) else set()
    release = search.select_words(period, train["expected"], buses(train), mask,
                                  width=len(hardware["q"]), phases=grid(hardware))
    return dict(checks=checks, release_code=release)


def freeze(path, data):
    if path.exists():
        require(extract.read(path)==data, f"changed evidence at {path}")
    else:
        path.write_text(json.dumps(data,separators=(",",":"),allow_nan=False)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("training",type=Path)
    parser.add_argument("plan",type=Path)
    parser.add_argument("--holdout",type=Path)
    parser.add_argument("--save",type=Path)
    args = parser.parse_args()
    training = capture(args.training)
    plan = dict(training=training, prediction=prediction(training))
    print(plan["prediction"])
    if args.holdout:
        require(extract.read(args.plan)==plan,"training differs from frozen plan")
        second = capture(args.holdout)
        reports = [certificate(d/"results.json") for d in (args.training,args.holdout)]
        outcome = audit(plan,second,reports)
        print(outcome)
        if args.save:
            freeze(args.save,dict(challenge=second,reports=reports,outcome=outcome))
    else:
        freeze(args.plan,plan)
