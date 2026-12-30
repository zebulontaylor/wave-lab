"""Test the digital choice and independently check pulse and Q safety."""

from hashlib import sha256
from itertools import product
import json
import sys

if __package__:
    from . import extract, search
else:
    import extract
    import search

SURF = extract.PHYSICAL/"surfing"
RC = SURF/"compact_rc/evidence"
PVT = SURF/"routed_pvt"
TRANSFER = extract.PHYSICAL.parent/"wave-eda/surfing/transfer/routed"
# Lists name the original, unshifted bursts first. Additional words never
# influence the code trained on that first burst.
TRIALS = {
    "tile640_coupled": (),
    "tile650_coupled": ("tile650_extremes", "tile650_neighbor"),
    "tile680_coupled": ("tile680_heldout", "tile680_complement", "tile680_extremes", "tile680_directed"),
    "split": (),
    "ff_auto": (),
    "ff": (),
    "ss": (),
    "guide640_coupled": ("guide640_heldout", "guide640_complement", "guide640_extremes"),
    "guide_split": (),
    "guide_reverse": (),
    "guide_fast_clock": (),
    "guide660_coupled": ("guide660_extremes",),
    "guide_ff": (),
    "guide_ss": (),
    "routed_tt640": ("routed_carry640",),
    "routed_tt680": ("routed_carry680","challenge_distributed"),
    "folded_tt680_flat": ("folded_carry680_flat","challenge_flat"),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def trace(name, phase="q"):
    path = extract.SAMPLES/(name+".json")
    sample = extract.read(path)
    archive = RC if name.startswith(("tile", "guide6")) else PVT
    if name.startswith("routed_"):
        archive = SURF/"folded_rc/evidence"
    if name.startswith("challenge_"):
        report = extract.challenge_record(name)
        if name=="challenge_distributed":
            old = report["includes_sha256"].setdefault("and.spice",sample["and_sha256"])
            require(old == sample["and_sha256"], "changed shared model")
    elif name.startswith("folded_"):
        report = extract.flat_record(name)
    elif name.endswith(("_extremes", "_neighbor")):
        observed = extract.read(TRANSFER/f"{name}_observed.json")
        plan = extract.read(TRANSFER/f"{name}_plan.json")
        if name == "guide660_extremes":
            base = extract.read(TRANSFER/"guide640_extremes_observed.json")
        else:
            base = extract.read(RC/(name.rsplit("_",1)[0]+"_coupled.json"))
        require(plan["reference_sha256"] == base["samples_sha256"] and
                plan["deck_sha256"] == observed["deck_sha256"] and
                [int(word,16) for word in plan["words_hex"]] == sample["source"]["words"],
                f"{name} changed transfer context")
        report = dict(observed, **sample["circuit"], source=sample["source"],
                      common_q_bands_ps=observed["sampled_q_ps"])
    else:
        report = extract.read(archive/path.name)
    annotation = report["annotation"]
    require(all(sample[k] == report[k] for k in ("source","samples_sha256","deck_sha256")),
            f"{name} sample hash or source mismatch")
    require((annotation.get("coupled") or report.get("view")=="flat")
            and report["data_offset_ps"] == 70 and report["ramp_ps"] == 30
            and report["coverage"]["receivers"] in (10,40), f"{name} unsupported source or load")
    q = [None if burst is None else [int(bus,16) for bus in burst] for burst in sample[phase]]
    return report, q


def compatible(base, other):
    """Only compare a holdout to the same hardware, source clock and PVT."""
    a = base.get("reference",base["annotation"])
    b = other.get("reference",other["annotation"])
    return (base.get("view","distributed") == other.get("view","distributed")
            and all(a[k] == b[k] for k in ("graph_sha256","spef_sha256","route","ladder","profile"))
            and all(base[k] == other[k] for k in ("supply_v","temperature_c","corner","includes_sha256"))
            and all(base["source"][k] == other["source"][k] for k in ("rise_ps","period_ps"))
            and base.get("row_shift_mv",0) == other.get("row_shift_mv",0))


def check_at(report, observations, code):
    """Use the saved 10/90% windows only after the digital search is finished."""
    src = report["source"]
    delay = src["period_ps"]*code/search.STEPS
    guard = 20 + search.uncertainty(delay)
    answers = search.answers(src["words"],report["coverage"]["receivers"])
    require(answers, "unsupported operand packing")
    passed = observations[code-search.PHASES.start] == answers
    reserve = max((min(delay-a,b-delay)-guard for a,b in report["common_q_bands_ps"]), default=None)
    # A different fixed read can fail independently of this selected phase.
    other = sorted(set(report["errors"])-{"fixed_read"})
    return dict(delay_ps=delay, q_match=passed, other_failures=other,
                reserve_ps=None if reserve is None else round(reserve,6),
                safe_on_burst=passed and reserve is not None and reserve >= 0 and not other)


def identity(record):
    a = record.get("reference",record["annotation"])
    return (a["spef_sha256"],a["graph_sha256"],a["profile"],record.get("view","distributed"),
            record["source"]["rise_ps"],record["source"]["period_ps"])


def qualify(names):
    """Offline only. Intersect passing codes across bursts of the same layout at T."""
    masks, independent = {}, set()
    for name, tests in names.items():
        base, training = trace(name)
        key = identity(base)
        mask = masks.setdefault(key, set(search.PHASES))
        if None in training:
            mask.clear()
        for tag in (name, *tests):
            report, q = trace(tag)
            require(compatible(base,report), f"{tag} changed hardware or clock")
            # A directed replay can include the training prefix. It counts
            # against the safety intersection but does not prove independence.
            if set(base["source"]["words"]).isdisjoint(report["source"]["words"]):
                independent.add(key)
            mask.intersection_update(k for k in search.PHASES if check_at(report,q,k)["safe_on_burst"])
    return {key: {(key[-1],k) for k in mask} if key in independent else set()
            for key,mask in masks.items()}


def mixed(period, inputs, sweeps, mask, divisions, width=40):
    """Enumerate possible training decisions for three strobe times per word.

    Each code yields at most two distinguishable outcomes for the selector.
    A success is possible when each launch has a correct sampled word at
    some strobe. Any incorrect word suffices to demonstrate a failure.
    """
    expected = search.answers(inputs,width)
    choices = []
    for readings in zip(*sweeps, strict=True):
        if None in readings:
            choices.append([None])
            continue
        options = []
        if all(y in words for y,words in zip(expected,zip(*readings,strict=True),strict=True)):
            options.append(expected)
        bad = next((q for q in readings if q != expected), None)
        if bad is not None:
            options.append(bad)
        choices.append(options)
    choices = choices[::search.STEPS//divisions]
    require(sum(len(c)>1 for c in choices) <= 12, "too many ambiguous phase codes")
    outputs = {search.train(period,inputs,q,width=width,later=True,divisions=divisions)
               for q in product(*choices)}
    candidates = sorted(k for k in outputs if k is not None)
    accepted = [k for k in candidates if (period,k) in mask]
    return dict(candidates=candidates, accepted=accepted,
                can_inhibit=len(accepted) != len(outputs))


def evaluate(name, tests, allowed):
    base, q = trace(name)
    src = base["source"]
    inputs, period = src["words"], src["period_ps"]
    width = base["coverage"]["receivers"]
    expected = search.answers(inputs,width)
    valid = [k for k, obs in zip(search.PHASES, q, strict=True) if obs == expected]
    held_out = {test:trace(test) for test in tests}
    disjoint = [test for test,(report,_) in held_out.items()
                if set(inputs).isdisjoint(report["source"]["words"])]
    entries = {}
    for policy, later in (("middle",False),("later",True)):
        code = search.train(period, inputs, q, width=width, later=later)
        entries[policy] = dict(code=code, checks={})
        if code is None:
            continue
        checks = entries[policy]["checks"]
        checks[name] = check_at(base, q, code)
        for test,(other, readings) in held_out.items():
            checks[test] = check_at(other, readings, code)
    mask = allowed[identity(base)]
    output = search.select(period, inputs, q, mask, width=width)
    coarse = {}
    for n in (16,32):
        code = search.train(period, inputs, q[::search.STEPS//n], width=width, later=True, divisions=n)
        coarse[str(n)] = dict(code=code, allowed=code is not None and (period,code) in mask)
    stress = {}
    sweeps = [q]
    for shift in ("early","late"):
        _, sampled = trace(name, shift)
        sweeps.append(sampled)
        stress[shift] = dict(code=search.train(period, inputs, sampled, width=width, later=True),
                             released=search.select(period, inputs, sampled, mask, width=width))
    return dict(training=name, width=width, route=base["annotation"]["route"], period_ps=period,
                complete_codes=sum(obs is not None for obs in q), disjoint_bursts=disjoint,
                passing=valid, policies=entries, qualified=sorted(k for _,k in mask),
                release_code=output, shifted_training=stress, coarse=coarse,
                mixed={str(n):mixed(period, inputs, sweeps, mask, n, width) for n in (32,64)})


def replay():
    masks = qualify(TRIALS)
    data = [evaluate(name, tests, masks) for name, tests in TRIALS.items()]
    used = {name for base,tests in TRIALS.items() for name in (base, *tests)}
    files = [extract.SAMPLES/(name+'.json') for name in sorted(used)]
    joint = set.intersection(*(set(r["qualified"]) for r in data
                               if r["training"] in ("routed_tt680","folded_tt680_flat")))
    return dict(cases=data, folded_shared_680=sorted(joint), inputs={path.name:sha256(path.read_bytes()).hexdigest() for path in files})


if __name__ == "__main__":
    result = replay()
    for case in result["cases"]:
        print(case["training"], "release", case["release_code"])
        for policy, report in case["policies"].items():
            print(" ", policy, report["code"], [(row["delay_ps"],row["reserve_ps"],row["other_failures"])
                                                 for row in report["checks"].values()])
    path = extract.HERE/"results.json"
    if sys.argv[1:] == ["--save"]:
        path.write_text(json.dumps(result, indent=2, allow_nan=False)+"\n")
    elif result != extract.read(path):
        raise SystemExit("changed training selection or qualification")
