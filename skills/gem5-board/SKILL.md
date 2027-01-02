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

## Anything create_board cannot express

Generated boards are normal gem5 scripts. Read `boards/<name>.py`, change it, and save it with `write_board`. Extra devices, other
branch predictors and other caches all go this way. Devices are in gem5's `src/dev`: disk controllers in `storage`, PCI in `pci`, Ethernet
cards, links and switches in `net`.

In gem5 v26 a processor made by hand needs its own clock: `SimpleProcessor(..., clk_freq="3GHz")`. Older scripts do not have it.

Connection rules when wiring by hand: a CPU-side port connects to a memory-side port. Buses take many connections, other ports take one.
Every CPU needs its interrupt controller, and devices need both an address range and a path from the CPU (bridge or I/O bus).

## Connect two machines (not tested)

Put both systems in one script and join their network cards with an `EtherLink`. The nearest examples in gem5's source are `makeDualRoot` in
`configs/common/FSConfig.py` and `configs/deprecated/example/fs.py --dual`; both are old style, without the standard library. Kernel and disk need a
driver for the card. gem5's distributed mode (`configs/dist`) does not work with `start_run`, because each run is in its own container. `gdb` and
`boot_report` see only one of the two machines. Tell the user this is unexplored before you start.

## Check that it works

1. `check_board` says OK and has no WARNING.
2. `board_map(name, filter=...)` shows the setting you changed, with its new value.
3. A short run reaches its end or its shell prompt. If not, go to `gem5-debug` with the `run_id`, and come back here with the cause.

## Next

- `gem5-workload` for what runs on it.
- `gem5-cpu`, `gem5-memory`, `gem5-gpu` or `gem5-power` to change one part in depth.
- `gem5-debug` when a run fails or its numbers look wrong.
