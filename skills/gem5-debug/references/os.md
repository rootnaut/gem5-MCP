# Look inside a running OS

For an OS that is up and then hangs, slows down or behaves oddly. For one that does not come up, see [boot](boot.md).

| Question | Tool |
|---|---|
| Which processes are there, and what does each wait for? | `os_tasks(run_id)` |
| Where exactly does one process wait? | `os_tasks(run_id, pid=N)`: its kernel calls, newest first |
| What is each CPU doing now? | `boot_report(run_id)` |
| What did the kernel say? | `kernel_log(run_id)`, also when the console is dead |
| Who calls a kernel function, and with what? | `gdb` with a breakpoint |

These work when the console does not answer, because they read the machine's memory. `os_tasks` works on `kvm` too (boards with one core), and on x86 and ARM.
The default RISC-V kernel names functions only, so its processes cannot be listed: use `boot_report` there.

## A hang

1. `os_tasks` twice, some simulated time apart. Look at processes that are "waiting for a device or lock", and at your own program.
2. The same function both times tells what is missing:

| It waits in | It waits for |
|---|---|
| `do_wait`, `do_poll`, `futex_wait`, `pipe_read` | Another process, input or a lock in the program. Usual for a shell or a parent |
| `io_schedule`, `blk_`, `wait_on_page`, `jbd2_` | The disk: trace `IdeDisk` or `VirtIO` |
| `n_tty_read`, `read_chan` | Typing on the console |
| `mutex_lock`, `rwsem_`, `__down` | A kernel lock: find the process that holds it |
| running, at every look | A loop: `trace(run_id, ["Exec"], seconds=0.2)` |

3. Idle kernel threads (`rescuer_thread`, `worker_thread`, `smpboot_thread_fn`) are normal.

## Stop at the moment of failure

Needs an `atomic`, `timing` or `o3` board, because breakpoints never hit on `kvm`: boot once and restore, see `gem5-board`.

- Kernel crash: `gdb(run_id, ["hbreak panic", "hbreak oops_enter", "continue", "bt"])`
- A program dies: `gdb(run_id, ["hbreak do_exit", "continue", "bt"])`, or `hbreak force_sig_fault` for a bad memory access
- Arguments of a kernel function at its first instruction: registers `rdi, rsi, rdx, rcx` on x86, `x0` to `x3` on ARM

## A program inside the OS

Compile it with `-g` (static programs have fixed addresses). Then tell GDB about it and stop in it:

`gdb(run_id, ["add-symbol-file programs/x", "hbreak main", "continue", "bt", "info locals"])`, with the full path of the program.

An address can belong to another process, so check with `bt` that it is yours. It is much easier to debug the program with no OS, if it does not need one.
