# Throughput, area and latency of the compact 2×2 tile

From `wave-lab`, run `make refresh-views` and open
[the offline charts](../../build/pareto.html). Pick a corner, timing margin,
clock grid and evidence level. The 1 ps view starts with one-cycle,
registered and surfing results. Enable **Conventional waves** for the
additional capture schedules. Select a marker to inspect the design.
Select it again to cycle through nearby points.
Open **Gate trials and replay files** for sampled passes and failures,
including synthetic clock shifts outside the ranking. The links open
the matching VCS and replay archives in the sibling checkouts.

The default input for routed schedules changes half a period after the capture clock at bit
zero. **Include launch-clock inputs** adds layouts marked † that instead
use the launch clock at bit zero. The change matters for delayed capture
trees such as `tile_k3c`.

One 64-bit input launches each period. The 40-bit result contains four
10-bit dot products, each summing four unsigned 4-bit products. With no
stalls, a period of `T` ps gives `10¹² / T` tiles/s or four times that
many dot products/s after fill. The [layouts](../../../wave-physical/pareto/route/README.md)
share the compact mapped arithmetic and boundary widths. Area counts
pre-filler cell footprints after routing including clock trees, registers
and delay cells. It excludes the clock source, calibration and stall buffers.
It measures occupied cells inside the core.

## What the clocks buy

The [equal-area comparison](../../../wave-physical/pareto/stream/README.md)
prices registered copies as well as one lane. Four `pipe2d` lanes take
43,924 µm² and can accept inputs in turn every 596.25 ps at TT before
distribution and collection. Three `pipe2d` and one `pipe3a` reach
575.32 ps on average with independent queues. The separate 46,684.77 µm²
surfing placement would need less than 560.990 ps per launch to beat
`pipe2d` on sustained throughput per occupied area. It has no measured
period, so the plots omit it.

Selected TT schedules below use zero phase and a 100 ps clock grid.
The final column gives the period under the separate ±5% static screen.

| Layout | Schedule | Area (µm²) | Period (ps) | Million tiles/s | Capture (ps) | ±5% (ps) |
|---|---|---:|---:|---:|---:|---:|
| `tile_compact` | One cycle | 9,082 | 4,200 | 238.10 | 4,200 | 4,400 |
| `compact_cut15` | D2 | 10,453 | 3,000 | 333.33 | 6,000 | 3,200 |
| `pipe2d` | D2 | 10,981 | 2,400 | 416.67 | 4,800 | 2,600 |
| `tile_r3c` | K2 | 11,059 | 2,700 | 370.37 | 5,400 | 2,800 |
| `tile_k3h` | K2 | 19,705 | 2,200 | 454.55 | 4,400 | 2,400 |
| `pipe3` | D3 | 14,783 | 2,000 | 500.00 | 6,000 | 2,100 |
| `tile_k3b` | K3 | 16,686 | 1,900 | 526.32 | 5,700 | No window |
| `pipe4` | D4 | 16,068 | 1,800 | 555.56 | 7,200 | 1,900 |
| `pipe5` | D5 | 21,318 | 1,600 | 625.00 | 8,000 | 1,600 |
| `pipe6` | D6 | 23,234 | 1,400 | 714.29 | 8,400 | 1,400 |
| `pipe8` | D8 | 26,019 | 1,400 | 714.29 | 11,200 | 1,400 |

The two-wave `tile_r3c` improves throughput by 56% over the single-cycle
control. The revised two-stage `pipe2d` beats it on all three objectives,
including a 78 µm² area saving. At 5.7 ns capture latency, `tile_k3b`
reaches K3. Its nominal TT window spans 1,819–1,910 ps and closes under ±5%.
`pipe4` uses 618 µm² less and runs faster, but takes 1.5 ns longer to capture.

With [one layout and edge across TT, FF and SS](../../../wave-eda/variation/pareto/README.md),
`tile_k4` qualifies at K3 with 2,300, 1,500 and 9,000 ps periods respectively.
The faster TT schedule on `tile_k3b` has no K3 option at SS.
With the ±5% stress, `tile_k3d` at K2 qualifies at 2,500, 1,600 and
10,400 ps. It gains 4% over `pipe2d` at TT and uses 68% more cell area.
The alternate input reference on `tile_k3phase` permits K2 at 2,100 ps
nominal TT. Delaying its capture tree extends 4.2 ns of source-clock
latency to 4.792–4.859 ns between clock pins.

