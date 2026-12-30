#!/usr/bin/env python3
"""Compile registered RTL into a surfing block and test one frozen read on fresh inputs."""

import argparse
from math import isfinite
from pathlib import Path
import subprocess
import sys

from surf_run import EDA, LAB, PHYSICAL, Run, digest, fresh, graph_digest, policy, read, region, write
from surf_sampling import PERIOD_PS, holdout, qualify, remeasure, stimulus

EXAMPLE = LAB / "examples/surf_block"
STAGES = ("policy", "graph", "place", "route", "screen", "evaluate", "train", "holdout")


def options(argv):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--example", action="store_true", help="use the Hamming distance RTL and bursts")
    p.add_argument("--manifest", type=Path, help="registered region JSON")
    p.add_argument("--top", help="top module for automatic manifest inference")
    p.add_argument("--rtl", type=Path, nargs="+", help="SystemVerilog sources")
    p.add_argument("--train", type=Path, help="packed hex input and expected output per line")
    p.add_argument("--holdout", type=Path, help="second burst with disjoint input words")
    p.add_argument("--auto-vectors", action="store_true", help="generate both bursts (default for custom RTL)")
    p.add_argument("--seed", type=int, help="training seed (default 1), holdout uses seed + 1")
    p.add_argument("--count", type=int, help="exact generated launch count per burst")
    p.add_argument("--auto", action="store_true", help="select mapping, schedule and launch timing")
    p.add_argument("--explore", action="store_true", help="rank proved graphs and train a bounded shortlist")
    p.add_argument("--budget", type=int, choices=range(1, 7), help="graphs promoted by --explore (default 2)")
    p.add_argument("--route-seconds", type=int, help="total OpenROAD time for --explore (default 1800 s)")
    p.add_argument("--max-area-um2", type=float, help="maximum cell area for --explore")
    p.add_argument("--max-energy-fj", type=float, help="maximum TT core estimate for --explore")
    p.add_argument("--max-measured-pj", type=float,
                   help="maximum measured pJ per useful launch in each --explore burst")
    p.add_argument("--max-depth", type=int, help="maximum logic depth for --explore")
    p.add_argument("--merge", action="store_true", help="merge identical launch flops")
    p.add_argument("--allow-bypass", action="store_true",
                   help="use pulse relays for direct registered copies alongside logic")
    p.add_argument("--optimize", action="store_true", help="enable arithmetic rewrites and relay sharing")
    p.add_argument("--mapper", choices=("generic", "arithmetic", "prefix", "prefix_product",
                                        "increment", "linear", "linear_grouped", "auto"))
    p.add_argument("--duplicate", action="store_true", help="compare extra transmitter pairs for high fanout")
    p.add_argument("--capture-lead", type=int, choices=(0, 1, 2), default=0,
                   help="allow final receiver inputs up to this many logic levels early with --duplicate")
    p.add_argument("--scheduler", choices=("balanced", "relay", "auto"))
    p.add_argument("--score", choices=("cells", "area", "timing", "energy"), help="graph ranking objective")
    family = p.add_mutually_exclusive_group()
    family.add_argument("--tight", action="store_true", help="use Tight cells instead of Folded")
    family.add_argument("--weak", action="store_true", help="use the weak-assist arithmetic library")
    p.add_argument("--registered", action="store_true", help="place and check clocked HD I/O banks")
    p.add_argument("--balance", action="store_true", help="balance a single registered input phase in --auto")
    p.add_argument("--max-trials", type=int, help="registered training limit with --auto (default 3)")
    p.add_argument("--placement", choices=("baseline", "optimized"))
    p.add_argument("--spread", action="store_true", help="compare a placement with less routing congestion")
    p.add_argument("--partition", action="store_true", help="compare a placement grouped by shared operands")
    p.add_argument("--utilization", type=float, default=.55, help="maximum row utilization")
    p.add_argument("--placement-seed", type=int, default=37)
    p.add_argument("--attempts", type=int, help="maximum placement and routing attempts")
    p.add_argument("--guides", action="store_true", help="repair guides before detailed routing")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--routed", action="store_true", help="run OpenROAD and use extracted coupled wires")
    mode.add_argument("--route", type=Path, help="reuse an audited layout without running OpenROAD")
    p.add_argument("--timeout", type=int, help="OpenROAD time limit in seconds")
    p.add_argument("--lock-timeout", type=int, help="OpenROAD queue time limit in seconds")
    p.add_argument("--stagnation", type=int, help="stop after N identical DRC marker sets (0 or at least 3)")
    p.add_argument("--drt-iterations", type=int, choices=range(1, 65), metavar="N",
                   help="bound detailed routing to 1–64 iterations")
    p.add_argument("--detour-limit-ff", type=float, help="reject long global routes above this load")
    p.add_argument("--assembly", action="store_true", help="assemble and check a routed GDS")
    p.add_argument("--corner", choices=PERIOD_PS, default="tt")
    p.add_argument("--period", type=int, metavar="PS",
                   help="fixed launch period or first trial with --registered --auto")
    p.add_argument("--periods", type=int, nargs="+", metavar="PS", help="periods for --auto")
    p.add_argument("--duties", type=int, nargs="+", help="high fractions in thousandths for --auto")
    p.add_argument("--offsets", type=int, nargs="+", metavar="PS", help="input phases for --auto")
    p.add_argument("--screen", action="store_true", help="also estimate training pulses before ngspice")
    p.add_argument("--stop-after", choices=STAGES, default="holdout")
    p.add_argument("--expect-policy", metavar="SHA256", help="require this policy before compiling")
    p.add_argument("--from-training", type=Path, help="verify a completed automatic training run and test new words")
    p.add_argument("--out", type=Path, help="new directory (default build/surf_block_*)")
    a = p.parse_args(argv)
    if a.from_training:
        reuse = argparse.ArgumentParser(allow_abbrev=False)
        reuse.add_argument("--from-training", type=Path)
        reuse.add_argument("--holdout", type=Path)
        reuse.add_argument("--expect-policy")
        reuse.add_argument("--out", type=Path)
        return reuse.parse_args(argv)
    if a.example:
        if a.manifest or a.rtl or a.train or a.holdout:
            p.error("--example supplies the RTL, manifest and bursts")
        a.manifest = EDA / "frontend/small_hd.json"
        a.rtl = [LAB.parent / "wave-array/rtl/small_hd.sv"]
        if not a.auto_vectors:
            a.train, a.holdout = EXAMPLE / "train.hex", EXAMPLE / "holdout.hex"
    if a.manifest and a.top:
        p.error("--top is only used when inferring a manifest")
    if a.stop_after != "policy" and not a.rtl:
        p.error("provide --rtl or use --example")
    if a.holdout and not a.train or a.train and not a.holdout and a.stop_after == "holdout":
        p.error("provide both --train and --holdout for a complete run")
    if a.train and (a.auto_vectors or a.seed is not None or a.count is not None):
        p.error("choose supplied vectors or generation")
    a.auto_vectors = not a.train
    a.seed = 1 if a.seed is None else a.seed
    if a.seed < 0 or (a.count is not None and a.count < 2):
        p.error("use a nonnegative seed and at least two launches")
    import surf_explore
    surf_explore.validate(p, a)
    a.mapper = a.mapper or ("auto" if a.auto else "generic")
    a.scheduler = a.scheduler or ("auto" if a.auto else "balanced")
    a.placement = a.placement or ("optimized" if a.auto else "baseline")
    if a.attempts is None:
        a.attempts = 3 if a.auto else 1
    if a.attempts < 1 or not 0 < a.utilization <= 1:
        p.error("provide positive --attempts and --utilization in (0, 1]")
    if a.registered and a.period is not None and a.period < 240:
        p.error("registered periods must be at least 240 ps")
    if a.auto and not a.registered and a.period is not None:
        p.error("use --periods for --auto")
    if not a.auto and (a.periods or a.duties or a.offsets):
        p.error("--periods, --duties and --offsets require --auto")
    if a.period is None and not a.auto:
        a.period = PERIOD_PS[a.corner]
    if a.stop_after == "route" and not a.route:
        a.routed = True
    if a.stop_after == "screen":
        a.screen = True
    if a.weak:
        if a.screen or a.assembly or a.score not in (None, "cells", "energy"):
            p.error("--weak supports cell or energy ranking, placement, routing and transient tests")
        if not a.explore:
            a.score = a.score or "cells"
    if a.registered and a.screen:
        p.error("pulse estimates require the unregistered interface")
    if a.stagnation and a.stagnation < 3:
        p.error("--stagnation needs zero or at least three iterations")
    if a.registered and (a.periods or a.duties or a.offsets):
        p.error("registered timing uses measured edge bounds instead of a supplied sweep")
    if a.balance and not (a.registered and a.auto):
        p.error("--balance requires --registered --auto")
    if a.capture_lead and not a.duplicate:
        p.error("--capture-lead requires --duplicate")
    if a.max_trials is not None and (not a.registered or not a.auto or a.max_trials < 1):
        p.error("use positive --max-trials with --registered --auto")
    if a.assembly and not (a.routed or a.route):
        p.error("--assembly requires --routed or --route")
    if a.detour_limit_ff is not None and (not isfinite(a.detour_limit_ff) or a.detour_limit_ff <= 0):
        p.error("--detour-limit-ff requires a finite positive load")
    if (any(v is not None for v in (a.timeout, a.lock_timeout, a.stagnation, a.drt_iterations, a.detour_limit_ff))
            or a.guides) and not a.routed:
        p.error("route limits and --guides require --routed")
    if a.route and a.stop_after == "place":
        p.error("use --stop-after route to verify an existing route")
    return a


