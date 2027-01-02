---
name: gem5-cpu
description: Use when choosing, tuning or studying a gem5 CPU model. Pipeline widths, reorder buffer, queues, branch predictors, IPC, speculation and the pipeline view.
---

# CPU models and the pipeline

Before you change gem5's C++ code here, read `src/cpu/AGENTS.md` in gem5's source.

| Model | Shows | Does not show |
|---|---|---|
| `atomic` | What the program does | Any timing |
| `timing` | Waiting for memory | A pipeline |
| `minor` | An in-order pipeline | Out-of-order execution |
| `o3` | Out-of-order execution and speculation | Any particular real CPU: its default settings are generic |

## Change an o3 CPU

`create_board(cpu="o3")` writes a board. Add these lines after `processor = ...` and save it with `write_board`:

```python
from m5.objects import BranchPredictor, TAGE_SC_L_64KB
for core in processor.get_cores():
    core.core.numROBEntries = 128
    core.core.issueWidth = 4
    core.core.branchPred = BranchPredictor(conditionalBranchPred=TAGE_SC_L_64KB())
```

- Each processor core in the script holds the real CPU object in `.core`.
- Settings and their defaults: `src/cpu/o3/BaseO3CPU.py`. Widths: `fetchWidth`, `decodeWidth`, `renameWidth`, `issueWidth`, `commitWidth`. Buffers:
  `numROBEntries`, `LQEntries`, `SQEntries`, `numPhysIntRegs`.
- Change what belongs together. A larger reorder buffer does little when the registers or the load queue fill up first.
- Predictors: `src/cpu/pred/BranchPredictor.py`. Conditional ones include `LocalBP`, `TournamentBP`, `BiModeBP`, `TAGE`, `LTAGE` and `TAGE_SC_L_64KB`.
  Older scripts set `branchPred = TournamentBP()` directly; in v26 it goes inside `BranchPredictor`.

## Read the result

| Question | `stats` pattern |
|---|---|
| How fast? | `core\.ipc$` |
| Wrong branch guesses | `mispredicted_0::DirectCond$` |
| Work thrown away | `squashedInsts` |
| What is full? | `rename.*FullEvents` |

From one test, a loop of 60,000 branches over 600 random bits: `TournamentBP` had 4611 wrong guesses and an IPC of 1.87, `TAGE_SC_L_64KB` had 527 and
1.98. With only 64 bits both learned the pattern and were equal. So choose a program that is hard for the part you study.

## See the pipeline

`start_run(debug_flags=["O3PipeView"])` for a short program, or `trace(run_id, ["O3PipeView"], seconds=0.2)` on a live run. Then
`pipeline(run_id, pattern=...)`. It also saves `konata.log` for the Konata viewer.

- `retire:0` in the trace means the instruction was squashed: it ran only speculatively.
- A long gap before `issue` means it waited for its inputs; between `issue` and `complete`, for memory; before `retire`, for older instructions.

## Check that it works

1. `board_map(name, filter="cores.core")` shows the new setting. A setting with a wrong name stops `check_board` with an error.
2. The program gives the same answer as on `atomic`. A CPU model may change only the time.
3. The result moved in the direction you expect, and `stats` shows why. If not, or if the run fails: `gem5-debug`, then come back here.

## Next

- `gem5-experiment` to compare the designs fairly.
- `gem5-memory` if the CPU mostly waits for memory.
- `gem5-extend` to write a new predictor or unit.
- `gem5-power` for what the change costs in power.
