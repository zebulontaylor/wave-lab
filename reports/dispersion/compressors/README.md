# Carry-save compressors for a four-product dot

The [grouped mux](../../../../wave-array/rtl/csa_explore/dot4csa_explore.sv)
has the narrowest individual result pin at TT, FF and SS before padding.
At TT, its widest pin spans 2960 ps, down from 3127 ps in the original
route. The full result bank spans 3478 ps, up from 3300 ps. After adding
delays, the mux with adjacent-lane grouping reaches the shortest TT period
of the five TT-targeted repairs. All five have separate TT and FF windows
and miss at SS. A mixed-delay grouped mux opens a window at each corner.

Each layout sums four unsigned 4-bit products into ten bits. The first
compressor tier groups adjacent pairs of lanes and multiplier bits, or
groups all four lanes by multiplier bit in the `group` variants. The
serial counter combines three rows before adding the fourth. The
symmetric and mux counters pair the rows and send a threshold bit to the
next column. The mux selects between that bit and the first pair's carry.

## Unpadded routes

The [original](../../../../wave-array/rtl/dot4csa.sv) uses trial `csa1`.
The [control](../../../../wave-array/rtl/csa_explore/dot4csa_control.sv)
uses the same grouping and serial equations inside the exploration
hierarchy. The two mapped netlists differ. Compare new counters against
`control` to hold the hierarchy fixed and against `csa1` to measure the
change from the earlier layout. The new trials use the prefix `csax_`.

| Route | Area (µm²) | TT bank span (ps) | TT widest pin (ps) | TT internal floor (ps) | TT hold ceiling (ps) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `csa1` | 3233 | 3300 | 3127 | 3168 | 821 |
| `control` | 3274 | 4107 | 3839 | 3879 | 849 |
| `group` | 3151 | 3935 | 3298 | 3338 | 577 |
| `sym` | 3248 | 3858 | 3416 | 3456 | 929 |
| `group_sym` | 3099 | 3756 | 3415 | 3455 | 894 |
| `mux` | 3249 | 3574 | 3291 | 3330 | 913 |
| `group_mux` | 3268 | 3478 | 2960 | 3001 | 781 |

Bit 9 sets the internal floor in all seven routes. At TT its
capture-adjusted D range moves from 947–4074 ps in `csa1` to
1296–4256 ps in `group_mux`. The respective drivers are the NAND
`_501_/Y` and the `o21ai_0` gate `_646_/Y`.
The first arrival moves later by 349 ps and the last by 182 ps.
The control's majority gate `_523_/X` drives bit 9, with 1114–4953 ps at D.
Bit 0 sets the TT hold ceiling throughout. Its earlier arrival and bit 9's
later finish widen the grouped mux's bank range relative to `csa1`.

## Shared delays on the high bits

The [original paths](../tree_sta/paths.csv) for bits 8 and 9 both
start at `a[3]` and pass through `_493_/Y` on the early side.
The late paths start at `b[3]` and pass through `_488_/Y`.
Delaying the shared early branch should narrow both ranges until
another input arrives first.

`fork1` shares one `dlygate4sd3_1` after `_493_/Y` between
`_494_/A` and `_496_/B`. In `csa1`, the other branch at `_492_/X`
arrives just 277 ps after `_493_/Y` at TT. `fork2` adds a second
shared delay after `_492_/X` for `_495_/A` and `_496_/A`. The
table uses raw TT D arrivals so the paths share the launch clock frame.

| Route | Area (µm²) | Bit 8 range (ps) | Bit 9 range (ps) | Internal floor (ps) |
| --- | ---: | ---: | ---: | ---: |
| `csa1` | 3233 | 1496–4532 | 1360–4488 | 3168 |
| `fork1` | 3243 | 1731–4515 | 1612–4469 | 2897 |
| `fork2` | 3252 | 1761–4562 | 1735–4503 | 2842 |

With one delay, both early paths switch to `a[15]`. The earliest
transition at bit 8 moves 235 ps later and the one at bit 9 moves 252 ps
later. The second delay narrows bit 9 by another 89 ps and widens bit 8
by 17 ps. Both extremes at bit 8's final XNOR now come from `_491_/Y`.
Bit 8 takes over the internal floor from bit 9 in all three corners.
Even with both delays, bit 0 limits TT to 814 ps, leaving an empty window.

