---
name: gem5-spectre
description: Use when running or studying Spectre and other speculative or cache side-channel experiments inside a gem5 simulated machine.
---

# Spectre experiment on gem5

Everything stays inside the simulator: the program attacks its own planted secret.

1. Compile both versions with `compile_guest(source='examples/spectre_v1.c')` (the server finds this bundled file): `flags=['-O1']` (vulnerable) and `['-O1','-DFENCE']` (control).
2. `make_disk` with both programs and `run="m5 workbegin 0 0; /root/spectre; /root/spectre_fenced"`, `shell=False`.
3. `create_board(cpu="kvm", switch_to="o3", disk=...)` (without KVM: `cpu="atomic"`). The switch matters: before `m5 workbegin` the
   program runs on the real CPU, and its result says nothing about gem5. `simout.txt` must say `switching CPU model`.
   Quicker, with no OS: `create_board(cpu="o3", program="programs/spectre")`.
4. `start_run`, `wait_for(pattern="SPECTRE RESULT")`, then read the console.

## Is the result real?

- The first line prints cached and flushed read times. If they are close, the timer or cache model is the problem, not the attack.
- Report the vulnerable and the fenced result together. A leak that the fence does not stop is a bug in the measurement.
- The planted string must match. A few right bytes out of 16 is noise.

## What to change

Change one thing, keep both versions, and compare with `stats([run_a, run_b])`: L1/L2 size, branch predictor, reorder buffer
size, CPU model. Edit the board file for options `create_board` does not have.

Expected on the default board: 16/16 bytes leaked, 0/16 with the fence.

## When nothing leaks

Look at the pipeline before changing the attack: `start_run(..., debug_flags=["O3PipeView"], debug_start=T, debug_end=T+35000000)`,
then search for the victim's addresses. `retire:0` means the instruction was squashed, so it ran only speculatively. Compare the
`issue` tick of the leaking load with the tick at which the bounds check completes. Causes found this way:

- The training pattern is regular, so the predictor learns it. Make it irregular.
- The bound shares a cache line with the array, so flushing one evicts the other.
- `shl` waits for the flags of the bounds check. This is a gem5 modelling effect that real CPUs do not have. Use `lea`.
- Probe slots exactly 4096 bytes apart share a few cache sets, and measuring evicts the leaked one. Add one cache line.
- Probe slots closer than a page are filled by prefetchers, which gives confident wrong answers.
