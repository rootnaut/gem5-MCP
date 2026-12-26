---
name: gem5-boot-debug
description: Use when an OS or kernel on gem5 hangs, crashes, panics, prints nothing, or must be inspected from its very first instruction.
---

# Debug a boot on gem5

Work from evidence, and change one thing at a time. gem5 gives the same result for the same board on every CPU except `kvm`, so a
failure can be replayed exactly and looked at more closely each time.

**Always start with `boot_report(run_id)`.** It says how far the boot got, names known problems and shows each CPU's current function.
For a boot that worked, it gives a verdict, the time of each step, and kernel messages worth a look.

| What you see | Next step |
|---|---|
| gem5 ended with `fatal` or a Python error | Fix the board: `check_board`, then `board_map(ports=True)` |
| Kernel panic or oops | Read the reason, then `gdb` with a breakpoint on the function named in RIP |
| Console empty, still running | `kernel_log`. The kernel may be fine and only the console wrong |
| `kernel_log` empty too | The failure is before `start_kernel`. See "First instructions" |
| Output stopped | Two `boot_report`s some seconds apart. Same function twice means a loop: `trace(['Exec'], seconds=0.2)` |

## First instructions

gem5 loads an uncompressed `vmlinux` and starts it in 64-bit mode at `startup_64`. There is no BIOS, boot loader or decompression.

1. `start_run(board, wait_for_gdb=True)`. The CPU stops before its first instruction.
2. `gdb(run_id, ['info registers rip rsi', 'x/8i $rip', 'x/s 0x90000'])`. Expect rip 0x1000000, and rsi 0x90200 (boot parameters).
   The kernel command line is the text at 0x90000. gem5 does not give GDB the control registers (cr0, cr3, cr4).
3. The kernel starts at physical addresses, so breakpoints on symbol names do not hit yet. Use the symbol's address minus
   0xffffffff80000000: `['hbreak *0x1000019', 'continue']` (the return from `__startup_64`).
4. Walk the milestones: `startup_64` -> `x86_64_start_kernel` -> `start_kernel` -> `rest_init`.
   The boot CPU jumps past the `secondary_startup_64` label, so a breakpoint on it never hits.
   From `x86_64_start_kernel` on, names work: `['hbreak start_kernel', 'continue', 'bt']`.
   The first milestone that is never reached brackets the failure.
5. `delete` a breakpoint before stepping off it, otherwise the first `stepi` reports the same address again. `stepi` with `x/i $rip` through the bracketed part. `['detach']` lets the boot go on.

## Tracing

- `trace(run_id, ['Exec'], seconds=0.2)` on a live run shows each instruction with its function.
- `Faults` shows exceptions, `PageTableWalker` and `TLB` show address translation, `LocalApic` and `I8254` show missing timer interrupts,
  `PciHost`, `IdeDisk` and `Terminal` show device access.
- To see what happened just before a crash: get its tick from `boot_report`, then run the board again with
  `debug_flags` and `debug_start` about 1,000,000 ticks earlier. One microsecond is 1,000,000 ticks.

## Do not

- Leave `Exec` tracing on for a whole boot. It fills the disk.
- Set breakpoints on `kvm`: they never hit there. You can still attach GDB to look at registers and memory (boards with one core).
  To debug something that happens after the boot, save a checkpoint on `kvm` and `start_run(restore=...)` on an `atomic` board.
- Use a compressed kernel (`vmlinuz`, `bzImage`). A stripped `vmlinux` is fine: `create_board` restores its function names.
- Use the 5.4 kernel on `kvm` when `check_board` warns about it. The host's split-lock protection stalls it before it prints anything.
- Trust `bt` too much. The kernels have no debug information, so frames after the first few can be leftovers on the stack.

## When the guest is right and gem5 is wrong

A program that works on a real CPU and `kvm` but crashes on `atomic` or `o3` points at a gem5 bug. Take the instruction at the
crash address (`objdump -d`), put it in a tiny program, and run it with no OS on `atomic` and on the real CPU. If the answers
differ, it is gem5. `examples/xchg_r8.c` (bundled, usable as `source` in `compile_guest`) was found this way.