## Delay repairs

The [period bounds](windows.csv) include setup, hold, internal separation
and clock pulse width. A dash indicates an empty interval. The historical
repairs start from `csa1`. Each `_tt` repair starts from the corresponding
unpadded counter.

| Route | Pads | Area (µm²) | TT (ps) | FF (ps) | SS (ps) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `csa2` | 44 | 3676 | 2885–3145 | 1816–2028 | — |
| `csa3` | 80 | 4039 | 3548–4217 | 2294–2769 | 14614–15220 |
| `csa4` | 141 | 4649 | 3058–3429 | 1927–2171 | 12428–12476 |
| `csa5` | 185 | 5087 | 3057–3652 | 1899–2326 | 12431–13353 |
| `group_tt` | 52 | 3670 | 2948–3070 | 1812–1976 | — |
| `sym_tt` | 61 | 3864 | 2872–2997 | 1809–1856 | — |
| `group_sym_tt` | 51 | 3615 | 2901–3110 | 1840–1964 | — |
| `mux_tt` | 51 | 3790 | 2859–3070 | 1800–1958 | — |
| `group_mux_tt` | 55 | 3795 | 2927–2966 | 1859–1899 | — |
| `group_mux_mix` | 98 | 4247 | 3241–3928 | 2090–2556 | 13313–13923 |

At TT, `mux_tt` lowers the minimum period by 26 ps compared with `csa2`.
It uses seven extra delay cells and 114 µm². Its window narrows from
260 to 211 ps. Setup at bit 6 and hold at bit 7 set those limits.
At SS the last delay cell
on bit 6, `wp_delay_21_2/X`, requires 12705 ps between launches. Bit 8
allows at most 10726 ps.

In `group_mux_tt` two delays feed each of `_646_/A2` and `_646_/B1`.
Both arrival extremes at its inputs now come from `_638_/Y`. Two more
delays follow the gate. Bit 9 still sets the TT hold ceiling, while the
three output delays on bit 7 put its setup floor at 2927 ps. That leaves
39 ps between the two limits.

`group_mux_mix` uses 55 `dlygate4sd3_1` and 43 `clkdlybuf4s25_1` cells.
Six of the latter follow each of bits 8 and 9. Bit 4 sets the setup floor
at every corner. The hold ceiling moves from bit 0 at TT to bit 8 at FF
and bit 9 at SS. The SS minimum of 13313 ps exceeds the FF maximum of
2556 ps. No route has a common period across corners.

## Read and reproduce the measurements

[Bit ranges](bits.csv) cover both data transitions on every result D.
The `raw_` columns use the launch edge at the clock input as time zero,
as in the [earlier comparison](../tree_sta/README.md). Unprefixed arrivals
subtract the capture clock insertion at that pin. The bank span runs from
the earliest to the latest arrival across ten pins. The widest pin uses
one bit's own extremes. The `logic_` columns identify the last logic gate
before any output delay chain and give its raw bounds. Input driver names
identify the upstream outputs with the earliest and latest arrivals.

The [solver](../../../../wave-eda/timing/README.md) checks each transition
with its own setup and hold margins. It assumes one launch per period,
capture on the second rising edge at zero phase, 20 ps uncertainty and
a 20 ps guard at every combinational output. These are static bounds for
one extracted interconnect model per layout, with a 130 µm core and a
50% duty clock. Area includes clock cells and excludes fillers.

From `wave-lab` with Python 3.10+ and the sibling `wave-eda` checkout,
rebuild the tables from the [archive](routes.json.gz) and compare the
exports byte for byte.

```sh
python3 -B reports/dispersion/compressors/analyze.py
python3 -B -m unittest discover -s reports/dispersion/compressors
```

The archive holds the trial manifests, routed netlists, equivalence
records, repair plans, timing inputs, pulse summaries and endpoint
paths. To refresh it from completed routes, run the first command with
`--record ../wave-physical/build/trials`. This reads existing files
and checks the netlist, SPEF and log hashes. No EDA tools are needed.
