# Inspect a receiver edge

Build a self-contained HTML file from one or more checked [VCS gate runs](../../wave-physical/gate/README.md). From `wave-lab`, pass the local log directories printed by the [CAE launcher](../scripts/cae.sh). For example, after the parity run, substitute the actual run name for `run.ID`.

```sh
python3 -B traceview/render.py ../wave-physical/build/vcs/run.ID
python3 -B -m unittest discover -s traceview
```

Open `build/traceview.html` directly in a browser. Add more run directories to the first command to compare designs. The renderer reads the original event logs, checks them against `pin_checks.json` and the simulator's pass markers, and compares each expected bit with the stimulus log when present. It rejects failed or incomplete cases. Summary JSON alone contains no waveform.

## Find the wrong launch

1. Choose a two-cycle run and select **Next differing bit**. At receiver edge `n`, the rows show the launch ID and expected bit for `n − 2` and `n − 1`. Equal predictions cannot distinguish the two indices.
2. Switch to the longer TT period of the same design. The viewer keeps the edge number and pin fixed. With the same input stream, the newer word can reach D in time to replace the intended result. Try 3000 and 9000 ps for the `csa2` dot product or 900 and 2000 ps for parity.
3. Choose **Next pulse** to find two changes that return D to its previous value between edges. Select a transition below the plot to zoom in. The axis shows the offset from the selected edge in femtoseconds. The header and D transition buttons show absolute times.

The arrows mark local receiver clock edges from `C` records. Launch IDs identify successive words. The original parity logs omit launch clock timestamps. The D trace includes every logged change through the final `E` record. The two timing bands show the [pin checker's](../scripts/verify_trace.py) rise and fall limits, including uncertainty. A passing trace covers only the simulated stream and delay model.

## Inspect an automatically selected clock

Pass the [closed-loop](../../wave-physical/closedloop/) run directory to the same command. Keep its staged inputs, checks, simulation logs and traces together. The renderer replays the clock and sensor checks for all three corners and compares Q with the expected bit 0.9 periods after each capture. It needs the sibling `wave-physical` checkout to run those checks. The generated HTML works offline on its own.

The corner buttons show the two raw tap readings, clock code and selected period. Switch corners to hold the launch ID and output bit fixed. Expand the clock history to see the sensor observations, lock, drain and restart times. Each corner is a separate simulation with a modeled clock source. The D and Q plot covers the main stream through the final observation on the selected pin.

For a 2×2 tile, choose a sum `C[row,column]` to view its four products. The selection keeps the same bit position within each 10-bit sum. The input clock range uses the monitored first edges and checked period across the launch bank. Select a Q transition to zoom in on its delay from the receiver edge.