The `pipe6` [critical path](../../../wave-physical/pareto/route/pipe6.json)
contains 405 ps of clock-to-Q delay and 54 ps of setup. Even if the
logic shrank further, this clock tree still needs 1,367 ps for pulse
width before accounting for source error. On the 100 ps grid, D8 adds
2,785 µm² and 2.8 ns of latency without increasing throughput. At 1 ps
resolution the pulse checks allow 1,360 ps for D8 and 1,379 ps for D6.

A pipeline has D registered stages and captures at `D × T`. A wave layout
has no register bank inside the arithmetic. At capture edge `k` with offset
`φ`, the latency is `kT + φ`. K counts launches awaiting capture,
`ceil((kT + φ) / T)`. A word can already be stable while it waits.
The plots use source-clock edges, before capture clock-to-Q. The inspector
adds the nominal launch-to-capture insertion difference across all pairs
of clock pins. The extremes bound the range even when the corresponding
bits have no data path between them.

Eliminating intermediate registers saves their clock-to-Q and setup costs.
The circuit must still separate consecutive words at every gate. The
[continuous delay model](../../../wave-eda/balance/pareto/floors.json)
on the `tile_cm2700` seed gives optimistic TT periods of 2,005, 1,337 and
1,108 ps at K2, K3 and K4. It allows arbitrary pure branch delays without
the load and slew changes of real cells. These figures stay off the plots.

## Check the narrow windows

The [`tile_k3d` K3 stream](../../../wave-physical/pareto/gate/results/pareto_k3d.json)
passed 10,000 words at each of 1,591, 1,592 and 1,593 ps. Those are the
only TT periods on the 1 ps grid. At 1,591 ps the tile delivers 628.54
million tiles/s with 4.773 ns latency. A faster [`tile_k3f` sample](../../../wave-physical/pareto/gate/results/pareto_k3f.json)
passed at 1,483 ps, outside its static window.

Select **1,336 ps counterexample**. A synthetic clock on `tile_k3d`
used edge 4 minus 653 ps, a 742 ps high time and launch-referenced inputs.
The [standard stream](../../../wave-physical/pareto/gate/results/pareto_clock1336.json)
passed. A [directed pair](../../../wave-physical/pareto/gate/results/pareto_directed1336.json)
gave the wrong bit 35 at launch 16. The period stays off both frontiers.
**Mixed depths** shows [`hybrid3b`](../../../wave-physical/pareto/gate/results/pareto_hybrid3b.json)
separately. Its 1,690 ps stream passed but its first-capture windows for
edges 2 and 3 do not intersect.

Select **Inspect tile_k3 pulse loss**. On [`tile_k3`](../../../wave-physical/pareto/route/tile_k3.json)
unrounded endpoints alone allow 2,026.990–2,028.011 ps. Rounding timing
terms outward requires both ≥2,028 and ≤2,027 ps. The directional pulse
check independently requires ≥2,230 ps before source error. At
[2,028 ps](../../../wave-physical/pareto/gate/results/pareto_probe_2028.json),
launch 1931 loses a 604.353 ps pulse in a cell with 605.896 ps rise delay.
At [2,030 ps](../../../wave-physical/pareto/gate/results/pareto_probe_2030.json)
the pulse survives and all 10,000 words pass. Neither clock qualifies.

## What the energy and area comparisons include

At 1,900 ps, [matched activity estimates](../../../wave-physical/power/pareto/README.md)
give 36.26 pJ/tile for `tile_k3b` and 43.89 pJ/tile for `pipe4`. The
wave saves 17.4% and captures one period sooner. At 1,910 ps, it saves
10.0% relative to `pipe3` with the same capture latency.

## Compare surfing

