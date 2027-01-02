---
name: gem5-experiment
description: Use when measuring or comparing gem5 designs. Statistics, parameter sweeps over many runs, fair comparisons, checkpoints, long programs, SimPoints and LoopPoints.
---

# Experiments

## Plan

1. Write down the question, the one thing that changes, and the number that answers it.
2. Measure a base design first. Without one, no number means anything.
3. Choose a program that uses the part you change, and mark its measured part: `gem5-workload`.

## Sweep

Give the board script arguments instead of making a board for each value:

```python
import argparse
p = argparse.ArgumentParser(); p.add_argument("--l2", default="256KiB")
a = p.parse_args()
```

1. `write_board` once. `check_board` uses the default values, so give every argument one.
2. `start_run(board, run_id="l2-512", args=["--l2", "512KiB"])` for each value, with a `run_id` that says what it is.
3. Runs go on in the background. Start about as many as the PC has free cores and memory for, then `wait_for` each.
4. `stats([...], pattern)` shows them side by side. Give the user a table: value, result, change against the base.

`create_board` with other values also works for two or three designs. gem5's own `multisim` module runs several simulations from one script; here
use `start_run`, so that each run has its own folder, console and state.

## Is the comparison fair?

- Only one thing differs. Compare the two `config` files: `search_log(run_id, pattern=..., file="config")`.
- The same program, input and measured part, so `simInsts` is equal or nearly equal.
- Compare times (`simSeconds`) when the clock or the number of cores differs. IPC alone is misleading then.
- Caches and predictors start empty. Warm them: run the work once before `m5_reset_stats`.
- gem5 is deterministic: the same run twice gives the same numbers, and repeating proves nothing. With several threads or an OS, small
  changes in timing can change the result, so vary the input or the start and report the spread.
- Report what the model does not cover. gem5 compares designs well; its default CPUs are not a copy of a real product.

## Long programs

An `o3` CPU simulates far fewer instructions per second than `atomic`. See `hostInstRate` in `stats`, and estimate before you start.

| Way | When |
|---|---|
| A smaller input | First choice |
| Boot once, checkpoint, restore on each design | Linux workloads. Steps in `gem5-board` |
| `switch_to` at the measured part | The part before it is long and not interesting |
| SimPoints | One long thread with phases that repeat |
| LoopPoints | Long programs with several threads. Not tested with these tools; gem5's examples are in `configs/example/gem5_library/looppoints` |

**SimPoints.** Run on `atomic` with `processor.get_cores()[0].core.addSimPointProbe(1000000)` in the board script (the number is instructions per
interval). The run folder then has `simpoint.bb.gz`, one line for each interval: this step was tested. Choosing the intervals needs the separate SimPoint
3.2 program, and gem5 then uses `SimpointResource` and `set_se_simpoint_workload`, as in `configs/example/gem5_library/checkpoints`. Not tested with these tools.

## Check that it works

1. Every run ended with the expected exit code and the right program output: `list_runs`, `console_read`.
2. An extreme value (a tiny cache, a one-wide CPU) changes the result. If it does not, the sweep does not reach the machine or the program does not use it.
3. A point that does not fit the curve is a finding or a fault: look at it with `gem5-debug` before you report it, then come back here.

## Next

- `gem5-cpu` or `gem5-memory` to explain why a design is better.
- `gem5-power` to add what it costs.
