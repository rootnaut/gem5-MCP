---
name: gem5-workload
description: Use when choosing, compiling or preparing what runs on a gem5 machine. Programs, disk images, kernels, gem5 Resources, benchmark suites, and marking the part to measure.
---

# Software for a gem5 machine

## Choose the smallest thing that answers the question

| Need | Use |
|---|---|
| Test a CPU, cache or memory design | One static program, no OS: `compile_guest`, then `create_board(program=...)` |
| System calls, threads, drivers or the kernel matter | Linux: `make_disk`, then `create_board(disk=...)` |
| A known benchmark that is ready to run | gem5 Resources, below |
| Only memory traffic, no CPU | A traffic generator: `gem5-memory` |

## Mark the part to measure

Start-up code and the OS boot otherwise end up in the results. Use the functions in gem5's `m5ops.h`. In `G=~/gem5-mcp/gem5` (write the
full path, `~` is not expanded):

```
compile_guest(name, source, flags=["-O1", "-I$G/include", "-Wl,--whole-archive", "$G/util/m5/build/x86/out/libm5.a", "-Wl,--no-whole-archive"])
```

For ARM and RISC-V the library is in `build/arm64` and `build/riscv`.

```c
#include <gem5/m5ops.h>
prepare();
m5_reset_stats(0, 0);
work();
m5_exit(0);      /* ends the run here, so the last statistics are exactly work() */
```

- Use `m5_exit` and not `m5_dump_stats`. gem5 writes its statistics once more when the run ends, and `stats` shows that last block. In one
  test the code after the measured part changed the IPC from 4.70 to 3.94.
- Print results before `m5_exit`, and flush them with fflush.
- Make the compiler keep the work: store the result in a `volatile` variable.
- These functions do not exist on a real CPU: the program stops with an illegal instruction there.
- Under Linux on a `make_disk` disk, the command `m5` does the same: `run="m5 resetstats; /root/bench; m5 exit"`. Its message about `/dev/gem5_bridge` is harmless.

## gem5 Resources

Programs, kernels, disks and whole workloads that the gem5 project publishes and versions: https://resources.gem5.org. In a board script:

```python
from gem5.resources.resource import obtain_resource
board.set_se_binary_workload(obtain_resource("x86-print-this", resource_directory="/home/you/gem5-mcp/resources/gem5"), arguments=["hi", 2])
```

Always give `resource_directory` inside the workspace. Without it, the file goes into the container and is downloaded again for each run.
Full-system disk images are often many GB: look at the size on the site and tell the user before you download one.

## Benchmark suites

gem5's `configs/example/gem5_library` has board scripts for GAPBS (graphs), NPB (scientific) and SPEC CPU. Not tested with these tools.

- GAPBS and NPB use ready disk images from gem5 Resources.
- SPEC needs the user's own paid license. Ask for it; never look for a copy.
- Start with the smallest input (`test`, class `S`), and estimate the time from `hostInstRate` in `stats` before you start a large one.

## Kernels

`setup_build` downloads kernels that are known to boot. For another one, `create_board(kernel=...)` takes an uncompressed `vmlinux` with its
disk and serial drivers built in, not as modules. For ARM that is `vmlinux` too.

## Check that it works

1. Run it on `atomic` first. It ends with exit code 0 and prints the right answer.
2. `stats` shows a `simInsts` that fits the measured part, and not the whole boot.
3. It crashes, hangs or gives a wrong answer: `gem5-debug`, with the `run_id`. Come back here if the program or disk is the cause.

## Next

- `gem5-board` to put it on a machine.
- `gem5-experiment` to measure it on several machines, or when it is too long to run as a whole.
