"""Compact, replayable archives of the CAE regression's machine-readable outputs."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
RV = LAB.parent / "wave-rv32"
ARCHIVE = HERE / "traces.tar.xz"
LATENCIES = (0, 1, 2, 3, 5)
FILES = ["programs.hex", "rv32_surf.json", "inputs.sha256", "checks.sha256"] + [
    f"rv32_surf_{n}.log" for n in LATENCIES]


def require(ok, explanation):
    if not ok:
        raise ValueError(explanation)


def archive(graph, pulses, retimed):
    payload = {key: (graph/key).read_bytes() for key in FILES}
    for path in (graph, pulses):
        require("PASS rv32_surf_tb traces complete" in (path/"simulation.log").read_text(),
                f"missing PASS in {path}")
        for key in ("programs.hex", "rv32_surf_0.log", "rv32_surf_3.log"):
            require(payload[key] == (path/key).read_bytes(), f"different uncut event stream in {key}")
    lines = (pulses/"simulation.log").read_text().splitlines()
    witnesses = [row for row in lines if row.startswith(("SURF_OVERLAP ", "SURF_PRE_RX "))]
    require(any(row.startswith("SURF_OVERLAP ") for row in witnesses), "missing overlap witness")
    meta = dict(graph=graph.name, pulse=pulses.name, witnesses=witnesses,
                simulation_sha256=sha256((pulses/"simulation.log").read_bytes()).hexdigest(),
                files={key:sha256(raw).hexdigest() for key,raw in payload.items()})
    # The retimed regression appends a ninth program. Compare the full shared
    # prefix, including waits, source selects and memory accesses, byte for byte.
    log = (retimed/"simulation.log").read_bytes()
    require(b"PASS rv32_surf_tb traces complete" in log, "missing retimed PASS")
    match = {}
    for latency in (1, 3):
        events = (retimed/f"rv32_retimed_{latency}.log").read_bytes()
        common, stop, _ = events.partition(b"program shadow\n")
        require(stop and common == payload[f"rv32_surf_{latency}.log"], "retimed event mismatch")
        match[latency] = sha256(common).hexdigest()
    meta["retimed"] = dict(run=retimed.name, matches=match,
                           rtl=sha256((retimed/"rv32_surf_retimed.sv").read_bytes()).hexdigest(),
                           simulation_sha256=sha256(log).hexdigest())
    payload["manifest.json"] = (json.dumps(meta, indent=2)+"\n").encode()
    # Fixed names, order, ownership and timestamps allow byte-for-byte reconstruction.
    blob = io.BytesIO()
    with tarfile.open(fileobj=blob, mode="w:xz", preset=3) as bundle:
        for name, raw in payload.items():
            header = tarfile.TarInfo(name)
            header.size = len(raw)
            bundle.addfile(header, io.BytesIO(raw))
    return blob.getvalue()


def read(raw):
    names = [*FILES, "manifest.json"]
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:xz") as bundle:
        require(bundle.getnames() == names and all(h.isfile() for h in bundle), "unexpected trace files")
        payload = {key: bundle.extractfile(key).read() for key in names}
    meta = json.loads(payload.pop("manifest.json"))
    require({k:sha256(v).hexdigest() for k,v in payload.items()} == meta["files"], "trace hash mismatch")
    return meta, payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("graph", type=Path)
    parser.add_argument("pulses", type=Path)
    parser.add_argument("-o", type=Path, default=ARCHIVE)
    for option in ("pre760", "calibrated", "ff", "retimed"):
        parser.add_argument("--"+option, type=Path, required=True)
    args = parser.parse_args()
    blob = archive(args.graph, args.pulses, args.retimed)
    meta, _ = read(blob)
    summaries = {}
    for variant, pulse in (("pulse", args.pre760), ("calibrated", args.calibrated), ("ff", args.ff)):
        raw = (pulse/"simulation.log").read_bytes()
        lines = raw.decode().splitlines()
        require("PASS rv32_surf_tb traces complete" in lines and
                "SURF_PRE_RX pre_rx_words=2" in lines, "missing calibrated pulse witness")
        marker, = [line for line in lines if line.startswith("SURF_OVERLAP ")]
        shared = {k:sha256((pulse/k).read_bytes()).hexdigest()
                  for k in ("programs.hex", "rv32_surf_0.log", "rv32_surf_3.log")}
        require(all(meta["files"][k] == v for k,v in shared.items()), "different programs")
        design = "ff" if variant == "ff" else "calibrated"
        rtl = sha256((pulse/f"rv32_surf_{design}.sv").read_bytes()).hexdigest()
        info = dict(run=pulse.name, shared=shared, rtl=rtl,
                    overlap=marker, simulation_sha256=sha256(raw).hexdigest())
        summaries[variant] = info
    for variant, info in summaries.items():
        (args.o.parent/f"{variant}.json").write_text(json.dumps(info, indent=2)+"\n")
    args.o.write_bytes(blob)
    print(args.o, sha256(blob).hexdigest())
