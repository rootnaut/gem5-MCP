---
name: gem5-debug
description: Use when a gem5 run, a simulated OS or a guest program fails, hangs, crashes, prints nothing or gives a wrong result.
---

# Debug gem5 and what runs on it

Work from evidence, and change one thing at a time. gem5 gives the same result for the same board on every CPU except `kvm`, so a
failure can be replayed exactly and looked at more closely each time.

## 1. Where is the failure?

| What you see | Where | Go to |
|---|---|---|
| `check_board` fails, or the run ends at once with `fatal`, `panic` or a Python error | gem5 or the board | Section 2 |
| An OS boot stops, panics or prints nothing | the OS | `boot_report`, then [boot](references/boot.md) |
| The OS is up, then hangs or a process is stuck | the OS | `os_tasks`, then [OS](references/os.md) |
| One program crashes or prints a wrong answer | the program, or gem5 | Section 3 |
| Everything runs, but the numbers look wrong | the experiment | Section 4 |
| Nothing moves any more | any | Two `boot_report`s some seconds apart. The same function twice means a loop: `trace` with `Exec` for 0.2 seconds |

## 2. gem5 or the board

1. `search_log(run_id, file="stderr", tail=40)`. The first `fatal:` or `panic:` is the cause; later lines often follow from it.
   - `fatal` means the user's settings are wrong. `panic` and `assert` mean gem5 met something it does not expect: often a bug.
2. Find the named part with `board_map(name, filter=..., ports=True)`.
3. If the message names a C++ file, read that line in the workspace's `gem5/src` to see what it checks.
4. Look at gem5's own C++ code while it runs: [gem5](references/gem5.md).
5. Trace that part: `debug_flags_list` finds its flag. Start shortly before the failing tick with `debug_flags` and `debug_start`.

## 3. One program

Run it in this order. The first step that fails shows where the fault is.

1. On the real CPU, if it is an x86 program. It fails there too: the program is wrong. (A program with
   `m5_` calls always stops there with an illegal instruction: leave them out for this test.)
2. With no OS on `atomic`: `create_board(program=...)`. It fails only here: an instruction or system call that gem5 does wrong or does not
   have. Look for `unimplemented` or `ignoring syscall` in `stderr`.
3. On `timing`, then `o3`. It fails only here: timing, memory order or speculation.

`gdb(run_id, ...)` works on a program without an OS too: start with `wait_for_gdb=True`.

**When the guest is right and gem5 is wrong.** Take the instruction at the crash address (`objdump -d`), put it in a tiny program, and run
it with no OS on `atomic` and on the real CPU. If the answers differ, it is gem5. `examples/xchg_r8.c` (bundled, usable as `source` in
`compile_guest`) was found this way.

## 4. Strange numbers

- Did the change reach the machine? `search_log(run_id, pattern=..., file="config")` shows the settings that were really used.
- Do the statistics cover only the part you want? A boot before the program, or work after it, hides it. How to mark the part: `gem5-workload`.
- On `kvm` and `atomic`, times and cycles say nothing about the design. Measure on `timing`, `minor` or `o3`.

## After the cause is known

Say what failed, the evidence, and the one setting or line to change. Then:

1. Make the change where it belongs: `gem5-board` for the machine, `gem5-workload` for the program or disk, `gem5-extend` for gem5's own code.
2. Run **the same case** again. It is fixed when the old failure is gone, not when something else works.
3. Go back to the skill that sent you here.

## Next

- `gem5-board` to change the machine and check it.
- `gem5` if the next step is another subject.
