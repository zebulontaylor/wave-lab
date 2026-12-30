# Inspect arrival spread by level

Run from `wave-lab` with Python 3.10+ to build the offline page.

```sh
python3 -B reports/dispersion/explorer/build.py
python3 -B reports/dispersion/explorer/build.py --check
```

Open `build/dispersion.html` in a browser. The check compares the file
byte for byte with a fresh build from the saved tables.

Use `--dot-dir` to read another set of pulse tables and `--output` to
write a separate preview. Pass both options again with `--check`.

Move across either plot or use the slider and arrow keys to inspect a
level. **Pulsed dot** compares [SPICE pulse arrivals](../dot/levels.csv)
across eight words. Toggle **Original** and expand **Bit 8 at XOR 474**
to compare the failed launch 2 with the faster timing chain. The read
column checks the stored sums at 2,000 ps without a cut and 3,000 ps with
a cut. Select **All + L8** or **Logic + L10** to put the register bank
after level 8 or 10. The slider visits each selected cut twice to show
incoming pulses and the relaunch. A failed bank ends the trace before
relaunch. **Method** lists its first error.

**Shuffled** keeps the logic-only FAST count at each level and changes
which gates receive it. The page lists schedules missing from the saved
tables.

**Launch shift** uses the [model replay](../tree_replay/README.md) on
10,240 held-out words. The dashed lines show the largest change for one
net on one word when the launch moves from −35 to +35 ps. Select
**All three offsets** to pool the early, nominal and late arrivals.

**Routed dot** uses [static timing](../tree_sta/levels.csv) at 3,444 ps.
Expand **Output bit timing** to compare capture limits and slack for each
sum bit at the second clock edge.

Open `build/dispersion.html#words` for [receiver transitions](../matched/analysis.md)
on the nine layouts at TT 3,444 ps. The default compares the 15-delay
latch layout and the falling-edge flops at launch 129. Choose any pair
and enter a launch from 1 to 9,999. Launch zero has no previous capture.

Select **Glitches on launch 4,047** to see pulses on unchanged bits
5 and 8. **Edges by bit** lists every D transition in order. The changed
span uses the final edge on each changed bit. The all-edge span covers
every transition in the interval. The percentile curves include only
launches with at least two changed bits.

Open `build/dispersion.html#fork` to inspect the [carry-fork sweep](../saturation/README.md).
With **Gate 493** and **Fixed** selected, **Hold 492 at** sets the
second delay in 10 ps steps. Select **Both equally** and extend the
range to see the late paths switch. **Early only** holds late arrivals
fixed. The internal bound covers gate separation. A shared capture edge
also needs setup and hold margin at every output.

Each tab updates the address. Use the browser’s back and forward buttons
to revisit a comparison.

The [extracted adder](../arithmetic/README.md#check-the-routed-adder)
shows the full range of arrivals and the largest shift for one signal on
one launch. Select launches 1–3 to exclude startup.

The [parity tree](../routed/README.md) uses static timing bounds.
The [chain](../chain/README.md) uses sampled SPICE arrivals and
[tracked timing steps](../tracking/README.md). The last two views use
the [isolated gate model](../bounds/README.md) and its
[assist spacing sweep](../sparse/README.md).
