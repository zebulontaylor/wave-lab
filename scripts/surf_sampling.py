"""Run selected transients and keep held-out words outside timing selection."""

from contextlib import contextmanager
import fcntl
from math import isfinite
import shutil
import sys

from surf_run import EDA, LAB, PHYSICAL, digest, read, write

sys.path[:0] = [str(LAB), str(PHYSICAL)]
from reports.surfing.training import operating, predict
from surfing.compile import duty
from surfing.compile.emit import PERIOD_PS, vectors


def stimulus(run, args, graph, *, holdout=False):
    name = "holdout" if holdout else "training"
    source = args.holdout if holdout else args.train
    path = run.out / f"{name}.hex"
    if source:
        path.write_bytes(source.read_bytes())
    else:
        command = ["-m", "surfing.vectors", graph, "--out", path, "--seed", str(args.seed + holdout)]
        if args.count is not None:
            command.extend(["--count", str(args.count)])
        if holdout:
            command.extend(["--holdout", run.out / "training.hex"])
        run.call(EDA, *command)
        info = read(path.with_suffix(".json"))
        if (info["qualified"] is not True or info["vectors_sha256"] != digest(path) or
                info["graph_sha256"] != digest(graph)):
            raise ValueError(f"generated {name} vectors failed validation")
    run.row.update(vectors=str(source or path), vectors_sha256=digest(path))
    return vectors(path)


def simulate(run, args, graph, route, rows, timing, *, delay=None, replay=False):
    period, high, offset, tail = timing
    name = "holdout" if delay is not None else "training"
    folder = f"training_{period}_{high}_{offset}" if args.auto and delay is None else name
    dest = run.out / folder
    path = run.out / f"{name}.hex"
    command = ["-m", "surfing.compile", graph, path, "--out", dest, "--corner", args.corner,
               "--period", str(period), "--offset-ps", str(offset), "--tail-cycles", str(tail)]
    if high is not None:
        command.extend(["--high-ps", str(high)])
    if args.tight:
        command.append("--tight")
    if args.weak:
        command.append("--weak")
    if route:
        command.extend(["--route", route])
    if delay is not None:
        command.extend(["--read", str(delay)])
    if replay:
        status = run.call(PHYSICAL, *command, "--measure-only")
    else:
        print(f"Simulating {folder}", flush=True)
        status = run.call(PHYSICAL, *command, lock=PHYSICAL / "build/surfing/spice.lock",
                          allow_rejection=args.auto or delay is not None)

    # Only a complete negative electrical audit can reject one point and continue.
    report = predict.certificate(dest / "results.json")
    if report["verdict"] != ("fail" if status else "pass") or bool(report["errors"]) != bool(status):
        raise ValueError(f"inconsistent electrical verdict in {dest}")
    if delay is not None and report["read_ps"] != delay:
        raise ValueError("holdout did not use the frozen read")
    data = predict.capture(dest)
    hardware = data["hardware"]
    if (hardware["graph_sha256"] != run.record["graph_sha256"] or
            list(zip(data["words"], data["expected"], strict=True)) != rows):
        raise ValueError(f"{name} differs from proved logic or supplied vectors")
    annotation = hardware["annotation"]
    if (hardware["corner"] != args.corner or hardware["period_ps"] != period or
            hardware.get("high_ps") != high or hardware["data_offset_ps"] != offset or
            (route and annotation.get("spef_sha256") != run.record["spef_sha256"]) or
            annotation.get("coupled" if route else "ideal") is not True):
        raise ValueError(f"{name} differs from requested wiring, corner or launch timing")
    return data, report


def remeasure(run, args, graph, route, rows, source, original):
    """Recheck the selected raw trace against a regenerated circuit in the new run."""
    for file in ("selection.json", "schedule.json"):
        shutil.copyfile(source / file, run.out / file)
    ledger = read(run.out / "selection.json")
    timing = tuple(ledger[k] for k in ("period_ps", "high_ps", "offset_ps", "tail_cycles"))
    folder = "training_%d_%d_%d" % timing[:3]
    for prior in source.glob("training_*"):
        if prior.name != folder and prior.is_dir():
            (run.out / prior.name).symlink_to(prior, target_is_directory=True)
    saved, dest = source / folder, run.out / folder
    dest.mkdir()
    for path in [saved / n for n in ("results.json", "meta.json", "run.sp", "run.log")] + list(saved.glob("*.spice")):
        shutil.copyfile(path, dest / path.name)
    (dest / "trace.raw").symlink_to(saved / "trace.raw")
    data, _ = simulate(run, args, graph, route, rows, timing, replay=True)
    if (data != read(source / "plan.json")["training"] or
            digest(dest / "results.json") != original["results_sha256"]):
        raise ValueError("the selected transient differs from training")
    run.row.update(folder=folder, reused=True, results_sha256=original["results_sha256"],
                   selection_sha256=original["selection_sha256"], period_ps=timing[0])