The [combined view](../../build/pareto.html#surfing) ranks qualifying
[transistor bursts](../surfing/README.md) and routed schedules together.
The staircase uses all the visible families. A design survives a tie.
On the density plot it survives unless a second point delivers at least
as many tiles/s/mm² with no greater latency and improves at least one
quantity. Both axes use logarithmic scales. Clear **Surfing** to inspect
only routed designs.

The surfing comparisons use six launches in ngspice. Triangles use a
held Q read and an allowance for flops and clock cells. The downward
triangle marks routed RC. Other surfing circuits use modeled tile wiring.
Pentagons include capture flops in the transient. The 400 ps
TX4 circuit passes the original and directed six-word bursts. A longer fitted replay flags
recovery violations. That warning remains visible on its marker.
The [440 ps extended inset](../../../wave-eda/surfing/inset/tail440_witness.json)
passes six words but stores the wrong bit 18 at launch 2 of the eight-word
check. The [460 ps extended inset](../../../wave-eda/surfing/inset/tail460_witness.json)
stores all 320 bits at 1,540 ps, but 17 buffers miss reset. Both
settings pass a six-word threshold test and fail the longer check.
The comparison excludes them from every frontier. The separate 460 ps
TX4 circuit uses different cells and timing.
The [row-split check](../../../wave-physical/surfing/lean_ocv/README.md)
shifts transistor thresholds by ±25 mV at TT. It cannot qualify a point
for the separate ±5% data-delay screen.

The [stronger arithmetic cells](../../../wave-physical/surfing/lean/traces/cut2_strong_gds_tt_480_d70_s20.json)
use an estimated 61,298 µm² for a complete tile. All 240 bits in the six TT
launches read correctly at 1,460 ps with the input ramp centered 70 ps
after the clock edge. The read has 27.5 ps clearance on each side. At
480 ps spacing this gives 2.083 billion tiles/s during the burst.
The [early-output static-relay circuit](../../../wave-physical/surfing/compact/traces/cut2_psbuf_tt_480.json)
uses 95,891 µm². It reads correctly at 1,440 ps, but the next input ramp
starts 12.384 ps before the transmitter falls below 10% of supply.

At 480 ps, `pipe2d` and `pipe6` set area budgets of 54,905 and 67,766 µm²
for equal throughput per µm² on the VCS-tested 100 ps grid. At the 1 ps
static limits of 2,385 and 1,379 ps, these budgets shrink to 54,562 and
66,749 µm². Both limits passed 10,000-word SDF runs. The 61,298 µm²
estimate gives 0.890× the throughput per area of `pipe2d` and 1.089×
that of `pipe6` at the fine static limits. The [1,379 ps transistor
check](../../../wave-physical/surfing/matched_power/PIPE6.md) on `pipe6`
missed setup in two banks and voltage checks on three input flops.
The mixed plots exclude it. Clear **Surfing** to see its STA or VCS
result under the corresponding timing model.

At 480 ps, the 54,031 µm² inset layout fits both budgets but missed bit 8 at 1,440
and 1,460 ps. The [1,480 ps read](../../../wave-physical/surfing/lean/traces/cut2_inset_gds_tt_480_d70_s40.json)
has only 12.5 ps on each side of the read against the 20 ps requirement.
The smaller inset passes at 520 ps. The 54,431 µm² extended inset passes at 480 ps with a 1,540 ps
read. The [eight-word test](../../../wave-eda/surfing/inset/tail480_witness.json)
left only 5 ps before a 1,500 ps read and 45 ps before the later one.

The [clocked 480 ps circuit](../../../wave-physical/surfing/readout/README.md)
uses 64 launch latches, 40 capture flops and 92 clock cells. Its 54,891 µm²
includes a distribution reserve. Capture uses the third edge and the read
occurs at 2,120 ps. The [960 ps circuit with routed wiring](../../../wave-physical/surfing/compact_wire/evidence/heavy.json)
uses stronger cells and grounded coupling. It passes all 240 bits at
2,130 ps. Reading at two or three periods gives 9 or 118 wrong bits.

### What routing changed

The [original TX2 route](../../../wave-physical/surfing/compact_route/cut2_tx2.json)
has 2,946 routed nets. The [680 ps burst](../../build/surfing.html#routed)
uses 8,815 resistors and 28,367 coupling capacitors. Both six-word bursts
pass at a fixed 1,950 ps read. A [29-word sequence](../../../wave-physical/surfing/compact_rc/evidence/tile680_directed.json)
passed all 1,160 bits at 1,950 ±20 ps. The
[seven-word](../../../wave-eda/surfing/transfer/routed/tile680_complement_observed.json)
and [nine-word](../../../wave-eda/surfing/transfer/routed/tile680_extremes_observed.json)
bursts pass the same read and both ±20 ps checks. The nine-word run
leaves 3 mV of reset margin on `n574`. The held circuit occupies 52,831 µm².
Adding the common boundary allowance gives 55,052 µm² on the plot.
The [650 ps burst](../../../wave-physical/surfing/compact_rc/evidence/tile650_coupled.json)
leaves only 3.19 mV of reset margin on `n574`. A
[directed test](../../../wave-eda/surfing/transfer/routed/tile650_extremes_observed.json)
passes with 2.39 mV left on `n332`. A
[different six-word burst](../../../wave-eda/surfing/transfer/routed/tile650_neighbor_observed.json)
still reads all 240 bits correctly at 1,950 ±20 ps, but `n574` only
returns to 0.34281 V. The [same four final words at 680 ps](../../../wave-eda/surfing/transfer/routed/reset.svg)
meet the 0.18 V reset limit. This excludes 650 ps from the frontier.
The separate
[registered layout](../../../wave-physical/surfing/area/powered.json)
occupies 57,845 µm² including input drivers, 64 launch latches, 40 capture
flops and the clock cells. Its [624 ps burst](../../../wave-physical/surfing/readout/registered-tile.json)
captures on edge n + 3 and reads the 40 stored bits at 2,656 ps
(n + 4 plus 160 ps). All six words pass with 8.241 ps of hold
slack. The 422.39 pJ per useful launch includes three drain periods.
Upstream drive is ideal. On the [nine-word challenge](../../../wave-physical/surfing/readout/registered-tile-stress.json)
all 360 bits read correctly but four drivers and eight sinks missed
reset. The [upstream driver test](../../../wave-physical/surfing/root_drive/carry.json)
also failed a carry sequence. This excludes 624 ps from the frontier.
The [matched energy comparison](../surfing/MEASUREMENTS.md#energy-on-the-same-six-inputs)
uses the original six inputs for both circuits.

The [lower-bias variant](../../../wave-physical/surfing/power_tile/README.md)
passes separate six- and nine-word tests at 1,095 ps with a 3,445 ps
read. The nine-word transmitter lead margin is 7.769 ps. The replacement
cells total 48,396.42 µm². The simulation reused the original layout's
wire parasitics, so this point combines a measured burst and projected
cell area. The six-word burst used 321.04 pJ per useful result including
fill and drain, and 216.09 pJ per occupied cycle. The [DOT8 gate
comparison](../../../wave-physical/surfing/burst_energy/README.md) uses
one dot unit and reports energy per CPU command separately.

The [eight added clock loads](../../../wave-physical/surfing/registered_pvt/README.md)
bring all FF clock slews inside the characterized range. Their transistors
count toward the 57,885.52 µm² total. Their wiring is unmodeled. FF at
595 ps and SS at 3,290 ps pass the nominal six words with capture at
n+2 and partial pulse overlap. The TT repeat stays off the frontier
because those six words do not test the 624 ps reset failure.

The [640 ps test with this boundary](../../../wave-physical/surfing/readout/registered-tile-640.json)
reads all 240 output bits correctly at 2,720 ps. Bit 30 holds its value for
18.368 ps against a 38 ps requirement, so this point stays off the frontier.

At 640 ps the [original circuit](../../../wave-physical/surfing/compact_rc/evidence/tile640_coupled.json)
reads all 240 bits correctly. One driver and two sinks miss reset.
Changing [the wire guides](../../../wave-physical/surfing/compact_repairs/rails.svg)
keeps the cells in place and enables the [revised circuit](../../build/surfing.html#guided)
to pass the original six words and [six more](../../../wave-physical/surfing/compact_rc/evidence/guide640_heldout.json).
At each handoff all 256 new products rise before the previous word's first
receiver pulse. A [seven-word burst](../../../wave-eda/surfing/transfer/routed/guide640_complement_observed.json)
also passes the fixed read and both ±20 ps checks. The
[nine-word test](../../../wave-eda/surfing/transfer/routed/guide640_extremes_observed.json)
loses bit 18 at the early 1,900 ps check. Moving the center to 1,940 ps
restores all 360 bits, but `n331` only resets to 0.2217 V. Neither read
qualifies. The separate fitted replay flags 106 possible read failures
at the original 1,920 ps center.

The revised circuit passes [six](../../../wave-physical/surfing/compact_rc/evidence/guide660_coupled.json),
[nine](../../../wave-eda/surfing/transfer/routed/guide660_extremes_observed.json)
and [ten](../../../wave-physical/surfing/compact_rc/evidence/guide660_extended.json)
word bursts at **660 ps** and a fixed 1,940 ±20 ps read. The nine-word
run uses the sequence that failed at 640 ps.

The TX4 route grounds the coupling capacitors. Its 700 ps
[carry test](../../../wave-physical/surfing/compact_wire/evidence/carry700.json)
misses reset on `n1202` and two sinks. The
[resized buffers](../../../wave-physical/surfing/compact_wire/evidence/common_trim700.json)
pass both bursts at a 2,000 ps read.

The [coupled TX2 corner tests](../../../wave-physical/surfing/routed_pvt/README.md)
include six-word ±25 mV splits at TT680 and guided TT640. Both pass.
The [opposing logic and clock shifts](../../../wave-physical/surfing/routed_pvt/guide_fast_clock.json)
also pass the initial six inputs with a 1,920 ±20 ps read.
The nominal nine-word failure still disqualifies guided TT640. At SS
both layouts pass at 2,160 ps. The original read moved from 6,120 to
6,170 ps after the early sample failed. The guided read stayed at
6,140 ps. Guided FF430 passes after reset. Counting from power-on includes
four receiver transients during clear. The automatic FF450 startup run
has a solver warning and stays off the frontier. The
[FF450 test with explicit supply ramp and clear](../../../wave-physical/surfing/routed_pvt/ff.json)
passes all six words with a 1,250 ±20 ps read.

The [component estimates](../../../wave-physical/surfing/area/COMPACT.md)
include separate timing, interface and padding costs. Smaller footprints
receive a rate only when a matching connected circuit passes.

## Read the evidence

- The [static sweep](../../../wave-eda/variation/pareto/sweep.py) checks
  receiver setup and hold, launch timing, internal separation and pulses.
  It includes 20 ps uncertainty and source error of 5 ps plus 1,000 ppm.
  The ±5% stress also reserves 20 ps differential skew and shifts the
  launch bank by 5% of its largest offset. Earlier
  [calibration comparisons](../calibration/robust/validation/README.md)
  reported that extra shift separately. Each corner gets its own clock.
- **STA + VCS** restricts each layout and edge to its fastest passing
  nominal SDF stream inside the selected static window. The routed netlist,
  period, corner and zero-phase edge must match. Gate simulation checks a
  finite stream. The variation allowance comes from static timing.
- **Optimistic wave phase** picks the midpoint of the legal phase interval
  at the fastest period. Other offsets can reduce latency. For example, at
  1 ps resolution, `tile_k3b` reaches 1,720 ps at edge 3 plus 338.5 ps.
  That puts four launches ahead of capture at 5,498.5 ps. The one-cycle
  control and registered pipelines remain at zero phase.

[Recorded frontiers](results.json) list each layout by name and capture
edge, with `f` marking a free phase. Settings give area, period and capture
latency in µm², ps and ps. A point wins a budget if no other point improves
one objective without worsening another. Equal coordinates tie. The
three-objective filter considers both area and latency alongside period.

## Compare one surfing dot

On the [surfing plots](../../build/pareto.html#surfing), P markers show
four independent copies of a tested dot. Each copy keeps its measured
launch interval and read latency. Area is four times the occupied cell
footprint, excluding external registers and shared wiring. Select a marker
to inspect the single-dot power, energy and placed area. These projections
stay outside the tile schedules and frontiers. Clear **Dot projections**
to hide them. The [routed Folded reference](../../../wave-physical/surfing/compile_tx2/ROUTED.md)
uses its own six-word holdout.

Select a routed projection in the legend to see its core area and
single-dot density. The legend divides the tile rate by four times the
dot's cell area. The inspector divides the dot rate by its placed core
area, including empty sites. P7 identifies Weak, P8 identifies Single
rail · FAST and P9 identifies Folded. Balanced runs start at P10.

Open [P15 and variants · 12 fresh words](../../build/pareto.html#surfing/variants)
to compare the same inputs at each dot's tested period. Search by marker,
layout name or period. [P15](../../build/pareto.html#surfing/P15) is the
1,480 ps lean two-bank reference. P16 is the 1,260 ps retimed five-bank
layout. The lean variants start at P17.

| Marker | Change | Period (ps) |
| --- | --- | ---: |
| [P17](../../build/pareto.html#surfing/P17) | Trim two delay cells | 1,472 |
| [P18](../../build/pareto.html#surfing/P18) | Use direct majority carries | 1,470 |
| [P19](../../build/pareto.html#surfing/P19) | Shorten pulses on the P15 route | 1,403 |
| [P20](../../build/pareto.html#surfing/P20) | Advance three gates into the first bank | 1,420 |
| [P21](../../build/pareto.html#surfing/P21) | Stagger E and separate two carry terms | 1,385 |
| [P22](../../build/pareto.html#surfing/P22) | Refit the P20 pulse schedule | 1,360 |
| [P23](../../build/pareto.html#surfing/P23) | Split the first pulse trees into parallel branches | 1,350 |
| [P24](../../build/pareto.html#surfing/P24) | Compute carry terms before the first bank | 1,270 |
| [P25](../../build/pareto.html#surfing/P25) | Shorten E to 138 ps on the P24 route | 1,230 |
| [P26](../../build/pareto.html#surfing/P26) | Adjust the P24 schedule for directed inputs | 1,258 |
| [P27](../../build/pareto.html#surfing/P27) | Use the rapid route with 116 ps E pulses | 1,180 |
| [P28](../../build/pareto.html#surfing/P28) | Refit the P27 timing on the directed trace | 1,260 |
| [P29](../../build/pareto.html#surfing/P29) | Refit the P24 route on directed and random traces | 1,360 |
| [P30](../../build/pareto.html#surfing/P30) | Shorten product paths and lighten E branches | 1,220 |

P24 through P30 passed the 32 nominal words at TT. P24 reached
166.71 Gdots/s/mm² of core and projected 86.40 Gtiles/s/mm² of cells
at 6.461649 occupied pJ/dot. P25 shortened the gap to Weak's 820 ps
interval from 450 to 410 ps. Its measured core density was
172.13 Gdots/s/mm² and its four-copy projection was
89.21 Gtiles/s/mm² at 6.428307 occupied pJ/dot.

P24 and P25 returned all 12 sums in a separate directed stress burst.
P24 missed two D guards. P25 missed one. At `pin_l0_37_d` on
word 5, the hold margins were 15.153 ps and 10.523 ps respectively
against a 30 ps guard. P26 passed the directed burst and missed
two D guards with random seed 46293. P27 missed three D guards in
each of those bursts. The chart retains the nominal measurements and
excludes settings with a stress failure from the winners and dot frontiers.
The **Stress** column links to the measured checks. Word indices start at zero.

The [refitted schedules](../../../wave-physical/surfing/single_rail/RESULTS.md#stress-and-the-1-ns-control)
use some of the extra inputs during calibration. The chart labels a
repeated test on those inputs as a calibration replay. For P29 this
includes both the directed sequence and random seed 46293.

P30 passed all 68 launches at a fixed read of 2,925.799 ps.
These include the 32 nominal words, the 12 directed words and
12 random words each from seeds 46293 and 57441. Its period is
400 ps longer than Weak's. At 6.367429 occupied pJ/dot it reaches
173.54 Gdots/s/mm² of core and projects 88.96 Gtiles/s/mm² of cells.

P23 used 6.427692 occupied pJ/dot at 1,350 ps. Its 1,310 ps trial
returned all 32 sums correctly but missed a holdout D guard.
The [1,180 ps lookahead trial](../../../wave-physical/surfing/single_rail/evidence/near_ns/look1180e114.json)
also returned all 32 sums. Holdout word 1 left just 22.926 ps of hold
at `pin_l1_42_d`. Both trials appear under
[Single-rail dot trials that missed timing](../../build/pareto.html#surfing/rejected).

The [1,000 ps short-carry trial](../../../wave-physical/surfing/single_rail/evidence/near_ns/short1000e104.json)
missed four D checks and seven E pulse checks in training. At
[1,160 ps](../../../wave-physical/surfing/single_rail/evidence/near_ns/short1160.json),
the E pulses at `l1_42` and `l1_43` lasted 87.278 ps on launch 0
against a 90 ps minimum. Neither trial had a common read, so the
chart reports the failing checks without a rate.

**Meets both** requires occupied energy at or below P15's 7.040587 pJ/dot
and at least P15's density on both area measures. The chart uses unrounded
values. Dividing cell density by four gives the projected tile density.
Occupied energy averages complete launch periods after the first read.
Full burst energy includes fill and settling. The
[matched measurements](../../../wave-physical/surfing/single_rail/BALANCED.md#compare-the-lean-variants)
show how these quantities differ.

For narrow pulses the inspector shows the lowest E peak, shortest E
width and minimum FAST lead and trail across the four bursts.

Search for [P15 tile](../../build/pareto.html#surfing/p15_tile_tt)
to inspect its ▼ marker in the mixed TT comparison. The
[shared 2×2 tile](../../../wave-physical/surfing/single_rail/TILE.md#routed-results)
uses 64 operand pins and four common pulse roots. It launches every
1,850 ps and reads all 40 bits at 3,856.962 ps. The routed tile reaches
58.22 Gtiles/s/mm² of cells at 30.56 pJ/tile over nine occupied periods.

The [shared P24 tile](../../build/pareto.html#surfing/p24_tile_tt)
passed all 1,280 bits at a 1,700 ps period and a 3,312.146 ps read.
It reaches 64.54 Gtiles/s/mm² of cells at 28.46 pJ/tile over ten
occupied periods. Its earlier read includes one extra period. The
[matched tile comparison](../../../wave-physical/surfing/single_rail/RESULTS.md#shared-22-tile)
uses launches 3–11 for each tile.

The [refit P24 tile](../../build/pareto.html#surfing/p24_tile_1550_tt)
uses the same route at a 1,550 ps period and a 3,302.796 ps read.
It passed all 1,280 bits with 71.819 ps of minimum D stability.
The tile reaches 70.79 Gtiles/s/mm² of cells at 27.79 pJ/tile over
nine occupied periods. Clear **Dot projections** to hide the
independent copies and keep the measured tiles visible.

Run `make pareto-view` from `wave-lab` and open [Single dot · FAST and Weak](../../build/pareto.html#dot).
The [compiler experiment](../../../wave-physical/surfing/compile_dot/fast/README.md)
measures one four-product dot at TT. The two estimated-wire views use a 720 ps period.
The placement RC view compares Weak and Repaired FAST on 12 fresh words.
The lumped-load view compares Folded, Weak, Per-gate FAST and Compact FAST
on six holdout words. Compact FAST failed the placement carry burst used
to select the repair. That failure appears below the chart.

The [routed comparison](../../../wave-physical/surfing/compile_dot/fast/routed.json)
shows Weak passing at 820 ps and Repaired FAST missing a bit on the
511 → 512 transition. The [single-rail experiment](../../../wave-physical/surfing/single_rail/README.md)
uses FAST relays between ordinary gates. The inspector shows its
2,460 ps tested period alongside the 2,808 ps static timing estimate.
The inspector shows how many interleaved copies would meet or exceed
one Weak dot's rate. It multiplies core area and occupied power by that
count, assuming the same switching activity per copy. Weak includes
transmitters and storage receivers. The single-rail projections exclude
interleaving, phase generation and external I/O.

Within each view, the frontier favors higher throughput per placed core
area and lower occupied power. Switch the horizontal axis to compare
whole-burst energy per result, including fill and settling. Each wire
model and launch period has its own comparison.

The builder reads [balanced single-rail runs](../../../wave-physical/surfing/single_rail/evidence/optimized.json)
when present. See the [mapping and replay guide](../../../wave-physical/surfing/single_rail/BALANCED.md)
for the cut search, input balancing and route archives.
Each entry uses a distinct design name. The eight training words set the read time.
Both the 12 fresh words and the six challenge words must pass at that
fixed read with at least 20 ps of margin on each side. The 12-word burst
supplies the power and energy figures. Each P15 variant must also pass
a separate six-word holdout. The builder checks the
[additional single-rail trials](../../../wave-physical/surfing/single_rail/evidence/near_ns/)
against their route archives and the same four bursts. Their saved
marker numbers preserve links to individual trials. Expand
**Single-rail trials that missed timing** to see the rejected intervals
and their internal checks. Select a balanced period in
**Single-dot comparisons** to inspect the measured values.

## Refresh the evidence

From `wave-lab`, use `make pareto-check` to detect changes to the checked
measurements. After adding evidence, run `make record-views`. It recomputes
the [transistor comparison](../surfing/comparison.json) and [frontiers](results.json)
in memory, replaces both snapshots, then checks and rebuilds the comparison, waveform and [RV32 pages](../../traceview/rv32/README.md).
Use `make refresh-views` to leave the snapshots unchanged.
