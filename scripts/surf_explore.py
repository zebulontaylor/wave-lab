"""Compare proved graphs, train a bounded shortlist and challenge one frozen decision."""

from math import floor, isfinite
from pathlib import Path

import surf_snapshot
from surf_run import digest, graph_digest, policy, read, region, write

RANK = "surfing.lower.explore"


def validate(parser, args):
    limits = (args.max_area_um2, args.max_energy_fj, args.max_depth, args.max_measured_pj)
    if not args.explore:
        if any(v is not None for v in (*limits, args.budget, args.route_seconds)):
            parser.error("search limits require --explore")
        return
    if args.stop_after in ("screen", "evaluate") or args.screen:
        parser.error("use --stop-after place or train with --explore")
    if (args.mapper or args.scheduler or args.score or args.duplicate or args.capture_lead or args.optimize
            or args.tight or args.placement or args.route or args.attempts):
        parser.error("--explore selects mapping, schedule and placement. Use --auto for overrides")
    if args.max_measured_pj is not None and args.stop_after not in ("policy", "train", "holdout"):
        parser.error("a measured energy limit requires training or holdout")
    args.auto, args.spread, args.attempts = True, True, 1
    args.balance = args.registered
    args.budget = 2 if args.budget is None else args.budget
    if args.route_seconds is not None and not (args.routed or args.stop_after == "route"):
        parser.error("--route-seconds requires --routed")
    args.route_seconds = args.route_seconds if args.route_seconds is not None else 1800
    if any(v is not None and (not isfinite(v) or v <= 0) for v in (*limits, args.route_seconds, args.timeout)):
        parser.error("use positive finite search limits")


def child(run, root, dest, flags, *, candidate=False):
    """Keep one compiler process per proof, placement or training experiment."""
    lab = root / "wave-lab"
    code = run.call(lab, "scripts/surf_block.py", *flags, "--out", dest, candidate=candidate)
    data = read(dest / "run.json")
    if (code == 0) != (data["status"] == "pass") or data["status"] not in ("pass", "fail"):
        raise ValueError(f"child status differs from exit code {code} in {dest}")
    if candidate and data["stages"].get("graph", {}).get("status") == "pass":
        inputs = run.record["stages"]["region"]
        if any(data["stages"]["graph"][k] != inputs[k] for k in ("manifest_sha256", "rtl_sha256")):
            raise ValueError("RTL or manifest changed between candidates")
    return data


def reason(folder, data):
    phase = data["failed_stage"]
    error = data["stages"][phase]["error"]
    log = folder / f"{phase}.log"
    if log.exists() and error.startswith("Command "):
        lines = log.read_text(errors="replace").strip().splitlines()
        if len(lines) > 1:
            error = lines[-1]
    return dict(status="rejected", stage=phase, reason=error[-500:])


def distinct_trials(report, unique):
    """Share a trial only for identical circuitry with an unused capture limit."""
    ranked, seen = [], {}
    for key in report["ranking"]:
        row = unique[key]
        graph = read(Path(row["graph"]))
        if graph_digest(graph) != key:
            raise ValueError("ranked graph changed before trial selection")
        # The ranker validates all output levels. With every output at full
        # depth this bound has no fanout, timing or placement effect. Compare
        # a private copy only. Proofs and replay still use the complete graph.
        if report["candidates"][key]["active_capture_lead"] == 0:
            graph.pop("capture_lead", None)
        hardware = graph_digest(graph)
        if hardware in seen:
            row.update(status="duplicate", same_as=seen[hardware], reason="inactive capture lead limit")
        else:
            seen[hardware] = row["label"]
            ranked.append(row)
    return ranked


