# Choose launch timing before a disjoint test

From `wave-lab`, run the [block workflow](../../../scripts/surf_block.py)
to try a bounded set of clocks. It records the chosen configuration,
all attempted training runs and the decision on a new input sequence.

```sh
python3 -B scripts/surf_block.py --example --auto --out build/clock_example
python3 -B reports/surfing/training/audit/check_run.py build/clock_example
```

Use a fresh output directory. The example uses ideal wiring and
lumped loads. For extracted wiring, use the driver's `--route DIR`
with a matching layout, or `--routed` to request a new route. See
[the lab guide](../../../README.md) for setup and block inputs.

The checker replays the launch search from the saved raw measurements.
It checks the graph, model, deck and sample hashes, reproduces the
attempts and recomputes the final delay and both margins. It uses
the saved analog pulse reports. It does not rerun circuit simulation
or prove a modified block equivalent to the original RTL.

A successful check reports `verified: holdout`, the period, read code
and number of attempts. A completed training run can be inspected with
`--training-only`. This gives no permission to release a data stream.

## Launch policy

The [selector](operating.py) receives a graph, known-answer training
words and a simulator callback. No holdout observations enter selection.
It checks input and output widths and requires both values on each
output bit. The [source generator](../../../../wave-physical/surfing/compile/emit.py)
uses 30 ps clock and input ramps. Both clock levels must last longer
than the ramp and the data shift must lie strictly between −T/2 and T/2.

The primary grid uses 50% high time and data changes centered 70 ps
after the rising edge. The clock period is the interval between
successive launches. The read code specifies a separate delay for
the asynchronous outputs. A longer read delay does not slow the input
stream or repair an internal pulse.

| Model | Primary periods (ps) | Recovery trials as period / high width / data shift (ps) |
| --- | --- | --- |
| TT | 640, 680, 720, 800 | 680 / 340 / +20, 720 / 360 / +20 |
| FF | 430, 450, 500, 550 | 450 / 225 / 0, 500 / 250 / 0 |
| SS | 2160, 2400, 2640 | 2400 / 1200 / −40, 2400 / 900 / −40 |

These are search limits. The experiments do not establish a safe
interval between listed periods. The caller supplies the simulated
corner. The runtime phase comparison sees digital samples only.

1. Before simulation, record the candidate order, clock assumptions,
   graph hash and selection code hashes in the policy returned by
   `operating.policy`. The run's `policy.json` covers the wider
   compiler, tools and reference evidence. The clock-specific policy
   and hash are embedded in `selection.json`.
2. Try the shortest listed period first. At that period, run all
   explicitly requested duty and offset combinations. Round high time
   to the nearest whole ps with ties up. Skip duplicate sources and
   physically overlapping ramps. A negative estimated margin by itself
   cannot disqualify a trial.
3. Apply the [digital comparison](BLOCKS.md) at 64 phase steps per
   period, starting at 0.5 T. Leave at least
   `max(5, 2 + ceil(graph depth / 3))` periods after the final launch.
   Scan through the final whole period minus 0.5 T. This allows a
   longer read on deep logic. Incomplete or unbracketed sweeps inhibit
   the candidate.
4. Require the entire [electrical audit](../../../../wave-physical/surfing/compile/check.py)
   to pass. For the proposed read, the nearer edge of the common
   10%/90% Q interval must be at least `25 + ceil(read_ps/1000)` ps away.
   The excess is the reserve. Among passing configurations at the
   first successful primary period, choose the largest reserve. Ties
   follow the listed order.
5. If **all** primary trials failed, the default search can try two
   recovery points. The [duty model](../../../../wave-physical/surfing/compile/duty.py)
   projects changes in launch setup and hold, pulse width and overlap
   from the same two adder and Hamming-distance training runs at each
   corner. It tries 375, 500 and 625 thousandths and a second data phase
   from the projected setup and hold balance. Exclude primary points,
   rank by largest projected minimum margin, then shorter period and
   listed order. Test the first two alternatives in that order and stop
   at the first measured pass. The estimates cannot prove pulse height,
   reset or data-dependent behavior. The table shows the resulting
   alternatives with the archived references.
6. Freeze the timing and use it unchanged on one disjoint burst.
   A holdout failure terminates this run. The search never selects
   a new setting from the failed challenge.

To specify a different launch grid, supply `--periods` in ps,
`--duties` in thousandths and `--offsets` in ps. Explicit duty or
offset lists disable recovery. For example, the following command
permits up to eight primary training runs and stops before the holdout.

```sh
python3 -B scripts/surf_block.py --example --auto --periods 680 720 \
  --duties 500 625 --offsets 70 20 --stop-after train --out build/clock_grid
```

## Interpret a rejection

Consult `selection.json` for the trial order, measured errors and
read reserves. A complete electrical failure can reject one point
and continue. Missing files, a solver error or mismatched provenance
stop the search. If the grid is exhausted, there is no setting under
the declared policy. An exhausted grid says nothing about untested
periods, different wiring or an alternate arithmetic implementation.
Once selected, the prediction appears in `plan.json`. Require a
successful holdout in `run.json` and a matching `release_code` in
`audit.json` before treating the simulated point as qualified.