def lower(run, args):
    with run.stage("graph") as stage:
        out = run.out
        manifest, sources = region(run, args)
        flags = ["--mapper", args.mapper, "--scheduler", args.scheduler]
        flags.extend(f"--{name}" for name in ("merge", "optimize", "duplicate") if getattr(args, name))
        if args.allow_bypass:
            flags.append("--allow-bypass")
        if args.score:
            score = "weak-energy" if args.weak and args.score == "energy" else args.score
            flags.extend(["--score", score])
        if args.capture_lead:
            flags.extend(["--capture-lead", str(args.capture_lead)])
        miter = out / "logic/surf_miter.sv"
        report = out / "mapping.json"
        run.call(EDA, "-m", "surfing.lower", manifest, *sources, "--out", miter.parent,
                 "--emit-rtl", miter, "--report", report, *flags)
        graph = miter.parent / (read(manifest)["top"] + ".json")
        logic = read(graph)
        run.record["graph_sha256"] = graph_digest(logic)
        choice = read(report)
        if (choice["graph_sha256"] != run.record["graph_sha256"] or
                not choice["proof"] or choice["proof"] == "failed"):
            raise ValueError("graph differs from the selected proof")
        stage.update(proof=choice["proof"], selected=choice["selected"], mapping_sha256=digest(report))
        run.record["design"] = dict(top=logic["name"], depth=logic["depth"], inputs=len(logic["launch"]),
                                    launch_rail_pairs=len(logic["inputs"]), capture_lead=logic.get("capture_lead", 0),
                                    outputs=len(logic["outputs"]), logic_cells=len(logic["nodes"]),
                                    relays=sum(n["op"] == "sbuf" for n in logic["nodes"]))
        stage.update(graph=str(graph), file_sha256=digest(graph), miter_sha256=digest(miter))
        return graph, logic