def graphs(run, root, args, flags, plan, cone, region_flags):
    eda = root / "wave-eda"
    with run.stage("graph") as stage:
        # Several rules can lower to the same graph. Spend the physical budget once.
        entries, unique = [], {}
        stage.update(candidates=entries, family="affine" if cone["affine"] else "general")
        screened = set()
        for config in plan:
            label = config["label"]
            row = dict(config)
            entries.append(row)
            if ("linear_grouped" in config["flags"] and min(cone["inputs"], cone["outputs"]) < 2):
                row.update(status="inapplicable", reason="group sharing needs multiple inputs and outputs")
                continue
            folder = run.out / "graphs" / label
            data = child(run, root, folder, [*flags, *config["flags"], "--stop-after", "graph"], candidate=True)
            if data["status"] == "fail":
                row.update(reason(folder, data))
                continue
            key = data["graph_sha256"]
            graph = data["stages"]["graph"]
            row.update(graph_sha256=key, selected=graph["selected"], graph=graph["graph"])
            report = read(folder / "mapping.json")
            variants = [item for item in report["candidates"] if "graph_sha256" in item]
            screened.update(item["graph_sha256"] for item in variants)
            row.update(proof=graph["proof"], score=report["score"], screened=len(variants))
            if key in unique:
                row.update(status="duplicate", same_as=unique[key]["label"])
            else:
                row.update(status="proved")
                unique[key] = row
        stage.update(attempted=sum(r["status"] != "inapplicable" for r in entries),
                     distinct_before_launch_rewrite=len(screened), distinct_proved=len(unique))
        if not unique:
            raise ValueError("no graph passed its proof, see graph candidates in run.json")
        options = ["--registered"] if args.registered else []
        if args.weak:
            options.append("--weak")
        for name in ("max_area_um2", "max_energy_fj", "max_depth"):
            if value := getattr(args, name):
                options.extend(["--" + name.replace("_", "-"), str(value)])
        path = run.out / "ranking.json"
        verify = region_flags if cone["affine"] else []
        run.call(eda, "-m", RANK, "--require-proof", *options, *(r["graph"] for r in unique.values()),
                 *verify, capture=path)
        report = read(path)
        if cone["affine"] and report.get("affine") != cone:
            raise ValueError("final affine proof disagrees with the checked RTL")
        profile = "weak" if args.weak else "folded"
        if report["profile"] != profile or report["registered"] != args.registered:
            raise ValueError("ranking used a different arithmetic or boundary library")
        probe = digest(eda / "surfing/energy" / ("weak_probes.json" if args.weak else "probes.json"))
        stage.update(profile=profile, energy_model_sha256=probe)
        ranked = distinct_trials(report, unique)
        for key, row in unique.items():
            cost = report["candidates"][key]
            if cost["energy_model_sha256"] != probe:
                raise ValueError("ranking used different energy measurements")
            row.update(area_um2=cost["area_um2"], estimated_fj=cost["estimated_fj"], depth=cost["depth"],
                       boundary_area_um2=cost["boundary_area_um2"], physical_cells=cost["physical_cells"])
            if not cost["feasible"]:
                row.update(status="excluded", reasons=cost["reasons"])
            elif row in ranked[args.budget:]:
                row.update(status="outside_budget")
        stage.update(eligible=len(ranked), shortlist=[r["label"] for r in ranked[:args.budget]],
                     ranking_sha256=digest(path))
        if not ranked:
            raise ValueError("no proved graph meets the limits, see ranking.json")
        return ranked[:args.budget]


def trial_flags(args, training, stage, seconds):
    flags = ["--stop-after", stage, "--train", training, "--spread", "--attempts", "1",
             "--placement-seed", str(args.placement_seed), "--utilization", str(args.utilization)]
    if args.routed and stage != "place":
        flags.extend(["--routed", "--timeout", str(min(args.timeout or seconds, seconds))])
        if args.assembly:
            flags.append("--assembly")
        if args.guides:
            flags.append("--guides")
        for name in ("lock_timeout", "stagnation", "drt_iterations", "detour_limit_ff"):
            if (value := getattr(args, name)) is not None:
                flags.extend(["--" + name.replace("_", "-"), str(value)])
    for name in ("periods", "duties", "offsets"):
        if values := getattr(args, name):
            flags.extend(["--"+name, *map(str, values)])
    if args.max_trials:
        flags.extend(["--max-trials", str(args.max_trials)])
    if args.period is not None:
        flags.extend(["--period", str(args.period)])
    return flags


def energy_check(record, measured, limit):
    """Use the whole supply integral and the useful words, excluding drain clocks from the divisor."""
    used, energy = measured["launches"], measured["burst_energy_pj"]
    if type(used) is not int or used < 1 or not isfinite(energy) or energy <= 0:
        raise ValueError("invalid measured energy or useful launch count")
    actual = energy / used
    clocks = measured.get("clocks", used + measured.get("drain_clocks", 0))
    record["energy"] = dict(burst_pj=energy, launches=used, clocks=clocks,
                            pj_per_launch=actual, max_measured_pj=limit)
    if limit is not None and actual > limit:
        record.update(status="rejected", reason=f"{actual:.9g} pJ per useful launch exceeds {limit} pJ")
        return False
    return True


def check_comparison(report, settings):
    """Keep measured comparisons on one hardware profile and inside the training limit."""
    shared = report["shared"]
    profile = "weak" if settings.get("weak", False) else "folded"
    if (shared["profile"] != profile or shared["routed"] != settings["routed"]
            or shared["settings"]["registered"] != settings["registered"]):
        raise ValueError("measured comparison differs from the selected library, wiring or boundary")
    limit = settings.get("max_measured_pj")
    for trial in report["candidates"]:
        measured = trial["pj_per_launch"]
        if not isfinite(measured) or measured <= 0 or (limit is not None and measured > limit):
            raise ValueError("comparison includes a candidate outside the training energy limit")


