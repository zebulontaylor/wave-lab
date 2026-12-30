# Choose a margin for the compact dot product

Run from `wave-lab` with the [Waveflow prerequisites](../README.md#set-up-and-check-the-inputs).
To rebuild the 99-cell delay plan and require 50 ps of slack after
variation, run

```sh
python3 -B scripts/waveflow.py --benchmark dot4compact --robust --replay --margin-ps 50
```

Look for `dot4compact/selected/settings.json` and `dot4compact/comparison.json`
in the printed build directory. The selected route uses the same data
and clock cells at all three corners. The external source changes period
and the controller selects a strobe code before the burst.

| Setting | TT period | FF period | SS period | TT / FF / SS minimum slack | Cell area |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original, nominal | 2.00 ns | 1.30 ns | 8.60 ns | 12.993 / 0.974 / 25.176 ps | 3400 µm² |
| ±5%, 25 ps reserve | 2.44 ns | 1.67 ns | 10.54 ns | 31.550 / 40.210 / 40.112 ps | 3531 µm² |
| ±5%, 50 ps reserve | 2.45 ns | 1.71 ns | 10.55 ns | 51.550 / 54.638 / 60.112 ps | 3531 µm² |

The last two rows use the same [physical plan](plan.json) and routed
strobe. The 50 ps setting uses codes 4 / 0 / 0. It costs 10 ps at TT,
40 ps at FF and 10 ps at SS over the fastest passing settings. Area
includes the clock tree and strobe and excludes the external source,
sensor, controller and filler. TT is 25 °C at 1.80 V, FF is −40 °C at
1.95 V and SS is −40 °C at 1.40 V. These are three separate calibrated
operating points on the same SKY130 HD implementation.

## How close the search got

The [incremental planner](../../../../wave-eda/balance/incremental.md)
uses early and late path delays and accounts for the next transition
canceling a pending output. The saved plan came from a 2450 ps TT limit
on the unedited compact route, with an extra planning allowance of 3%
of the unpadded period floor. The [joint clock analysis](../../../../wave-physical/strobe/integrate/README.md)
then measured the routed delays and enumerated every code and every 10 ps
step up to 25.6 ns. The original 2 ns result used a 100 ps grid. On that
coarser grid the 25 ps reserve requires 2.50 / 1.70 / 10.60 ns.

For a new search, omit `--replay`. A three-round search with
`--time-limit 20` and the default 25 ps reserve reached 2.54 / 1.70 /
10.84 ns. In a separate trial a 2.30 ns estimate reached 2.39 ns TT
after routing, but its best SS setting missed pulse separation by
144.595 ps. The physical search is time limited. Replaying the saved
plan avoids depending on which integer solutions finish first.

## What the checks cover

The [timing table](settings.json) records the 25 ps setting and extracted
constraints for all eight codes. The ±5% model varies data cells, wires
and the two strobe paths. It includes 20 ps timing uncertainty, 20 ps
additional differential skew, 5 ps jitter and 1000 ppm drift. Sensor and
I/O timing must also pass. Reprogramming the original layout at ±5%
still leaves best-case FF and SS margins of −23.973 and −353.541 ps.
With a narrower ±2% bound the original layout passed at 2.14 / 1.43 /
9.22 ns with a 25 ps reserve.

The three rows in the table use the same 10,000 arithmetic words per
corner. CAE VCS checked two-cycle capture with nominal corner SDF.
See the [original](control.txt), [25 ps](fast.txt) and [50 ps](reserve.txt)
summaries. The [CPU stress replay](../../../../wave-eda/width/STRESS.md)
adds deterministic delay changes and four seeded per-instance fields.
Each setting covers 13 profiles × 3 corners × 10,000 words × 10 bits.
Both new programs had zero wrong samples or aperture violations. With
slow data, short periods and opposing strobe shifts, the original program
had 158 / 884 / 56 wrong bits. The [results](results.json) store
`[sample_errors, aperture_errors]` per profile. These are digital checks
under assumed bounds. They do not establish silicon yield or analog
pulse behavior.

Run `python3 -B reports/waveflow/variation/check.py` to recompute the two
clock choices from the saved constraints and check the evidence. Use
`--retime build/waveflow_ID/dot4compact --margin-ps 25` with
`scripts/waveflow.py` to try the faster settings on a replayed design.