def layout(run, args, graph):
    routed = args.stop_after != "place" and (args.routed or args.route is not None)
    path = args.route.absolute() if args.route else run.out / "layout"
    with run.stage("route" if routed else "place") as stage:
        stage.update(folder=str(path), reused=args.route is not None)
        flags = ["--tight"] if args.tight else ["--weak"] if args.weak else []
        if args.route:
            flags.append("--check-hardware")
        else:
            flags.extend(["--utilization", str(args.utilization), "--seed", str(args.placement_seed),
                          "--attempts", str(args.attempts)])
            if args.placement == "optimized":
                flags.append("--optimize")
            if args.spread:
                flags.append("--spread")
            if args.partition:
                flags.append("--partition")
            if not routed:
                flags.append("--inputs-only")
            if args.guides:
                flags.append("--guides")
            for name in ("timeout", "lock_timeout", "stagnation", "drt_iterations", "detour_limit_ff"):
                if (value := getattr(args, name)) is not None:
                    flags.extend(["--" + name.replace("_", "-"), str(value)])
        # compile_route takes the shared lock itself for a new route.
        module = "surfing.compile_io.route" if args.registered else "surfing.compile_route"
        run.call(PHYSICAL, "-m", module, graph, run.out / "training.hex", path, *flags)
        plan = read(path / "preflight.json")
        stage.update(preflight_sha256=digest(path / "preflight.json"))
        if (path / "attempts.json").exists():
            stage.update(attempts=len(read(path / "attempts.json")["attempts"]))
        run.record["design"].update({k: plan[k] for k in ("profile", "physical_cells", "cell_area_um2",
                                                         "occupied_um2", "placed_core_area_um2")})
        singles, doubles = (plan["counts"].get(k, 0) for k in ("surf_tx", "surf_tx2"))
        if singles + 2*doubles != run.record["design"]["launch_rail_pairs"]:
            raise ValueError("placed transmitters differ from the proved launch bank")
        run.record["design"].update(transmitters=singles+doubles, dual_transmitters=doubles)
        if not routed:
            return None
        audit = read(path / "audit.json")
        if not audit["routed"] or audit["router_violations"] or not audit["annotation"]["coupled"]:
            raise ValueError("route incomplete or missing coupled extraction")
        run.record["spef_sha256"] = digest(path / "routed.spef")
        if run.record["spef_sha256"] != audit["annotation"]["spef_sha256"]:
            raise ValueError("SPEF changed after the route audit")
        stage.update(audit_sha256=digest(path / "audit.json"), routed_nets=audit["routed_nets"])
    if args.assembly:
        with run.stage("assembly") as stage:
            dest = run.out / "assembly"
            report = dest / "block/block.json"
            flags = ["--registered"] if args.registered else []
            try:
                run.call(PHYSICAL, "surfing/assembly/run.py", "--compiled", path,
                         "--out", dest, "--name", "block", *flags)
            finally:
                if report.is_file():
                    stage.update(sha256=digest(report), drc=read(report)["drc"])
            if not report.is_file():
                raise ValueError("missing assembly report")
            if stage["drc"]["magic"] or stage["drc"]["klayout_items"]:
                raise ValueError("unresolved design rules in the assembled layout")
    return path


