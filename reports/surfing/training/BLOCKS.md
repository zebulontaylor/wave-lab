# Select a phase on another arithmetic block

Supply consecutive inputs and the exact expected output words for a
fixed launch period. Each result bit must toggle in the training burst.
Reserve a second burst with no shared input words for a blind test.
Different operands can have the same answer. A holdout with a repeated
training preamble can veto a code, but cannot qualify it by itself.

When the launch period is also unknown, start with
[automatic operating point selection](AUTOMATIC.md). The following
commands isolate the read search at a supplied period.

## Run the selector

Use the [emitter](../../../../wave-physical/surfing/compile/emit.py)
and the [input generator](../../../../wave-eda/surfing/lower/examples.py)
to produce the two transients. Each folder needs `run.sp`, `meta.json`
with sample count and digest, and `trace.raw`. To cover unknown latency
the CLI scans 0.5 through 4.5 periods in 1/64-period steps. Leave at
least 4.5 periods after the final launch. The same [timing margins](README.md#startup-sequence)
apply at each width. For a six-word burst this would take 1,542 launches
plus resets and drains if measured one phase per repetition.

Run these commands from `wave-lab` with `runs` pointing to the two
simulation folders' parent directory. Use a new filename for each
experiment. Existing predictions are checked and never overwritten.

```sh
mkdir -p build/training
tool=reports/surfing/training/predict.py
top=add8_wave_tt
plan=build/training/$top.json
python3 -B "$tool" "$runs/$top" "$plan"
```

For the ideal-wire 720 ps adder run, expect code 141 and a delay of
1,586.25 ps. The [prediction](predictions/add8_wave_tt.json) depends on
the sampled comparison words. The first command never opens the analog
qualification report. To check the saved forecast, finish both
[electrical audits](../../../../wave-physical/surfing/compile/check.py)
and put `results.json` in each folder. Pass the prediction’s
`delay_ps` to [the holdout simulator](../../../../wave-physical/surfing/compile/__main__.py)
as `--read` so its audit checks that exact delay. Then run

```sh
python3 -B "$tool" "$runs/$top" "$plan" \
  --holdout "$runs/${top}_holdout" --save "build/training/${top}_audit.json"
```

A numeric `release_code` means that both bursts passed their electrical
audits, matched every result and met the read guard at the frozen phase.
A null value inhibits use. An evidence mismatch stops the command with
an error. A veto is a completed evaluation, so check `release_code`
before enabling a source. An ideal-wire result cannot authorize a routed layout.

## Blind trials from lowered RTL

The following ideal-wire cases use [disjoint six-word patterns](../../../../wave-eda/surfing/lower/examples.py)
from the lowered blocks. The digital search runs before the second
simulation's read time is set. Reserve is the distance to the closer
10%/90% Q boundary beyond the 20 ps allowance and strobe error. All
times are in ps.

| Block | Corner | Period | Code | Delay | Training reserve | Holdout reserve | Decision |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| [8-bit adder](predictions/add8_wave_tt_audit.json) | TT | 720 | 141 | 1,586.25 | +219.25 | +204.25 | Accept |
| [8-bit adder](predictions/add8_wave_ff_audit.json) | FF | 500 | 132 | 1,031.25 | +151.25 | +140.25 | Accept |
| [8-bit adder](predictions/add8_wave_ss_audit.json) | SS | 2,400 | 130 | 4,875 | +785 | +733 | Accept |
| [Four Hamming distances](predictions/small_hd_wave_tt_audit.json) | TT | 720 | 103 | 1,158.75 | +261.75 | +261.75 | Accept |
| [Four Hamming distances](predictions/small_hd_wave_ff_audit.json) | FF | 500 | 97 | 757.8125 | +177.6875 | +177.6875 | Accept |
| [Four Hamming distances](predictions/small_hd_wave_ss_audit.json) | SS | 2,400 | 97 | 3,637.5 | +963.5 | +963.5 | Accept |
| [Parity](predictions/parity_wave_tt_audit.json) | TT | 720 | 125 | 1,406.25 | +264.25 | +269.25 | Accept |
| [Optimized adder](predictions/opt_add8_wave_tt_audit.json) | TT | 720 | 143 | 1,608.75 | +191.75 | +171.75 | Accept |
| [Optimized distances](predictions/opt_small_hd_wave_tt_audit.json) | TT | 720 | 97 | 1,091.25 | +259.25 | +259.25 | Accept |
| [Optimized dot](predictions/opt_dot4_wave_tt_audit.json) | TT | 720 | 185 | 2,081.25 | +153.25 | +153.25 | Accept |

All rows above test phase selection at preset periods. They measure
six training launches and six disjoint launches each. The outputs
span one to ten bits. These trials do not establish maximum launch
rates or characterize extracted wires.

## Use a different source of digital samples

[search.train_words](search.py) takes a list of expected unsigned bus
values and a list of observations in phase order. Each observation is
the full series of sampled bus values, one integer per launch. Supply
the width and a consecutive range of phase codes in 1/64-period units.
The default range is 160 through 224 for the routed tile. For example,
from this directory, replay the saved adder sweep with no analog data.

```sh
python3 -B - <<'PY'
from pathlib import Path
import json
from search import train_words

row = json.loads(Path("predictions/add8_wave_tt.json").read_text())["training"]
observed = [[int(bus,16) for bus in sample] for sample in row["q"]]
print(train_words(720, row["expected"], observed, width=9, phases=range(32,289)))
PY
```

Expect `141`. To enable a code only after independent qualification,
call `select_words` with the same inputs and the set of approved
`(period_ps, code)` pairs for that circuit. A clipped sweep can return
a diagnostic proposal from `train_words`, but `select_words` rejects it.
The interface never searches neighboring codes after a veto.

## Folded dot

The [folded dot](../../../../wave-physical/surfing/folded_rc/) shows how
the two wire models affect training on the same logic. Its training
answers are 0, 900, 123, 552, 471 and 471. The second six-word burst
starts with the first two inputs again and then alternates 511 and 512.
Both cases use the 2.5–3.5 period sweep.

| Model | Period (ps) | Proposed code | Read (ps) | Carry reserve (ps) |
| --- | ---: | ---: | ---: | ---: |
| Distributed | 640 | 192 | 1,920 | +15.5 |
| Distributed | 680 | 183 | 1,944.375 | +39.875 |
| Flat | 680 | 189 | 2,008.125 | +27.625 |

The 680 ps predictions differ by 63.75 ps for the same data. Code 183
falls before the flat carry interval even without a guard. The two
extractions therefore need separate checks before any common phase can
be used. See [results.json](results.json) for the digital proposals,
per-model masks and their intersection in `folded_shared_680`.


Before the disjoint test, the two models independently proposed codes
183 and 189. On [eight new words](../../../../wave-physical/surfing/rc_crosscheck/challenge.py),
the distributed case leaves 29.875 ps of read reserve and the flat case
leaves 27.625 ps. The [peak check](RESET.md#check-the-high-pulse-on-the-same-pairs)
rejects both, so neither phase qualifies. The 640 ps case lacks a
disjoint test.
