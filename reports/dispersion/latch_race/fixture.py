"""Recover the bit 4 pin history, interconnect and estimated ramps at SS."""

from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
PHYSICAL = HERE.parents[3] / "wave-physical"
sys.path.insert(0, str(PHYSICAL))
from pvt.replica import nldm
from surfing.reference import hd
from surfing.single_rail.spice import EXTRA, translate_latch

BUILD = PHYSICAL / "build"
TRIAL = BUILD / "trials/csax_latchleanpad/route/dot4csa_wave"
SS = "ss_n40C_1v40"
LIB = f"sky130_fd_sc_hd__{SS}.lib"
LOGS = {
    14300: ("9xdqUzs8", 1115, "0de3a8fca1be9bb5fe87f335cb2671381cef1d65f1c8bd02aaa2daa515c84b83",
            "f3f4863d51f05a7b264032eba273588c8da60166dd292034b5ce3c8b1abd70a4"),
    14700: ("0TzXX3X9", 1115, "1565752ebd5b8668efb6423cd33c0d0af7e39d0b96ff78a15dd6559af669259c",
            "11d727cb5cdd25fe208212f5b3c9337c737ee2e3d0a96109a784262ebcbe277d"),
    15100: ("oEMcRI5Y", 233, "bc064d543b1d282064bae8482754ba44c0fa0ebff92c2771eccd350b0151d7c3",
            "5182415f5e50dec897b249a1706427800fe56d884bd698ac6f4adb549f6644c9"),
}
GATE = BUILD / "gate/csax_latchleanpad"


def checked(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f"unexpected input at {path}")
    return raw.decode()


def stage_models(dest):
    """Use only local files and the same device translation as the single-rail bench."""
    models = {}
    for folder, cache in ((hd.sweep.HERE, hd.shared.CACHE), (hd.HERE, hd.CACHE)):
        for row in (folder / "models.sha256").read_text().splitlines():
            digest, name = row.split()
            name = Path(name).name
            if not ("__ss." in name or "__mismatch." in name or
                    name in ("lod.spice", hd.PREFIX + "dfxtp_1.spice")):
                continue
            checked(cache / name, digest)
            models[name] = digest
    latch = hd.PREFIX + "dlxtp_1.spice"
    models[latch] = EXTRA["dlxtp_1"]
    checked(hd.CACHE / latch, models[latch])
    hd.shared.stage(dest, "ss")
    geometry = json.loads((hd.HERE.parent / "area/hd.json").read_text())["cells"]
    latch_pins, latch_cell = translate_latch()
    flop_pins, flop_cell = hd.translate("dfxtp_1", geometry["dfxtp_1"])
    if (latch_pins != "D GATE VGND VNB VPB VPWR Q".split() or
            flop_pins != "CLK D VGND VNB VPB VPWR Q".split()):
        raise ValueError("unexpected storage pin order")
    (dest / "hd.spice").write_text("\n".join((hd.hvt_models("ss"), latch_cell, flop_cell)))
    return models


def history(period):
    """Keep integer fs until the local closing edge becomes the time origin."""
    run, launch, probe_hash, events_hash = LOGS[period]
    log = BUILD / "vcs" / f"run.{run}"
    probe = checked(log / f"ss_{period}_probe.log", probe_hash)
    trace = checked(log / f"ss_{period}_bit4_events.log", events_hash)
    sample, = re.findall(rf"^C (\d+) {launch} 0$", trace, re.M)
    sample = int(sample)
    events = []
    for row in probe.splitlines():
        kind, time, pin, bit = row.split()
        if kind == "P" and pin.startswith("store_4/") and sample-2*period*1000 < int(time) <= sample+1000:
            events.append((int(time), pin.split("/")[1], bit))
    previous, close = [t for t, pin, bit in events if pin == "GATE" and bit == "0"]
    events = [(t, pin, bit) for t, pin, bit in events if t > previous]
    opened, reopened = [t for t, pin, bit in events if pin == "GATE" and bit == "1"]
    rise, = [t for t, pin, bit in events if pin == "D" and bit == "1"]
    falls = [t for t, pin, bit in events if pin == "D" and bit == "0"]
    qlow, = [t for t, pin, bit in events if pin == "Q" and bit == "0"]
    qhigh = [t for t, pin, bit in events if pin == "Q" and bit == "1"]
    if f"D {qlow+62} 0" not in trace.splitlines() or any(
            f"D {t+63} 1" not in trace.splitlines() for t in qhigh):
        raise ValueError("inconsistent latch and receiver events")
    return dict(open=(opened-close)/1000, d_falls=[(t-close)/1000 for t in falls],
                d_rise=(rise-close)/1000, q_fall=(qlow-close)/1000,
                q_rises=[(t-close)/1000 for t in qhigh], sample=(sample-close)/1000,
                reopen=(reopened-close)/1000)