def screen(run, args, graph, route):
    with run.stage("screen") as stage:
        result = run.out / "screen.json"
        flags = ["--tight"] if args.tight else []
        if route:
            flags.extend(["--route", route])
        else:
            flags.extend(["--route", run.out / "layout", "--estimated"])
        period = args.period or min(args.periods or [PERIOD_PS[args.corner]])
        run.call(EDA, "-m", "surfing.transfer.compiled", graph, run.out / "training.hex",
                 "--out", result, "--corner", args.corner, "--period", str(period), *flags)
        forecast = read(result)
        stage.update(period_ps=period, prediction=forecast["prediction"], sha256=digest(result),
                     model=forecast["layout"]["method"])
        if "topology" in forecast:
            stage["topology"] = forecast["topology"]
        if args.stop_after == "screen" and forecast["prediction"] != "pass":
            raise ValueError("estimate failed or inconclusive, see screen.json")


def resume(run, request):
    """Rebuild the proof and verify a frozen automatic run before reading new words."""
    source = request.from_training.absolute()
    run.record["training_run"] = str(source)
    with run.stage("policy"):
        old = read(source / "run.json")
        settings = read(source / "policy.json")["settings"]
        if old["status"] != "pass" or old["completed"] != "train" or not settings["auto"]:
            raise ValueError("expected a successful automatic --stop-after train run")
        if old.get("exploration"):
            from surf_explore import challenge
            run.record["policy_sha256"] = old["policy_sha256"]
    if old.get("exploration"):
        return challenge(run, source, request.holdout, request.expect_policy)
    with run.stage("binding"):
        if not settings["auto_vectors"] and request.holdout is None:
            raise ValueError("supply --holdout for externally supplied training vectors")
        stages = old["stages"]
        previous = Path(stages["route"]["folder"]) if "route" in stages else None
        args = argparse.Namespace(**settings, manifest=source / "manifest.json", stop_after="holdout",
                                  rtl=list(map(Path, stages["graph"]["rtl_sha256"])),
                                  route=previous if settings["reuse_route"] else None,
                                  train=source / "training.hex", holdout=request.holdout)
        write(run.out / "policy.json", policy(args))
        key = run.record["policy_sha256"] = digest(run.out / "policy.json")
        if (key != old["policy_sha256"] or key != digest(source / "policy.json") or
                (request.expect_policy and key != request.expect_policy)):
            raise ValueError("compiler policy or tool versions changed after training")
    graph, logic = lower(run, args)
    with run.stage("vectors"):
        proof = run.record["stages"]["graph"]
        if any(proof[k] != stages["graph"][k] for k in ("manifest_sha256", "rtl_sha256", "file_sha256",
                                                      "miter_sha256", "mapping_sha256")):
            raise ValueError("training and holdout require identical sources and proved logic")
        rows = stimulus(run, args, graph)
        if digest(run.out / "training.hex") != stages["vectors"]["vectors_sha256"]:
            raise ValueError("training vectors changed")
    args.route, args.routed, args.assembly = previous, False, False
    route = layout(run, args, graph)
    with run.stage("evaluate"):
        physical = "route" if route else "place"
        if (old.get("spef_sha256") != run.record.get("spef_sha256") or
                stages[physical].get("audit_sha256") != run.record["stages"][physical].get("audit_sha256") or
                stages[physical]["preflight_sha256"] != run.record["stages"][physical]["preflight_sha256"]):
            raise ValueError("layout differs from the training run")
        if args.registered:
            if digest(source / "registered/schedule.json") != stages["registered"]["schedule_sha256"]:
                raise ValueError("registered schedule changed after training")
        else:
            run.call(LAB, "reports/surfing/training/audit/check_run.py", source, "--training-only")
            remeasure(run, args, graph, route, rows, source, stages["evaluate"])
    if args.registered:
        from surf_sampling import registered
        return registered(run, args, graph, logic, route, rows, source / "registered")
    with run.stage("train") as stage:
        (run.out / "plan.json").write_bytes((source / "plan.json").read_bytes())
        stage.update(plan_sha256=stages["train"]["plan_sha256"], reused=True)
    holdout(run, args, graph, route)