def train(run, root, args, common, shortlist):
    target = "train" if args.stop_after == "holdout" else args.stop_after
    remaining = args.route_seconds
    with run.stage(target) as stage:
        entries = stage["candidates"] = []
        stage["partition"] = args.partition or any(r["physical_cells"] >= 1000 for r in shortlist)
        passed = []
        for row in shortlist:
            folder = run.out / "trials" / row["label"]
            item = dict(label=row["label"], path=str(folder), nominal_core_fj=row["estimated_fj"])
            entries.append(item)
            if floor(remaining) < 1:
                item.update(status="excluded", reason="route time budget exhausted")
                continue
            flags = [*common, *row["flags"], *trial_flags(args, run.out / "training.hex", target, floor(remaining))]
            if stage["partition"]:
                flags.append("--partition")
            data = child(run, root, folder, flags, candidate=True)
            if data.get("graph_sha256") != row["graph_sha256"]:
                raise ValueError(f"compiled graph changed before {target} in {folder}")
            if data["stages"]["vectors"]["vectors_sha256"] != run.record["stages"]["vectors"]["vectors_sha256"]:
                raise ValueError("training inputs changed across candidates")
            item.update(graph_sha256=data["graph_sha256"], run_sha256=digest(folder / "run.json"))
            execution = folder / "layout/execution.json"
            if execution.exists():
                item["solver_seconds"] = read(execution).get("openroad_seconds", 0)
                remaining -= item["solver_seconds"]
            if data["status"] == "fail":
                item.update(reason(folder, data))
                continue
            if data["completed"] != target:
                raise ValueError(f"incomplete {target} in {folder}")
            design = data["design"]
            item.update(status="pass", area_um2=design["cell_area_um2"])
            if (item["area_um2"] != row["area_um2"] or design["physical_cells"] != row["physical_cells"]
                    or design["occupied_um2"].get("boundary", 0) != row["boundary_area_um2"]
                    or design["profile"] != ("weak" if args.weak else "folded")):
                raise ValueError(f"placed cells differ from the ranked inventory in {folder}")
            if target == "train" and not energy_check(item, data["training"], args.max_measured_pj):
                continue
            passed.append(folder)
        if not passed:
            raise ValueError(f"no candidate passed {target}, see run.json and trials/")
        winner = passed[0]
        if target == "train":
            path = run.out / "comparison.json"
            run.call(root / "wave-physical", "-m", "surfing.compile_route.contenders", *passed, capture=path)
            comparison = read(path)
            check_comparison(comparison, vars(args))
            winner = passed[comparison["winner"]]
            stage["compared"] = [p.name for p in passed]
            stage["comparison_sha256"] = digest(path)
        stage["winner"] = winner.name
        return winner


def challenge(run, source, held, expect=None):
    """Verify the snapshot and winner before opening or generating any holdout."""
    root = source / "compiler"
    data = read(source / "run.json")
    signature = data["policy_sha256"]
    with run.stage("holdout") as stage:
        if (digest(source / "policy.json") != signature or (expect and expect != signature)
                or data["stages"]["train"]["choice_sha256"] != digest(source / "choice.json")):
            raise ValueError("changed exploration policy or choice")
        choice = read(source / "choice.json")
        declaration = read(source / "policy.json")
        if (choice["snapshot_sha256"] != declaration["snapshot_sha256"]
                or digest(source / "ranking.json") != data["stages"]["graph"]["ranking_sha256"]):
            raise ValueError("changed exploration snapshot or ranking")
        if ("affine_recipes" in declaration and
                digest(source / "preflight.json") != data["stages"]["region"]["preflight_sha256"]):
            raise ValueError("changed structural preflight")
        surf_snapshot.check(surf_snapshot.ROOT, root, choice["snapshot_sha256"])
        trained = data["stages"]["train"]
        paths = [source / "trials" / p for p in trained["compared"]]
        replay = run.out / "verified.json"
        run.call(root / "wave-physical", "-m", "surfing.compile_route.contenders", *paths, capture=replay)
        check_comparison(read(replay), declaration["settings"])
        if (digest(replay) != trained["comparison_sha256"]
                or digest(source / "comparison.json") != trained["comparison_sha256"]
                or paths[read(replay)["winner"]].name != choice["winner"]):
            raise ValueError("training no longer selects the same implementation")
        trial = source / "trials" / choice["winner"]
        if digest(trial / "run.json") != choice["run_sha256"]:
            raise ValueError("selected training run changed")
        if held is None:
            if not choice["generated"]:
                raise ValueError("provide --holdout for externally supplied training")
            graph = read(trial / "run.json")["stages"]["graph"]["graph"]
            held = run.out / "holdout.hex"
            flags = ["--count", str(choice["count"])] if choice["count"] else []
            run.call(root / "wave-eda", "-m", "surfing.vectors", graph, "--out", held,
                     "--seed", str(choice["seed"] + 1), "--holdout", trial / "training.hex", *flags)
        dest = run.out / "qualification"
        result = child(run, root, dest, ["--from-training", trial, "--expect-policy", choice["policy_sha256"],
                                         "--holdout", held.absolute()])
        if result["completed"] != "holdout" or result["graph_sha256"] != choice["graph_sha256"]:
            raise ValueError("challenge differs from the selected candidate")
        summary = read(dest / "summary.json")
        limit = declaration["settings"].get("max_measured_pj")
        if not energy_check(stage, summary["holdout"], limit):
            raise ValueError("holdout rejected, " + stage["reason"])
        selected = read(source / "ranking.json")["candidates"][choice["graph_sha256"]]
        summary.update(exploration_policy_sha256=signature, winner=choice["winner"],
                       nominal_core_fj=selected["estimated_fj"], max_measured_pj=limit)
        write(run.out / "summary.json", summary)
        stage.update(winner=choice["winner"], summary_sha256=digest(run.out / "summary.json"))


