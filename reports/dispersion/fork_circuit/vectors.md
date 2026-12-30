# Operand transitions through the csa1 carry fork

The [32 launches](vectors.csv) exercise the shared carry output `_493_/Y`,
the adjacent carry `_492_/X` and the bypass `_491_/Y` in the
[routed dot product](wiring.md). Each row gives the zero-based launch,
the packed word in hexadecimal, the unsigned sum in decimal and the
settled Boolean values at 65 pins. The low 16 bits hold `a` and the high
16 bits hold `b`. Each pair of corresponding nibbles contributes one
product to the sum.

## When the fork controls the result

Write `F = _493_/Y`, `X = _492_/X` and `Z = _491_/Y`. The two receivers
combine these three signals as follows.

```text
_495_/Y = !(X & !F)
_496_/Y = (X == F)
_497_/Y = !(!Z & _496_/Y)
_510_/D = F ^ X ^ Z
_511_/D = !_495_/Y | !_497_/Y = majority(!F, X, !Z)
```

With `X` and `Z` held steady, changing `F` always changes bit 8. Bit 9
changes exactly when `X = Z`. When both are 1, `_495_/Y` carries the
change and `_497_/Y` holds high. When both are 0, `_497_/Y` carries
the change and `_495_/Y` holds high. When they differ, bit 9 is fixed
by their values.

## Directed transitions

Each listed launch changes one operand bit from the preceding word.
The three digits give `F X Z` in that order. The final column lists
the bits that change between settled values.

| Launch | Operand | F X Z | Active path or condition | Sum bits |
| ---: | --- | --- | --- | --- |
| 4, 5 | `a[3]` | 111 → 011 → 111 | `_475_` through `_477_` and `_493_` | 8, 9 |
| 7 | `a[3]` | 101 → 001 | Same path with bit 9 masked | 8 |
| 9 | `a[11]` | 001 → 101 | `_457_` through `_478_` and `_493_`, bit 9 masked | 8 |
| 11, 12 | `a[11]` | 000 → 100 → 000 | `_478_` through `_493_` and `_497_` | 8, 9 |
| 14, 15 | `b[3]` | 011 → 111 → 011 | `_449_` through `_477_` and `_493_` | 8, 9 |
| 17, 18 | `b[3]` | 111 → 011 → 111 | `_449_` through `_476_` and `_493_` | 8, 9 |
| 20, 21 | `a[15]` | 101 → 111 → 101 | `_492_` through `_496_` | 8 |
| 23 | `a[15]` | 001 → 000 | `_491_` and `_497_` bypass both carries | 8, 9 |
| 25 | `a[3]` | 111 → 001 | Both carries switch and `_496_/Y` holds high | None |
| 27 | `a[3]` | 111 → 000 | Both carries and the bypass switch | 8, 9 |

At launch 25, the two inputs of `_496_` change together in the
Boolean reference. A difference in their arrival times can produce
a pulse even though both receiver bits have equal initial and final
values. At launches 11 and 12, `_486_/Y` and `_488_/Y` exchange values
while `_491_/Y` settles low on both words.

The [TT timing sweep](../saturation/README.md) identifies four paths
that bound the original `_493_/Y` arrival. Launches 4 and 9 switch
every gate along the earliest falling and rising paths, respectively.
All side inputs on those paths stay fixed. Launches 14 and 17 switch
every gate along the latest rising and falling paths. On launch 14,
both `_446_/Y` and `_448_/Y` change alongside `_407_/X` at `_449_`.
On launch 17, `_446_/Y` changes at `_449_` and `_447_/Y` changes
at `_476_`. These settled values identify the switching gates.
The actual arrival order and any extra crossings depend on circuit timing.

## Selection and checks

The search paired 65,536 candidate words per operand bit with copies
that flipped just that bit. It used a NumPy random generator seeded
with 23 and tested `a[3]`, `a[11]`, `b[3]` and `a[15]`. The selection
favored pairs that switched every gate on a target path, held competing
signals fixed or produced a specific combination of simultaneous changes.
The [generator](vectors.py) fixes the chosen words in launch order.
The transitions between pairs also exercise the circuit.

Launches 0–2 alternate zero, all ones and zero. Launches 28–31 use
the first four random words from the [matched stream](../matched/analyze.py)
at indices 96–99. They change 17, 13, 20 and 17 operand bits from
their respective predecessors. The full sequence is a directed test
and its counts describe this sequence.

From `wave-lab`, use Python 3.10 or later to regenerate the table
and check the archived values.

```sh
python3 -B reports/dispersion/fork_circuit/vectors.py
python3 -B -m unittest discover -s reports/dispersion/fork_circuit -p test_vectors.py
```

The generator uses the hash-checked routed Verilog from
[`wiring.inputs()`](wiring.py). It evaluates all 252 data gates
from the launch registers and compares the ten receiver inputs with
the four-product sum. The tests check the saved rows, the join equations,
the selected transitions and the gates and side inputs along the
archived TT paths. Both commands use the Python standard library.