def metrics(folder):
    row = read(folder / "results.json")
    vdd = row["supply_v"]
    n = row["useful"] if "useful" in row else row["coverage"]["launches"]
    clocks = len(row["source"]["words"])
    if not 0 < n <= clocks or not isfinite(row["energy_pj"]) or row["energy_pj"] <= 0:
        raise ValueError("invalid burst length or supply measurement")
    core = row.get("core", row)
    extrema = core["data_extrema"]
    pairs = core["overlap"][:n-1]
    if len(pairs) != n-1:
        raise ValueError("missing adjacent launches")
    full = sum(p["before_first_old_output_ps"] > 0 for p in pairs)
    partial = sum(p["before_last_old_output_ps"] > 0 for p in pairs) - full
    return dict(folder=folder.name, launches=n, clocks=clocks, stop_ps=row["source"]["stop_ps"],
                measured_width_ps={bank: q["width_ps"] for bank, q in row["quality"].items()},
                pj_per_clock=round(row["energy_pj"]/clocks, 6),
                burst_energy_pj=row["energy_pj"], pj_per_launch=round(row["energy_pj"]/n, 6),
                full_overlap_pairs=full, partial_overlap_pairs=partial,
                min_peak_margin_v=round(extrema["lowest_peak"]["v"]-.9*vdd, 6),
                min_reset_margin_v=round(.1*vdd-extrema["highest_trough"]["v"], 6),
                gate_input_margins=core["inputs_at_half_supply"],
                samples_sha256=row["samples_sha256"], results_sha256=digest(folder / "results.json"))


def clock_metrics(report):
    """Check both physical edge directions and retain the slowest clock transitions."""
    from surfing.compile_io.clocking import STAGES

    checks = report["drivers"]
    if (not report["passed"] or report["errors"] or not report["launch"]["passed"]
            or not report["output"]["passed"] or report["tail"]["quiet_ps"] <= 0
            or not checks["passed"] or checks["failures"] or checks["groups"].keys() != STAGES.keys()):
        raise ValueError("incomplete or failed registered launch, capture or clock checks")
    limit = checks["limits"]["max_slew_ps"]
    maximum = {"rise": 0, "fall": 0}
    for group in checks["groups"].values():
        for pins in (group["drivers"], group["sinks"]):
            if pins["bad_crossings"] or not pins["pins"]:
                raise ValueError("missing clock transitions")
            # The waveform checker normalizes active-low stages before measuring them.
            edges = ("fall", "rise") if group["active_low"] else ("rise", "fall")
            for name, direction in zip(edges, ("rise", "fall"), strict=True):
                for slope in pins[direction + "_slew_ps"]:
                    if not 0 < slope <= limit:
                        raise ValueError(f"registered {name} time outside clock limits")
                    maximum[name] = max(maximum[name], slope)
    counts = {}
    for family in ("timing", "transmitters", "gates", "logic_inputs", "receiver_inputs", "taps"):
        item = report["quality"][family]
        if not item["groups"]:
            continue
        if (item["incomplete_groups"] or item["expected_rises"] != item["observed_rises"]
                or item["min_peak"]["volts"] < round(.9 * report["supply_v"], 5)
                or item["max_reset"]["volts"] >= round(.1 * report["supply_v"], 5)
                or min(item["width_ps"]) <= 0):
            raise ValueError(f"incomplete or weak internal pulses in {family}")
        counts[family] = item["observed_rises"]
    return dict(max_clock_slew_ps=maximum, clock_slew_limit_ps=limit, pulse_counts=counts)


