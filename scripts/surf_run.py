"""Keep each compiler run in a fresh directory with its command logs and stage results."""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
from time import monotonic

LAB = Path(__file__).resolve().parents[1]
EDA = LAB.parent / "wave-eda"
PHYSICAL = LAB.parent / "wave-physical"
PYTHON = (sys.executable, "-B")


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def graph_digest(graph):
    return sha256(json.dumps(graph, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def fresh(path):
    if path:
        path = path.absolute()
        path.mkdir(parents=True)
        return path
    (LAB / "build").mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="surf_block_", dir=LAB / "build"))


def region(run, args, eda=EDA):
    """Resolve the port contract once and bind the exact elaboration inputs."""
    manifest = run.out / "manifest.json"
    sources = [p.absolute() for p in args.rtl]
    if args.manifest:
        manifest.write_bytes(args.manifest.read_bytes())
    else:
        infer = ["--top", args.top] if args.top else []
        if args.merge:
            infer.append("--merge")
        if args.allow_bypass:
            infer.append("--allow-bypass")
        run.call(eda, "-m", "frontend.infer_region", "--out", manifest, *infer, *sources)
    run.row.update(manifest_sha256=digest(manifest), rtl_sha256={str(p): digest(p) for p in sources})
    return manifest, sources


class Run:
    def __init__(self, out, argv):
        self.out = out
        # Strip the previous destination so reruns never reuse a partial build.
        flags = [x for i, x in enumerate(argv) if x != "--out" and not x.startswith("--out=")
                 and not (i and argv[i-1] == "--out")]
        retry = shlex.join([*PYTHON, str(LAB / "scripts/surf_block.py"), *flags])
        self.record = dict(cwd=str(Path.cwd()), retry=retry, stages={}, status="running")
        print(f"Saving results in {out}", flush=True)

    def save(self):
        tmp = self.out / "run.tmp"
        write(tmp, self.record)
        tmp.replace(self.out / "run.json")

    @contextmanager
    def stage(self, name):
        self.name = name
        self.row = self.record["stages"][name] = dict(status="running")
        self.save()
        print(f"Starting {name}", flush=True)
        start = monotonic()
        try:
            yield self.row
        except (Exception, KeyboardInterrupt) as err:
            self.record.update(status="fail", failed_stage=name)
            self.row.update(status="fail", error=str(err) or type(err).__name__)
            raise
        else:
            self.row.update(status="pass")
        finally:
            self.row["elapsed_s"] = round(monotonic() - start, 3)
            self.save()

    def call(self, cwd, *args, lock=None, allow_rejection=False, capture=None, candidate=False):
        command = [*PYTHON, *args]
        if lock:
            lock.parent.mkdir(parents=True, exist_ok=True)
            command = ["flock", lock, *command]
        log = self.out / f"{self.name}.log"
        call = dict(cwd=str(cwd), command=shlex.join(map(str, command)), log=log.name)
        self.row.setdefault("commands", []).append(call)
        self.save()
        with log.open("a") as stream:
            print(call["command"], file=stream, flush=True)
            result = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE if capture else stream,
                                    stderr=stream if capture else subprocess.STDOUT)
        if capture:
            capture.write_bytes(result.stdout)
            call["output"] = str(capture)
        call["exit_code"] = result.returncode
        if result.returncode and not (allow_rejection and result.returncode == 1) and not candidate:
            print(log.read_text(errors="replace")[-1200:], file=sys.stderr)
            result.check_returncode()
        return result.returncode


def policy(args):
    """Fingerprint the decision rules and tools independently of the RTL and stimulus."""
    physical = PHYSICAL / "surfing"
    sources = [LAB / "scripts" / f"surf_{name}.py" for name in ("run", "sampling", "block")]
    sources.append(EDA / "frontend/check_wave.py")
    if (EDA / "frontend/infer_region.py").exists():
        sources.append(EDA / "frontend/infer_region.py")
    sources.extend(physical / name for name in (
        "models.sha256", "sweep.py", "compile_route/sweep.cpp", "compact_route/squeeze.cpp", "compact_route/squeeze.py",
        "compact_route/route.py", "compact_route/audit.py", "wires/route.tcl", "pre_rc/estimate.py",
        "pre_rc/inset.json", "compile_rc/sharing.json", "grouping/group.py", "grouping/place.py",
        "pack_rows/place.py", "extracted/network.py", "extracted/run.py", "extracted/check.py",
        "tile/run.py", "tile/trace.py", "tile/measure.py", "compact_rc/measure.py",
        "compact_wire/measure.py", "review/phase.py", "tree/tree.py", "pulses/chain.py"))
    folders = [LAB / "reports/surfing/training", EDA / "surfing/lower", EDA / "surfing/vectors",
               physical / "compile", physical / "compile_route", physical / "compile_rc", physical / "wires"]
    if args.screen or args.score == "timing":
        folders.append(EDA / "surfing/transfer/compiled")
        sources.append(EDA / "surfing/transfer/compiled/fitted.json")
    if args.assembly:
        folders.append(physical / "assembly")
    if args.duplicate:
        folders.append(physical / "compile_tx2")
    if args.registered:
        folders.extend([physical / "compile_io", physical / "registered_route"])
        sources.extend(physical / name for name in (
            "compile_io/clock_limits.json", "area/hd.json", "reference/hd.py", "reference/models.sha256",
            "registered_pvt/limits.py", "registered_pvt/tables.json", "sync/limits.json",
            "root_drive/drive.py", "readout/registered.py", "readout/connected.py"))
    if args.score == "energy" or args.explore:
        energy = EDA / "surfing/energy"
        folders.append(energy)
        sources.append(energy / ("weak_probes.json" if args.weak else "probes.json"))
    for folder in folders:
        sources.extend(p for p in folder.glob("*.py") if not p.name.startswith("test_"))
    family = "boost_power/weak" if args.weak else "autocell/tight" if args.tight else "cell_shrink/folded"
    for prefix in ("autocell/narrow", family):
        sources.extend(physical / (prefix + ext) for ext in (".spice", ".lef", ".json"))
    sources.extend(physical / f"compile/evidence/{top}_{args.corner}.json"
                   for top in ("add8_wave", "small_hd_wave"))
    versions = dict(python=platform.python_version())
    tools = {"yosys": "-V", "g++": "--version", "ngspice": "--version"}
    if args.routed:
        tools["openroad"] = "-version"
    for name, flag in tools.items():
        exe = shutil.which(os.environ.get("OPENROAD", name) if name == "openroad" else name)
        if exe:
            output = subprocess.check_output([exe, flag], text=True, stderr=subprocess.STDOUT)
            versions[name] = output.splitlines()[1 if name == "ngspice" else 0].strip("* ")
        else:
            versions[name] = None
    exclude = {"manifest", "rtl", "train", "holdout", "example", "route", "out", "stop_after",
               "expect_policy", "from_training", "top"}
    settings = {k: v for k, v in vars(args).items() if k not in exclude}
    settings["reuse_route"] = args.route is not None
    platform_files = {}
    if args.routed and os.getenv("SKY130HD"):
        for name in ("sky130hd.tlef", "sky130hd.vars", "sky130hd.tracks", "sky130hd.rcx_rules"):
            platform_files[name] = digest(Path(os.environ["SKY130HD"]) / name)
    if args.registered and os.getenv("SKY130HD"):
        name = "sky130hd_std_cell.lef"
        platform_files[name] = digest(Path(os.environ["SKY130HD"]) / name)
    return dict(settings=settings, versions=versions, platform_sha256=platform_files,
                sha256={str(p.relative_to(LAB.parent)): digest(p) for p in sorted(sources)})
