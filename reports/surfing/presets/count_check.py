"""Reconstruct the ring counter and classify its uncertain boundary decisions."""

from hashlib import sha256
import json

if __package__:
    from . import ring
else:
    import ring

probe = ring.probe


def classify(taps, rises):
    if not rises or any(not 0 < b-a < 2000 for a,b in zip(rises, rises[1:])):
        raise ValueError("missing oscillator pulse")
    code = 0 if taps["bad_taps"] else probe.decode(taps["last_ps"])
    low, count, high = ring.counts(rises)
    outcomes = {ring.permit(code,k) for k in range(low,high+1)}
    decision = "boundary" if len(outcomes) > 1 else ("allow" if outcomes == {2} else "stop")
    return dict(counts=[low,count,high], preliminary=code, decision=decision,
                selected=ring.permit(code, count))


def verify():
    original = json.loads((probe.HERE/"probe.json").read_text())
    taps = {tuple(r["pvt"][1:]):r["probe"] for r in original["trials"] if r["pvt"][0] == "tt"}
    data = json.loads((probe.HERE/"ring.json").read_text())
    if sha256(ring.IO.read_bytes()).hexdigest() != data["io_sha256"]:
        raise ValueError("changed NAND")
    result = {}
    for row in data["trials"]:
        pvt = row["vdd"], row["temperature_c"], row["shift_mv"]
        if pvt in result or sha256(ring.source(*pvt).encode()).hexdigest() != row["deck_sha256"]:
            raise ValueError("duplicate condition or changed ring schematic")
        if pvt in ring.HOLDOUT:
            test = row["tap"]
            deck = probe.deck(("tt", *pvt[:2]), 10000, 2)
            if sha256(deck.encode()).hexdigest() != test["deck_sha256"] or test["pulses"] != 24:
                raise ValueError("wrong isolated probe")
        else:
            test = taps[pvt[:2]]
        obs = result[pvt] = classify(test, row["rises_ps"])
        if pvt in ring.FIT:
            expected = "allow" if pvt[0] == 1.8 else "stop"
            if obs["decision"] != expected or obs["preliminary"] != 2:
                raise ValueError("ring failed to separate training conditions")
        print(f"TT {pvt[0]:.2f} V {pvt[1]:3} C {pvt[2]:+3} mV "
              f"{obs['counts']} code {obs['preliminary']} {obs['decision']}")
    if set(result) != set(ring.FIT+ring.HOLDOUT+ring.OFFSETS):
        raise ValueError("missing oscillator trial")
    return result


if __name__ == "__main__":
    verify()