def qualify(run, args, graph, logic, route, rows):
    out = run.out
    with run.stage("evaluate") as stage:
        if args.auto:
            def trial(*timing):
                return simulate(run, args, graph, route, rows, timing)

            search = dict(periods=args.periods, duties=args.duties or [500], offsets=args.offsets or [70],
                          recovery=0 if args.duties or args.offsets else 2, screen=duty.screen)
            declared = operating.policy(args.corner, logic, **search)
            predict.freeze(out / "schedule.json", declared)
            ledger, plan, first = operating.search(args.corner, logic, rows, trial, **search)
            if ledger["policy_sha256"] != declared["policy_sha256"]:
                raise ValueError("timing policy changed during training")
            predict.freeze(out / "selection.json", ledger)
            stage.update(selection_sha256=digest(out / "selection.json"), attempts=len(ledger["attempts"]))
            if plan is None:
                raise ValueError("no training candidate passed, see selection.json")
            timing = tuple(ledger[k] for k in ("period_ps", "high_ps", "offset_ps", "tail_cycles"))
            folder = "training_%d_%d_%d" % timing[:3]
        else:
            timing = args.period, None, 70, 5
            train, first = simulate(run, args, graph, route, rows, timing)
            plan = dict(training=train, prediction=predict.prediction(train))
            folder = "training"
        stage.update(folder=folder, period_ps=timing[0], results_sha256=digest(out / folder / "results.json"))
    if args.stop_after == "evaluate":
        return

    with run.stage("train") as stage:
        predict.freeze(out / "plan.json", plan)
        code, delay = plan["prediction"]["code"], plan["prediction"]["delay_ps"]
        check = predict.qualify(plan["training"], first, code)
        stage.update(code=code, delay_ps=delay, check=check, plan_sha256=digest(out / "plan.json"))
        if not check["ok"] or None in plan["training"]["q"]:
            raise ValueError(f"training rejected {check}, see plan.json and {folder}/results.json")
        run.record["training"] = metrics(out / folder)
        print(f"Frozen read code {code} at {delay} ps", flush=True)
    if args.stop_after == "train":
        return
    holdout(run, args, graph, route)


def holdout(run, args, graph, route):
    out = run.out
    with run.stage("holdout") as stage:
        history = run.record["stages"]
        plan = read(out / "plan.json")
        if digest(out / "plan.json") != history["train"]["plan_sha256"]:
            raise ValueError("changed training plan")
        folder = history["evaluate"]["folder"]
        if digest(out / folder / "results.json") != history["evaluate"]["results_sha256"]:
            raise ValueError("changed electrical report")
        first = predict.certificate(out / folder / "results.json")
        code, delay = plan["prediction"]["code"], plan["prediction"]["delay_ps"]
        timing = args.period, None, 70, 5
        if args.auto:
            ledger = read(out / "selection.json")
            if digest(out / "selection.json") != history["evaluate"]["selection_sha256"]:
                raise ValueError("changed launch selection")
            timing = tuple(ledger[k] for k in ("period_ps", "high_ps", "offset_ps", "tail_cycles"))
        held = stimulus(run, args, graph, holdout=True)
        if not set(plan["training"]["words"]).isdisjoint(x for x, y in held):
            raise ValueError("holdout repeats training inputs")
        challenge, second = simulate(run, args, graph, route, held, timing, delay=delay)
        if read(out / "plan.json") != plan or (args.auto and read(out / "selection.json") != ledger):
            raise ValueError("timing selection changed during the holdout")
        reports = [first, second]
        outcome = predict.audit(plan, challenge, reports)
        predict.freeze(out / "audit.json", dict(challenge=challenge, reports=reports, outcome=outcome))
        stage.update(outcome=outcome, audit_sha256=digest(out / "audit.json"))
        if outcome["release_code"] is None or outcome["release_code"] != code:
            raise ValueError(f"frozen read rejected {outcome}, see audit.json")

        summary = dict(run.record["design"], policy_sha256=run.record["policy_sha256"],
                       graph_sha256=run.record["graph_sha256"], spef_sha256=run.record.get("spef_sha256"),
                       corner=args.corner, wiring="coupled SPEF" if route else "ideal with lumped loads",
                       energy_interval="VDD from startup through drain",
                       period_ps=timing[0], high_ps=timing[1] or timing[0]/2, offset_ps=timing[2],
                       read_ps=delay, release_code=code, reserve_ps=[c["reserve_ps"] for c in outcome["checks"]],
                       training=metrics(out / folder), holdout=metrics(out / "holdout"))
        write(out / "summary.json", summary)
        print(f"PASS {summary['top']} at {args.corner.upper()}, {timing[0]} ps, {summary['wiring']}, "
              f"minimum Q reserve {min(summary['reserve_ps']):.3f} ps. See {out / 'summary.json'}")


