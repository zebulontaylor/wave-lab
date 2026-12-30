"""Select launch timing from complete training transients, before the holdout."""

from hashlib import sha256
from itertools import product
import json
import runpy
from pathlib import Path

if __package__:
    from . import predict
else:
    import predict

PERIODS = {"tt": (640,680,720,800), "ff": (430,450,500,550), "ss": (2160,2400,2640)}


def _axis(values, low, high, name):
    axis = tuple(values)
    if not axis or any(type(v) is not int or (low is not None and v < low) or (high is not None and v > high) for v in axis):
        raise ValueError(f"invalid {name} list")
    return list(dict.fromkeys(axis))


def _validate(graph, rows):
    ni, no = len(graph["inputs"]), len(graph["outputs"])
    if ni < 1 or no < 1 or type(graph["depth"]) is not int or graph["depth"] < 0:
        raise ValueError("invalid logic interface")
    if len(rows) < 2:
        raise ValueError("need consecutive training launches")
    toggled = 0
    for x,y in rows:
        if (type(x) is not int or type(y) is not int or
                not 0 <= x < 1<<ni or not 0 <= y < 1<<no):
            raise ValueError("training word outside the logic interface")
        toggled |= y ^ rows[0][1]
    if toggled.bit_count() != no:
        raise ValueError(f"training leaves output mask {((1<<no)-1)^toggled:#x} static")


def _candidate(period, duty, offset):
    high = (period*duty+500)//1000
    return dict(period_ps=period, high_ps=high, duty_permille=duty, offset_ps=offset)


def policy(corner, graph, periods=None, *, duties=(500,), offsets=(70,), screen=None, recovery=0):
    """Declare the complete search before the first simulator call."""
    if corner not in PERIODS or type(recovery) is not int or recovery not in (0,1,2):
        raise ValueError("invalid corner or recovery count")
    periods = sorted(_axis(PERIODS[corner] if periods is None else periods,240,None,"period"))
    duties = _axis(duties,1,999,"duty in thousandths")
    offsets = _axis(offsets,None,None,"input offset")
    digest = sha256(json.dumps(graph,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    # Extend the observed cycle count for deep graphs. A clipped or unbracketed
    # answer still inhibits, regardless of the declared graph depth.
    tail = max(5,2+(graph["depth"]+2)//3)
    primary = []
    seen = set()
    for period in periods:
        batch = []
        for duty,offset in product(duties,offsets):
            point = _candidate(period,duty,offset)
            key = (period,point["high_ps"],offset)
            if key not in seen:
                seen.add(key)
                batch.append(point)
        primary.append(batch)
    extra = []
    if recovery:
        # A static projection orders extra trials. It never authorizes a clock.
        reference = runpy.run_path(str(predict.extract.PHYSICAL/"surfing/compile/duty.py"))
        defaults = reference["defaults"](corner)
        for t,d,o in product(periods,defaults["duty_permille"],defaults["offset_ps"]):
            point = _candidate(t,d,o)
            h = point["high_ps"]
            if (t,h,o) in seen:
                continue
            seen.add((t,h,o))
            estimate = reference["screen"](corner,t,h,o)
            if not estimate["impossible"]:
                point["projected_min_margin_ps"] = estimate["min_margin_ps"]
                extra.append(point)
        extra.sort(key=lambda p:(-p["projected_min_margin_ps"],p["period_ps"]))
    declared = dict(corner=corner,periods_ps=periods,duty_permille=duties,offsets_ps=offsets,
                    tail_cycles=tail,graph_sha256=digest,primary=primary,recovery=extra[:recovery],
                    objective="fastest primary period, largest reserve, listed order, then first passing recovery",
                    code_start=32,phase_steps=64,observation_guard_ps=20,
                    selectors={file:sha256(Path(__file__).with_name(file).read_bytes()).hexdigest()
                               for file in ("operating.py","predict.py","search.py","extract.py")})
    if recovery:
        model = predict.extract.PHYSICAL/"surfing/compile/duty.py"
        declared["selectors"]["duty.py"] = sha256(model.read_bytes()).hexdigest()
    data = json.dumps(declared,sort_keys=True,separators=(",",":"),allow_nan=False)
    return dict(declared,policy_sha256=sha256(data.encode()).hexdigest())


def search(corner, graph, rows, simulate, periods=None, *, duties=(500,), offsets=(70,), screen=None,
           recovery=0):
    """Return the ledger, frozen plan and training certificate or two None values.

    simulate(period_ps, high_ps, offset_ps, tail_cycles) receives no holdout.
    It returns (predict.capture(...), predict.certificate(...)) even on completed
    electrical failures. Propagate infrastructure and provenance errors.
    """
    _validate(graph,rows)
    declared = policy(corner,graph,periods,duties=duties,offsets=offsets,screen=screen,recovery=recovery)
    digest,tail = declared["graph_sha256"],declared["tail_cycles"]
    vectors = json.dumps(rows,separators=(",",":")).encode()
    ledger = dict(declared,status="inhibit",period_ps=None,high_ps=None,offset_ps=None,
                  training_sha256=sha256(vectors).hexdigest(),attempts=[])
    for batch in declared["primary"]+[[p] for p in declared["recovery"]]:
        best = None
        for point in batch:
            period,high,offset = point["period_ps"],point["high_ps"],point["offset_ps"]
            trial = dict(point,stage="recovery" if "projected_min_margin_ps" in point else "primary")
            ledger["attempts"].append(trial)
            if min(high,period-high) <= 30 or 2*abs(offset) >= period:
                trial.update(status="skipped",reason="overlap or missing source plateau")
                continue
            if screen:
                info = screen(corner,period,high,offset)
                trial["screen"] = info
                if info.get("impossible") is True:
                    trial.update(status="skipped",reason=info["reason"])
                    continue
            row,report = simulate(period,high,offset,tail)
            hardware,src = row["hardware"], report["source"]
            if (hardware["graph_sha256"] != digest or hardware["corner"] != corner or
                    len(hardware["q"]) != len(graph["outputs"]) or
                    hardware["period_ps"] != period or src["period_ps"] != period or
                    hardware["data_offset_ps"] != offset or
                    hardware.get("high_ps",period/2) != high or src.get("high_ps",period/2) != high or
                    predict.grid(hardware).stop-1 < 64*tail-32 or
                    list(zip(row["words"],row["expected"],strict=True)) != list(rows)):
                raise ValueError("candidate changed logic, clock, source or vectors")
            proposed = predict.prediction(row)
            check = predict.qualify(row,report,proposed["code"])
            trial.update(code=proposed["code"],delay_ps=proposed["delay_ps"],
                         samples_sha256=row["samples_sha256"],deck_sha256=row["deck_sha256"],
                         errors=report["errors"],check=check)
            if not check["ok"] or None in row["q"]:
                trial.update(status="rejected",reason="electrical audit" if report["errors"]
                             else "phase not bracketed or insufficient read margin")
                continue
            trial.update(status="eligible",reserve_ps=check["reserve_ps"])
            if best is None or trial["reserve_ps"] > best[0]["reserve_ps"]:
                best = trial,dict(training=row,prediction=proposed),report
        if best is not None:
            choice,plan,report = best
            choice["status"] = "selected"
            ledger.update(status="selected",period_ps=period,high_ps=choice["high_ps"],
                          offset_ps=choice["offset_ps"],code=choice["code"],delay_ps=choice["delay_ps"])
            return ledger,plan,report
    ledger["reason"] = "no measured candidate passed training in the declared grid"
    return ledger,None,None