def explore(run, args):
    root = run.out / "compiler"
    with run.stage("policy") as stage:
        key = surf_snapshot.create(surf_snapshot.ROOT, root)
        library = ["--weak"] if args.weak else []
        declaration = dict(policy(args), snapshot_sha256=key)
        for name, options in (("recipes", []), ("affine_recipes", ["--affine"])):
            table = run.out / (name + ".json")
            run.call(root / "wave-eda", "-m", RANK, "--plan", *library, *options, capture=table)
            declaration[name] = read(table)
        write(run.out / "policy.json", declaration)
        signature = digest(run.out / "policy.json")
        run.record.update(exploration=True, policy_sha256=signature)
        stage.update(snapshot_sha256=key)
        if args.expect_policy and args.expect_policy != signature:
            raise ValueError(f"changed exploration policy {signature}")
        print(f"Exploration policy SHA-256 {signature}")
    if args.stop_after == "policy":
        return
    with run.stage("region") as stage:
        manifest, sources = region(run, args, root / "wave-eda")
        options = [flag for flag, enabled in (("--merge", args.merge), ("--allow-bypass", args.allow_bypass))
                   if enabled]
        region_flags = ["--region", manifest, *sources, *options]
        path = run.out / "preflight.json"
        run.call(root / "wave-eda", "-m", RANK, *region_flags, capture=path)
        cone = read(path)
        family = "affine_recipes" if cone["affine"] else "recipes"
        stage.update(preflight_sha256=digest(path), plan=family)
        plan = declaration[family]
    common = ["--auto", *library, "--corner", args.corner, "--manifest", manifest, "--rtl", *sources, *options]
    if args.registered:
        common.extend(["--registered", "--balance"])
    shortlist = graphs(run, root, args, common, plan, cone, region_flags)
    if args.stop_after == "graph":
        best = shortlist[0]
        print(f"Highest ranked graph is {best['selected']}, {best['physical_cells']} cells, "
              f"{best['area_um2']:.2f} µm², estimated TT core {best['estimated_fj']/1000:.3f} pJ per launch. "
              f"See {best['graph']}")
        return
    with run.stage("vectors") as stage:
        training = run.out / "training.hex"
        if args.train:
            training.write_bytes(args.train.read_bytes())
        else:
            count = ["--count", str(args.count)] if args.count else []
            run.call(root / "wave-eda", "-m", "surfing.vectors", shortlist[0]["graph"],
                     "--out", training, "--seed", str(args.seed), *count)
        stage["vectors_sha256"] = digest(training)
    winner = train(run, root, args, common, shortlist)
    data = read(winner / "run.json")
    run.record.update(design=data["design"], graph_sha256=data["graph_sha256"])
    choice = dict(winner=winner.name, run_sha256=digest(winner / "run.json"), snapshot_sha256=key,
                  graph_sha256=data["graph_sha256"], policy_sha256=data["policy_sha256"],
                  generated=args.auto_vectors, seed=args.seed, count=args.count)
    cost = read(run.out / "ranking.json")["candidates"][data["graph_sha256"]]
    choice.update(profile=data["design"]["profile"], nominal_core_fj=cost["estimated_fj"],
                  area_um2=cost["area_um2"], boundary_area_um2=cost["boundary_area_um2"])
    if "training" in data:
        choice["training"] = data["training"]
        if args.registered:
            choice["timing"] = data["stages"]["registered"]["selected"]
        else:
            selection = read(winner / "selection.json")
            choice["timing"] = {k: selection[k] for k in ("period_ps", "high_ps", "offset_ps", "delay_ps")}
    write(run.out / "choice.json", choice)
    run.row["choice_sha256"] = digest(run.out / "choice.json")
    run.save()
    print(f"Selected {winner}")
    if args.stop_after == "holdout":
        challenge(run, run.out, args.holdout)
