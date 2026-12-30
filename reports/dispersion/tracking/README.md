# Predict the timing step from an unassisted chain

Use the [grounded control](../chain/README.md) to set the timing step
at each process corner. For the zero-offset trial, take the median delay of
gates 4 through 23, excluding startup and the terminal load. Multiply
the selected TT step of 57 ps by the ratio of local to TT median delay.
Round to 0.1 ps. Keep the original 960 ps period, nine offsets and loads.

| Process | Grounded median (ps) | Step (ps) | Spread at fixed 57 ps (ps) | Spread with scaled step (ps) | Center arrival with scaled step (ps) |
| --- | ---: | ---: | ---: | ---: | ---: |
| FF | 54.262 | 42.5 | 73.77 | 0.132 | 1029.57 |
| TT | 72.776 | 57.0 | 0.055 | 0.055 | 1371.09 |
| SS | 102.599 | 80.4 | 263.72, reset failed | 0.052 | 1923.20 |

Each spread is the latest minus earliest rising edge at gate 24
relative to nominal launch. Holding the step at 57 ps gave 48 failed
reset checks at SS. All eight new runs passed those checks, including
both adjacent step settings. Center arrival still shifts by almost
894 ps across processes. An external sampler needs to accommodate
that shift even when arrivals at one corner cluster tightly.

Halving the maximum timestep from 2 to 1 ps changed the FF and SS
spreads to 0.126 and 0.052 ps. These are interpolated crossings.
The tiny residuals show contraction in the simulation. They give no
sub-picosecond hardware guarantee.

A slower timing pulse sometimes buys additional alignment. Moving the
FF step by −1 or +1 ps gives spreads of 1.397 or 0.011 ps. The corresponding
SS spreads are 0.265 and 0.014 ps. The +1 ps step also adds about 22 ps
to the zero-offset arrival in each case. The test uses ideal pulse sources
and ground-delay measurements from the same circuit. It omits the cost and
error of a physical replica, controller and timing distribution.

## Reproduce

From `wave-lab`, run the offline test with Python 3.10+ or repeat the
transients with the [chain prerequisites](../chain/README.md#reproduce).

```sh
python3 -B -m unittest discover -s reports/dispersion/tracking
python3 -B reports/dispersion/tracking/tracking.py
```

The latter command prints the new build directory and the three steps.
The [event table](events.csv) uses the [chain columns](../chain/README.md#read-the-measurements).
The [manifest](manifest.json) records the stimulus, model and waveform hashes.