def registered(run, args, graph, logic, route, rows, source=None):
    """Measure one common capture edge for the added HD banks."""
    from surfing.compile_io import schedule

    @contextmanager
    def lock():
        path = PHYSICAL / "build/surfing/spice.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            yield

    work = run.out / "registered"
    complete = args.stop_after == "holdout"

    def verify_training():
        frozen = read(work / "frozen.json")
        wires = frozen["annotation"]
        if (frozen["corner"] != args.corner or frozen["training"]["graph_sha256"] != run.record["graph_sha256"]
                or wires["mode"] != ("extracted" if route else "estimated")
                or wires["coupled"] != bool(route) or wires.get("spef_sha256") != run.record.get("spef_sha256")):
            raise ValueError("registered capture differs from the selected hardware or corner")
        return frozen

    def challenge():
        verify_training()
        return stimulus(run, args, graph, holdout=True)

    with run.stage("registered") as stage:
        options = dict(corner=args.corner, route=route, folded=not args.tight, weak=args.weak, period=args.period,
                       max_trials=(args.max_trials or 3) if args.auto else 1,
                       holdout=challenge if complete else None, require_disjoint=True,
                       balance=args.balance, lock=lock)
        if source:
            from surfing.compile_io import replay
            plan = replay.resume(logic, rows, work, source, **options)
        else:
            plan = schedule.select(logic, rows, work, **options)
        stage.update(schedule_sha256=digest(work / "schedule.json"), attempts=len(plan["trials"]),
                     selected=plan["selected"], errors=plan["errors"])
        if not plan["passed"] or plan["errors"] or not plan["selected"]:
            raise ValueError(f"registered timing rejected, see {work / 'schedule.json'}")
        if digest(work / "frozen.json") != plan["frozen_sha256"]:
            raise ValueError("registered schedule changed")
        frozen = verify_training()
        if plan["selected"] != frozen["schedule"] or plan["trials"][-1] != frozen["training"]:
            raise ValueError("registered selection changed")
        summary = dict(run.record["design"], **plan["selected"], corner=args.corner,
                       policy_sha256=run.record["policy_sha256"], graph_sha256=run.record["graph_sha256"],
                       spef_sha256=run.record.get("spef_sha256"), wiring="coupled SPEF" if route else "estimated",
                       energy_interval="VDD from startup through clocked drain")
        trials = {"training": plan["trials"][-1]}
        if complete:
            trials["holdout"] = plan["holdout"]
        for role, trial in trials.items():
            folder = work / trial["path"]
            report = read(folder / "results.json")
            n = report["useful"]
            measured = list(zip(report["source"]["words"][:n], report["expected"][:n], strict=True))
            profile = "weak" if args.weak else "tight" if args.tight else "folded"
            if (not trial["passed"] or trial["graph_sha256"] != summary["graph_sha256"]
                    or report["profile"] != profile or report["graph_sha256"] != summary["graph_sha256"]
                    or any(trial[key] != val for key, val in plan["selected"].items())
                    or measured != vectors(run.out / f"{role}.hex")
                    or not report["drivers"]["passed"] or report["annotation"] != frozen["annotation"]
                    or digest(folder / "results.json") != trial["results_sha256"]):
                raise ValueError(f"{role} differs from frozen registered circuit or schedule")
            summary[role] = dict(metrics(folder), **clock_metrics(report), capture_margin_ps=report["output"]["margin_ps"],
                                 launch_slack_ps=report["launch"]["slack_ps"],
                                 drain_clocks=len(report["source"]["words"]) - n)
        run.record["training"] = summary["training"]
        if not complete:
            return
        write(run.out / "summary.json", summary)
        print(f"PASS {summary['top']} captured after {summary['cycles']} edges at {summary['period_ps']} ps")
