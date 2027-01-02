---
name: gem5-board
description: Use when creating, connecting, checking or changing a gem5 board or machine (number of cores, caches, memory size, disk, PCI, Ethernet and other devices).
---

# Build a gem5 board

1. `setup_status`. If something is missing, `setup_build`, then check again.
2. Choose the workload:
   - One program, no OS: `compile_guest`, then `create_board(program="programs/x")`. Fastest way to test CPU and cache settings.
   - Linux: `make_disk`, then `create_board(disk="disks/x.img")`. `make_disk(system="alpine")` gives Alpine Linux instead of a bare
     BusyBox; `system` also takes the path of a root filesystem .tar.gz.
   - ARM or RISC-V: `setup_build(isa="ALL")` once, then pass the same `arch="arm"` or `arch="riscv"` to `compile_guest`, `make_disk`
     and `create_board`. No KVM there: use `cpu="atomic"`. Linux reaches the shell in a few minutes.
3. Choose the CPU:

| CPU | Use it for |
|---|---|
| `atomic` | boot debugging: full tracing, breakpoints, exact replay. About 1 million instructions per second, so a full Linux boot takes many minutes |
| `timing` | memory timing with a simple CPU |
| `minor` | in-order pipeline |
| `o3` | out-of-order pipeline: IPC and speculation studies; slow |
| `kvm` | reaching a shell in seconds. No instruction trace, no breakpoints, and guest timing is not realistic |

   To study a program under Linux, boot on `kvm` with `switch_to="o3"` and have the guest run `m5 workbegin 0 0` just before the program.
4. Read the result of `check_board`. It builds every part without simulating, so wiring mistakes show up in seconds. Fix every WARNING before booting.
5. `board_map(name, filter="l1d", ports=True)` shows a part's parameters and what it is connected to.
6. `start_run(board, until="/ # ")` starts it and waits for the shell. It returns early on a kernel panic.

## Boot once, then experiment

A Linux boot on `atomic` or `o3` takes many minutes. Do it once on KVM and continue elsewhere:

1. `create_board(cpu="kvm", disk=D)` and `create_board(cpu="o3", disk=D, kernel="resources/vmlinux-5.15.180")`, without `switch_to`.
2. `start_run(kvm_board, run_id="boot", checkpoint=True, until="/ # ")` saves the machine by itself when the OS is up, before the
   disk's `run` commands, so each restore runs them from their start. `control_run("boot", "checkpoint")` saves it at any later moment.
   Then `boot_report("boot")`: go on only if its verdict is that the boot is correct.
3. `start_run(o3_board, restore="boot")`, as often as needed. CPU model and caches may differ; kernel, disk, memory and cores may not.

On ARM and RISC-V the same works with `cpu="atomic"` in place of `kvm`.

For three cache levels add `l3="2MiB"`; `stats([run_id], "l[123].*overall(Hits|Misses|MissRate)::total")` compares the levels.

## See the pipeline

On an `o3` board: `start_run(debug_flags=["O3PipeView"])` for a short program, or `trace(run_id, ["O3PipeView"], seconds=0.2)` on a live
run. Then `pipeline(run_id, pattern=...)`. It also saves `konata.log`, which the user can open in the Konata viewer.
`retire:0` in the trace means the instruction was squashed: it ran only speculatively, and the program never saw its result.

## Anything create_board cannot express

Generated boards are normal gem5 scripts. Read `boards/<name>.py`, change it, and save it with `write_board`. Extra devices, other
branch predictors and other caches all go this way. Devices are in gem5's `src/dev`: disk controllers in `storage`, PCI in `pci`, Ethernet
cards, links and switches in `net`.

Connection rules when wiring by hand: a CPU-side port connects to a memory-side port. Buses take many connections, other ports take one.
Every CPU needs its interrupt controller, and devices need both an address range and a path from the CPU (bridge or I/O bus).

## Check that it works

1. `check_board` says OK and has no WARNING.
2. `board_map(name, filter=...)` shows the setting you changed, with its new value.
3. A short run reaches its end or its shell prompt. If not, go to `gem5-debug` with the `run_id`, and come back here with the cause.

## Next

- `gem5-debug` when a run fails or its numbers look wrong.
- `gem5` to find the skill for what the machine is for.
