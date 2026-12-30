# Input overlap at the last dot4 XOR

In the [connected TT witness](../../../../wave-physical/surfing/tile/README.md#two-missed-pulses-at-the-typical-corner),
the last XOR for bit 8 misses two zero pulses. The repair advances the
timing chain and also changes the pulses coming from the preceding gates.
The [local replay](replay.py) drives the last XOR directly to separate these
effects. Each run starts with the same clear and includes all eight launches.

With the original waveforms, advancing input 466 by 20 ps restored both
zero pulses at every tested FAST phase. Advancing FAST alone left launch 6
below half supply throughout the phase sweep. The repaired data also
produced all eight correct outputs with FAST grounded at this cell.

The original inputs are two zero rails, `n464` and `n466`, at both failures.
The receiver stored a one on the preceding launch in each case. All times
below use the 0.9 V crossings at a 1.8 V supply. Phase is the FAST rise
minus the later input rise. Positive phase means FAST arrives last.

| Connected circuit | Launch | Original replay ID | Input overlap (ps) | FAST phase (ps) | Zero peak (V) | Bit 8 at read |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 2 | 104 | 44.886 | 67.518 | 0.874 | 1 |
| Original | 6 | 3552 | 39.930 | 70.038 | 0.604 | 1 |
| Repair | 2 | 104 | 96.193 | 19.504 | 1.895 | 0 |
| Repair | 6 | 3552 | 97.133 | 22.186 | 1.894 | 0 |

## Driving the cell

The replay uses the [original XOR](../../../../wave-physical/surfing/cells/dual.spice)
and [cross-coupled NAND receiver](../../../../wave-physical/surfing/io/io.spice)
at TT, 25 °C. Each output rail drives 3 fF plus the receiver input. The
receiver output `q8` drives 6 fF. The source drives both polarities of both
inputs and FAST with piecewise linear interpolation through every recorded
sample. This includes the quiet rails, overshoot and the transitions between
words. The two traces each contain 2,072 samples with a 5 ps maximum
step. [The saved samples](source.csv.gz) also include the connected outputs
for comparison.

The first four pairings combine the original or repaired data with the
original or repaired FAST waveform. The first name identifies the data.
For example, `original_repair` retains the original data and substitutes
the repaired FAST waveform. This substitution changes pulse width as well
as timing. `original_off` and `repair_off` hold FAST at zero.

The grid uses only original waveforms. In `shift_A_B`, advance both rails
of input 466 by `A` ps and FAST by `A+B` ps. For launches 2 and 6, input
466 remains the later arrival and the overlap grows by `A` ps. The phase
decreases by `B` ps. The grid covers `A` from 0 to 60 ps in 10 ps steps
and `B` from −25 to 100 ps in 25 ps steps. `original_original` supplies the
unshifted point. `data_only` advances input 466 by 55 ps with FAST fixed.
`fast_only` advances FAST by 145 ps with the data fixed. Both shifts
approximate the corresponding timing changes in the repair.

## Pulse heights and latch reads

The table uses the 1.25 ps runs. Each pair gives the values for launches
2 and 6 in that order. The other six launches produced full pulses and
correct reads in every case.

| Data | FAST | Zero peak (V) | Bit 8 at read |
| --- | --- | --- | --- |
| Original | Original | 0.869, 0.602 | 1, 1 |
| Original | Repaired | 1.157, 0.708 | 1, 1 |
| Original | Grounded | 0.041, 0.012 | 1, 1 |
| Repaired | Original | 1.831, 1.830 | 0, 0 |
| Repaired | Repaired | 1.895, 1.895 | 0, 0 |
| Repaired | Grounded | 1.792, 1.798 | 0, 0 |
| Original | Original advanced 145 ps | 1.258, 0.766 | 1, 1 |
| Original with input 466 advanced 55 ps | Original | 1.887, 1.880 | 0, 0 |

The sweep holds the shape of each input and FAST pulse fixed. Advancing
FAST by an additional 50 ps puts its phase within 3 ps of the repaired
phase on both launches. At the original overlap, this clears the latch
only on launch 2, with a 1.496 V pulse. At 10 ps more overlap and the
original phase, both reads are correct. Launch 6 peaks at 1.594 V, below
the 1.62 V criterion. With 20 ps more overlap, both peaks exceed 1.81 V
across all six phase settings.

| Added overlap (ps) | FAST advance relative to input 466 (ps) | Zero peak (V) | Bit 8 at read |
| ---: | ---: | --- | --- |
| 0 | 0 | 0.869, 0.602 | 1, 1 |
| 0 | 50 | 1.496, 0.837 | 0, 1 |
| 10 | 0 | 1.817, 1.594 | 0, 0 |
| 10 | 50 | 1.865, 1.813 | 0, 0 |
| 20 | 0 | 1.882, 1.868 | 0, 0 |
| 20 | 50 | 1.889, 1.884 | 0, 0 |

The two zero inputs discharge the XOR's internal node `gf` through a
series pair of NMOS transistors. On launch 6 at the original phase, the
minimum voltage on `gf` falls from 1.052 V to 0.146 V when the input
overlap grows from 39.930 to 59.930 ps. The output inverter then drives
the zero rail high for long enough to clear the latch.

The ideal drivers hold their voltages as the cell switches. In a connected
circuit the load can change the waveform, and a timing adjustment can change
other gates. The sweep measures how this cell responds to imposed waveforms.
The finest time step resolves that response within the recorded input
interpolation.

## Reproduce

From `wave-lab`, use Python 3.10+ with the sibling checkouts. The offline
checks read the saved samples. To verify their provenance, also keep the two
binary traces under `../wave-physical/build/surfing/tile/witness/` and run
the second command. [The manifest](sources.json) identifies the source decks,
transient payloads and model files by SHA-256.

```sh
python3 -B -m unittest discover -s reports/dispersion/xor
python3 -B reports/dispersion/xor/replay.py --check-sources
```

For the physical sweep, use ngspice and the local SKY130 model cache under
`../wave-physical/build/surfing/models/`. Run the sweep by itself. It prints
a fresh build directory containing the decks, logs and transient outputs.
The script stages the [shared model cards](../../../../wave-physical/surfing/tile/shared.py)
and checks their hashes before simulation.

```sh
python3 -B reports/dispersion/xor/replay.py --run
```

Use `--recheck` with the printed build directory to regenerate the tables
from those transients. The sweep runs all 49 cases at 2.5 and 1.25 ps
maximum steps and repeats both unmixed controls at 5 ps. The hash and
convergence checks cover all eight launches in each of the 100 transients.

[The event table](events.csv) gives each pulse and latch read. The times
`a_ps`, `b_ps`, `fast_ps` and `rise_ps` are relative to the launch root.
The first two refer to inputs 464 and 466. Each output slot runs from
1,000 to 2,000 ps after launch. `q_before` and `q_read` use the 10% and 90%
bands at the slot boundaries. A missing pulse stays below 0.9 V. A runt
crosses 0.9 V but peaks below 1.62 V. A pass requires one pulse on the
expected rail reaching at least 1.62 V. The latch read is checked separately.

[The run record](results.json) includes deck and trace hashes for ngspice
45.2. Both unmixed replays reproduced every connected pulse classification
and read, with peak differences up to 5.065 mV. Halving the maximum step
from 2.5 to 1.25 ps preserved all 392 paired classifications and reads.
The largest differences were 0.84 mV in peak voltage, 0.059 ps in rise
time and 0.087 ps in pulse width.
