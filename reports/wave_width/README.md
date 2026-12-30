# Which transitions should go to ngspice?

Keep the widest input pairs and the pairs with the earliest and latest
edges. In the [carry-save dot](../dispersion/fork_circuit/wiring.md), the
two widest pairs in the SDF simulation were also the two widest in
ngspice, in reverse order. In the binary dot, the earliest edge caused
a capture error even though the measured spread fit inside a period.

The [width simulator](../../../wave-eda/width/) measures receiver D
transitions from the source clock, including pulses that leave a bit
unchanged. A launch's width is its last offset minus its first. The
pooled width uses the extremes across all launches at **one corner**.
The first word initializes the circuit. Launch numbering starts at zero.

## Carry-save dot against TT ngspice

The [32 directed words](../dispersion/fork_circuit/vectors.md) exercise
the same routed Verilog and SPEF at TT, 1.8 V and 25 °C. After
initialization, the ten receiver inputs changed their settled values
129 times across 31 launches. Both simulations produced the expected sums.

| Model | D crossings | Widest launch (ps) | Second widest (ps) | Pooled width (ps) |
| --- | ---: | ---: | ---: | ---: |
| SDF | 387 | 16 · 2431.800 | 1 · 2208.253 | 2467.403 |
| ngspice | 323 | 1 · 1839.905 | 16 · 1668.923 | 1937.416 |

Launch 1 changes zero to `ffffffff`. Launch 16 changes `efebdc6d`
to `9ae6c7ff`. The [saved crossings](../dispersion/fork_circuit/crossings.json.gz)
include every half-supply crossing, so pulses count toward the width
even on unchanged bits. The carry-fork report's 1897.549 ps spread
uses only final transitions on changed bits.

The SDF model uses fixed rise and fall delays and inertial cancellation.
The transistor simulation includes analog slew and coupling on the
extracted wires. At five points where SDF predicts no activity on a
receiver bit, ngspice shows a pulse. The reverse happens 15 times.
On launch 24, ngspice sees bit 0 fall at 902.500 ps and rise at
1045.715 ps. SDF misses that pulse, which includes the earliest
analog crossing in this test. The measured SDF width cannot bound
transistor delays or predict every pulse on untested inputs.

## Binary dot against CAE VCS

The same 10,000 input words drive each corner. The checker reproduces
the timestamps and polarities of every receiver D transition, every
expected bit and capture edge, and the end of each completed trace.
The [comparison](results.json) separates the full isolated scan from
the events recorded before the failing simulation stopped.

| Corner | Period (ps) | Code | Widest launch (ps) | Pooled width (ps) | VCS D changes | VCS bit captures |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| FF | 1100 | 6 | 713.863 | 783.855 | 28,259 | 40,000 |
| TT | 1700 | 7 | 1295.576 | 1403.618 | 28,935 | 40,000 |
| SS | 8600 | 1 | 6635.209 | 7397.387 | 32,605 | 40,000 |
| SS, failing | 8300 | 2 | 6635.209 | 7397.387 | 672 | 760 |

At SS the widest transitions occur at launches 5003 and 6604.
Launch 190 changes `2f6d4` to `3eae4`. Both results are 8, but D
bit 3 falls 11590.471 ps after source edge 190. With code 2 it falls
**55.957 ps before** capture of launch 189, which stores a zero.
With code 1 and an 8600 ps period it falls **246.402 ps after** that
capture. The retuned run passes at all three corners. The failed VCS
run stops after its first error. Continuing the SDF simulation alone
predicts 39 wrong bit captures at that setting. The nominal SDF path
bound of 8470.020 ps exceeds the failing period.

## Search for wider transitions

Four additional search batches (`--explore 4`) test 16,384 transitions
per corner after the retuned binary-dot stream. Each row gives the
widest pair found, with the hexadecimal input packed as
`{bias[2:0], b[7:0], a[7:0]}`.

| Corner | Input pair | Width (ps) | SDF path bound (ps) | D crossings | Changed bits |
| --- | --- | ---: | ---: | ---: | ---: |
| FF | `16d2d` → `541c4` | 779.919 | 1017.299 | 5 | 1 |
| TT | `2ac0c` → `1e7b6` | 1403.618 | 1591.366 | 7 | 3 |
| SS | `38cc6` → `35114` | 7397.387 | 8470.020 | 10 | 0 |

At SS, both inputs produce 8. All ten crossings come from pulses.
At TT and SS the new pairs span the entire pooled width measured
on the original stream. The search samples the 19-bit input space.
These additional pairs have been checked in SDF replay only.

## Reproduce

From `wave-lab`, use the [lab environment](../../README.md#rebuild-the-arithmetic-experiment),
Python 3.10+ and a C++17 compiler. The test uses the GPURTL readers and
SKY130 HD TT Liberty file. It runs locally without VCS or ngspice.

```sh
make -C ../wave-eda/replay cpu
python3 -B reports/wave_width/check.py
```

Expect five comparisons. Each line times a width scan and continuous
capture check after loading the SDF, excluding the additional search.
The first scan also builds the width library if needed. A separate
replay spaces launches 100 ns apart and checks every isolated width
and transition count.
The [archive](cases.json.gz) contains the SDFs, gate manifests,
binary-dot vectors and SHA-256 digests of the VCS receiver logs.

To recreate the archive with the original local builds, use the
following commands. The collector compares the carry-save dot's
physical inputs against the [ngspice deck inputs](../dispersion/fork_circuit/wiring.md),
ignoring the SPEF date.

```sh
d=reports/wave_width
logs=../wave-physical/build/vcs
python3 -B "$d/collect.py" build/waveflow_screened/dot4csa/original \
  "$logs/run.tNaRdnPL" "$logs/run.xwoUijiL" build/width-cases.json.gz
cmp "$d/cases.json.gz" build/width-cases.json.gz
```