def workflow(run, args):
    with run.stage("policy"):
        path = run.out / "policy.json"
        write(path, policy(args))
        key = run.record["policy_sha256"] = digest(path)
        if args.expect_policy and key != args.expect_policy:
            raise ValueError(f"changed compiler policy {key}, see {path}")
    if args.stop_after == "policy":
        print(f"Policy SHA-256 {key}")
        return
    graph, logic = lower(run, args)
    if args.stop_after == "graph":
        return
    with run.stage("vectors"):
        rows = stimulus(run, args, graph)
    route = layout(run, args, graph)
    if args.stop_after in ("place", "route"):
        return
    if args.screen:
        screen(run, args, graph, route)
        if args.stop_after == "screen":
            return
    if args.registered:
        from surf_sampling import registered
        registered(run, args, graph, logic, route, rows)
    else:
        qualify(run, args, graph, logic, route, rows)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = options(argv)
    try:
        run = Run(fresh(args.out), argv)
        if args.from_training:
            resume(run, args)
        elif args.explore:
            from surf_explore import explore
            explore(run, args)
        else:
            workflow(run, args)
        completed = "holdout" if args.from_training else args.stop_after
        run.record.update(status="pass", completed=completed)
        run.save()
        print(f"Completed {completed}. See {run.out / 'run.json'}")
        return 0
    except subprocess.CalledProcessError as error:
        print(f"Failed command {error}", file=sys.stderr)
        return error.returncode if error.returncode > 0 else 128 - error.returncode
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