def wire(spef, name):
    """Read the routed net in fF and ohms. The SPEF excludes pin capacitance."""
    token, = re.findall(r"^(\*\d+) " + re.escape(name) + "$", spef, re.M)
    body = spef.split(f"\n*D_NET {token} ", 1)[1].split("\n*END", 1)[0]
    return body


def output_link(spef):
    body = wire(spef, "store_4_net")
    caps, resistors = body.split("\n*CAP\n")[1].split("\n*RES\n")
    names = dict(re.findall(r"^(\*\d+) (\w+)$", spef, re.M))
    pins = {}
    for row in caps.splitlines():
        _, pin, value = row.split()
        inst, port = pin.split(":")
        pins[names[inst] + "/" + port] = float(value)*1000
    _, driver, sink, resistance = resistors.split()
    if (names[driver.split(":")[0]], names[sink.split(":")[0]]) != ("store_4", "_506_"):
        raise ValueError("unexpected bit 4 link")
    return dict(q_ff=pins["store_4/Q"], d_ff=pins["_506_/D"], ohm=float(resistance),
                sum_ff=float(wire(spef, "sum[4]").splitlines()[0])*1000)


def ramp(lib, arcs, instance, cell, edge, load_ff):
    """Infer a driver input slew from the SDF delay at the estimated load."""
    block = arcs.split(f"(INSTANCE {instance})", 1)[1].split("(CELL", 1)[0]
    rise, fall = re.findall(r"\(([.\d]+):[.\d]+:[.\d]+\)", block)
    delay_ps = float(rise if edge else fall)*1000
    delay, slew = lib.arc[cell + ".A"][1][edge]
    values = [delay(x, load_ff) for x in delay.slew]
    if not values[0] < delay_ps < values[-1] or sorted(values) != values:
        raise ValueError(f"cannot invert {instance} delay")
    lo, hi = nldm.bracket(values, delay_ps)
    input_ps = delay.slew[lo] + hi*(delay.slew[lo+1]-delay.slew[lo])
    return round(slew(input_ps, load_ff), 3)


def fixture(lib_dir):
    trial = json.loads(checked(TRIAL / "storage.json",
                               "9a0801fd8d5f2a26242d6980cf24a5e89c51e6537d737054d9eaacdeb2b4299a"))
    hashes = trial["sha256"]
    spef = checked(TRIAL / "routed.spef", hashes["routed.spef"])
    if not all(unit in spef for unit in ("*C_UNIT 1 PF", "*R_UNIT 1 OHM", '"PIN_CAP NONE"')):
        raise ValueError("unexpected SPEF units")
    timing = trial["corners"][SS]["sha256"]
    arcs = checked(TRIAL / "storage" / SS / "arcs.sdf", timing["arcs.sdf"])
    checked(GATE / "ss.sdf", "750232de94016612cceee78dc0eccab17af5711b9966ca25cce6fa7b184d2416")
    path = lib_dir / LIB
    lib = nldm.Library(path, hashes[LIB], ["clkbuf_4", "clkdlybuf4s25_1"])
    text = path.read_text()

    def pin(cell, name):
        block = text.split(f'cell ("sky130_fd_sc_hd__{cell}")', 1)[1]
        return block.split(f'pin ("{name}")', 1)[1].split("\n        }", 1)[0]

    data = pin("dlxtp_1", "D")
    gate = pin("dlxtp_1", "GATE")
    clock = pin("dfxtp_1", "CLK")
    data_ff = 1000*float(wire(spef, "wp_delay_10_1_x").splitlines()[0])
    clock_ff = 1000*float(wire(spef, "clknet_2_1__leaf_clk").splitlines()[0])
    ramps = {}
    for edge, name in enumerate(("fall", "rise")):
        attr = name + "_capacitance"
        load = data_ff + nldm.number(data, attr)
        ramps["d_" + name] = ramp(lib, arcs, "wp_delay_10_1", "clkdlybuf4s25_1", edge, load)
        # The leaf drives 14 flop clocks, the latch gate and one dummy buffer.
        load = clock_ff + 14*nldm.number(clock, attr) + nldm.number(gate, attr)
        load += lib.cap["clkbuf_4.A"][edge]
        ramps["gate_" + name] = ramp(lib, arcs, "clkbuf_2_1__f_clk", "clkbuf_4", edge, load)
    return dict(events_ps={p: history(p) for p in LOGS}, slew_ps=ramps, link=output_link(spef),
                liberty_sha256=hashes[LIB], spef_sha256=hashes["routed.spef"],
                arcs_sha256=timing["arcs.sdf"])
