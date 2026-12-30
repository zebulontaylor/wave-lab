# Latency spread in routed SKY130 controls

The [64-bit parity tree](../../../../wave-array/rtl/parity.sv) has six levels
of XOR or XNOR gates. The registered version captures eight partial parities
after level 3. Both layouts launch one word per clock and capture the result
on edge two. The two-cycle wave schedule applies to the routed design.

At TT and a shared period of 1012 ps, the eight midpoint D pins span
1095–1364 ps. The widest individual pin spans 250 ps. After the clock edge,
the eight Q pins span 1795–1826 ps. Registration reduces the spread from
269 to 31 ps and delays the start of the second half of the tree.

| Layout | Period (ps) | Result D (ps) | Result Q (ps) |
| --- | ---: | ---: | ---: |
| Registered | 1012 | 2134–2415 | 2817–2828 |
| Wave, matched period | 1012 | 1469–1916 | 2794–2806 |
| Wave, tested period | 900 | 1469–1916 | 2570–2582 |

At the matched period, the wave result reaches D earlier and has a wider
arrival range. Both layouts wait for the same input clock edge to capture
the result. Shortening the period advances Q by two times the period change.
The [gate checks](../../sky130/pin_checks.json) sampled 10,000 words at TT
900 ps, FF 570 ps and SS 3576 ps. At TT 2000 ps the receiver sampled the
previous launch instead of the word launched two cycles earlier.

## Read the data

[envelopes.csv](envelopes.csv) reports static arrival bounds in ps from the
first rising edge at the clock input. Each bound includes clock insertion.
For each [pin](pins.csv), take the earliest rise or fall and the latest
rise or fall, round outward to whole ps and add `cycle × period_ps`.
The midpoint Q and second half of the registered tree use cycle 1.
The result Q uses cycle 2. `L1` through `L6` identify gate outputs.
The D pins include the final wire to the receiving register.

`span_ps` measures the distance from the first arrival to the last over
the entire level. `max_pin_span_ps` measures the largest such distance
at a single pin. These are bounds across paths and transitions. A word
can leave any given pin unchanged. The [timing solver](../../../../wave-eda/timing/README.md)
checks each internal pin separately.

[windows.csv](windows.csv) gives inclusive period limits at zero phase.
For the registered design, `cycles` counts edges per stage. The solver
subtracts capture clock insertion at D and accounts for transition-specific
setup and hold, 20 ps uncertainty and a 20 ps guard at each wave logic
output. Both clock polarities constrain the minimum at 50% duty. The
[three cell corners](../../sky130/README.md) share one extracted RC network
per layout. The wave has no common period across all three. SS also rules
out the registered minimum of 4426 ps for the wave. The [gate sweep](../../arithmetic/gates/parity_edges.json)
caught setup errors 1 ps below each minimum. The same stream passed 1 ps
above each maximum despite the predicted hold violation.

[dot4.csv](dot4.csv) shows the [unbalanced dot product](../../../../wave-array/rtl/dot4.sv)
at the registered period. At TT, bit 9 needs a capture edge at or after
4748 ps for setup. Bit 0 needs one at or before 4550 ps to preserve the
old word. These limits are in the input clock frame after subtracting
capture insertion. Even a free common phase leaves a 198 ps gap.
The [gate run](../../arithmetic/gates/dot4_unbalanced.json) failed on
launch 0 at bit 2.

## Reproduce

From `wave-lab` with Python 3.10+ and the sibling `wave-eda` checkout, run

```sh
python3 -B reports/dispersion/routed/analyze.py
python3 -B -m unittest discover -s reports/dispersion/routed
```

The analysis regenerates the three CSV tables and checks the saved
[route comparisons](../../sky130/routed.json) against the timing solver.
The tests compare the exports byte for byte.

To recover the pin snapshot, set `SKY130HD` to the matching Liberty
directory and use OpenSTA 2.7.0 with the sibling `wave-physical` checkout.

```sh
python3 -B reports/dispersion/routed/extract.py
```

The extractor copies the four routes from `wave-physical/build/route` into
a temporary directory. Use `--routes` for another copy. It checks the
netlist, SPEF and library hashes against the archive, traces the parity
levels and reruns the [STA queries](../../../../wave-physical/scripts/measure.tcl).
The new endpoint and wave-internal bounds must match the archived timing.
[sources.json](sources.json) records the hashes, limiting clock pulse checks
and pin snapshot digest.
