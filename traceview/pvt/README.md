# Compare clock settings across operating points

Run `make pvt-view` from `wave-lab` and open `build/pvt.html` in a browser.
The page works offline. The [evidence checker](../../reports/calibration/pvt/check_pvt.py)
matches each preset to the routed sensor and datapath at the same Liberty point.

Select either row in **Voltage only** to see why the tile cannot use one setting
for FF at −40 °C and both supplies. The diamond marks the table request. The
ring marks the setting with the largest local margin for that row. The sensor
cannot distinguish those supplies. Select **TT vs. SS** to see the wrong
receiver bit and a retuned control at SS −40 °C and 1.60 V.

Switch **Controller** to **Four taps** to compare the new table at the same
point. Each count is the first 10 ns capture that sees the transition. The
rising and falling counts must agree. The new sensor distinguishes the two
FF points and selects 3,400 ps at 1.56 V and 3,000 ps at 1.65 V.

The **Datapath** menu switches to the binary dot product. Each chart uses its
own clock table and static timing grid. The VCS column appears where the
archive includes gate runs. These use a modeled clock source and annotated
delays for the sensor and datapath. The selected point names the controller
implementation used in each run.

The [ngspice results](../../../wave-physical/pvt/analog/README.md) show
the two-tap sensor alone at matching points. At TT, 25 °C and 1.80 V,
ngspice gives code 1 while Liberty gives code 2. The chart uses Liberty
for both the sensor and the datapath.

Run `python3 -B -m unittest discover -s traceview/pvt` from `wave-lab` to
check the data joins and embedded chart.
