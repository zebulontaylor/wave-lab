# Two register banks in the SKY130 dot product

The [bench](bench.py) inserts a bank after each of levels 5 and 10 in
the [15-level dot product](../../../../wave-physical/surfing/tile/README.md).
Each of the 40 first-bank bits and 15 second-bank bits passes through
`surf_rx`, a positive-edge `dfxtp_1` and `surf_tx`. The next level
uses only the new rails. The receiver inputs have 3 fF of added load,
the receiver output has 6 fF and the flop output and each new rail
have 1 fF each.

The [directed burst](../dot/bench.py) launches eight words 1,000 ps
apart at TT, 1.8 V and 25 °C. The ideal capture clocks rise 1,250 and
2,500 ps after each input edge. A separate ideal clock starts each
new [tapered spine](../../../../wave-physical/surfing/pulses/sizing.py)
170 ps after capture. All three spines have one TX tap and five
logic taps by default. The 40 transmitters share one tap through two
20-transmitter trees. A single tree serves the 15 transmitters.
The output SR latches are sampled 4,000 ps after each input edge.

## Default capture phases

All three [default runs](summary.csv) failed the first-bank timing
check. In each run, all 320 command pulses reached half supply.
Across the three runs their peaks ranged from 1.54793 to 1.57335 V,
below the 1.62 V requirement. The data and register checks below
use the measured crossing times to locate additional faults.

| FAST setting | Bad rail events | Wrong sums | L5 setup slack (ps) | L10 setup slack (ps) | Minimum overlap at XOR 474 (ps) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Off | 3 | 2 | 140.5 | −54.5 | 55.188 |
| Full | 0 | 0 | 220.5 | 40.5 | 113.508 |
| Logic | 0 | 0 | 195.5 | 25.5 | 110.167 |

With FAST off, gate 395 reached 1.61923 V on launch 5. The
[last XOR](xor.csv) missed launch 2 and produced a runt on launch 6.
Bit 8 stayed high on both reads, giving 505 and 504 in place of
249 and 248. All 440 relaunch data pulses passed in each run.
The [timing table](timing.csv) records the weak command pulses
separately from those rail events.

## Run the comparison

From `wave-lab`, use Python 3.10+ and ngspice with KLU. The model
loader fetches the pinned SKY130 files on first use.

```sh
python3 -B -m unittest discover -s reports/dispersion/banks
python3 -B reports/dispersion/banks/bench.py off full logic
```

The offline tests check the saved evidence and exercise the checker
with synthetic signals. The second command runs
the three transients sequentially with a maximum step of 5 ps.
`off` grounds all 452 data FAST pins and keeps the timing trees
loaded with 3 fF at each disconnected pin. `full` drives every
FAST pin. `logic` drives only the 238 AND, XOR and majority gates.
All modes use the same TX timing.

Use `--cuts 4 9 --phases 1150 2450` to change the two internal
levels and the capture offsets in ps from the original input edge.
Use `--step 2.5` for a finer transient. The first printed path is
the fresh `build/dispersion-banks-*/` directory. Pass that path to
`--out` to reuse completed traces with matching decks and models.
The command exits with status 1 if any mode fails a measurement.

## Adjust transmitter timing

The first bank drives four branch inverters from one tap. Use
`--tx-drive 4.8` to double that tap’s output inverter widths to
4.8 µm NMOS and 9.6 µm PMOS. This option applies to each bank
with more than 32 transmitters.

```sh
python3 -B reports/dispersion/banks/bench.py off full logic --tx-drive 4.8 --phases 1170 2550
python3 -B reports/dispersion/banks/bench.py off --tx-drive 4.8 --phases 1170 2550 --skew 419 420 40
```

The second command starts a separate ideal clock 40 ps after the
second restart. Its three-tap replica and TX tree drive only the
transmitters at gates 419 and 420. The original tree retains a 6 fF
dummy load at each disconnected pin. Both bits feed the early input
of the final XOR, gate 474. Check the measured input overlap in
`joins.csv` because the extra tree adds its own propagation delay.
The ideal source assumes an available clock phase with zero jitter.

## Read the results

Each case directory contains the deck, models, log and binary trace.
`results.json` reports stored sums, the first bad event and each
bank’s setup, hold, clock and TX margins against the
[synchronous timing budgets](../../../../wave-physical/surfing/sync/README.md#capture-checks).
The [dot checker](../dot/analyze.py) compares each D and Q with
the expected bit and checks transitions, slew and TX stability.
A passing default run also requires 4,312 correct rail events
across the inputs, gates and both relaunches, plus eight correct
stored sums and matching SR transitions.

For a case with complete timing pulses, use `levels.csv` to find the first failing level and
`pulses.csv.gz` to locate the gate and launch. `complete` tracks
rail validity through each level and `banks_ok` tracks the register
checks through each relaunch. In `joins.csv`, follow the first bad
arithmetic event back to its input skew and overlap at half supply.
Timing offsets are relative to the input edge for the same word.

## Recheck the saved transients

From `wave-lab`, pass the completed build directory to the
[archive script](archive.py). The first command checks the three
default cases. The second also includes the four runs with stronger
TX taps. Replace the paths with the directories printed by the bench.

```sh
python3 -B reports/dispersion/banks/archive.py build/dispersion-banks-twocuts --out reports/dispersion/banks
python3 -B reports/dispersion/banks/archive.py build/dispersion-banks-twocuts --strengthened build/dispersion-banks-strengthened --out reports/dispersion/banks
```

The script checks the deck, models and waveform hashes and reproduces
each original verdict offline. A command that crosses half supply but
peaks below 1.62 V still identifies its launch. The archive records the
failure and continues checking the data, both banks and the stored sums.
It reports dispersion only through the last complete level.
In the archive's `levels.csv`, `bank_ok` gives the local register
verdict and `complete` includes all preceding checks.

Use `summary.csv` to compare the verdicts, counts and timing margins.
`timing.csv` gives the pulse count, amplitude range and width range
at each tap and leaf. `xor.csv` records the inputs to gate 474 on
all eight launches and any other arithmetic gate with a failed output.
