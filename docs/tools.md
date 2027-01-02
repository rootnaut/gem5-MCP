# Functions and use cases

You do not have to call these yourself: ask in plain words, and the assistant picks the functions. This page shows what it can do, and
what to ask for.

- [Use cases](#use-cases)
- [Functions](#functions): [set up](#set-up) · [boards](#boards) · [guest software](#guest-software) · [runs](#runs) ·
  [console](#console) · [debugging](#debugging) · [results](#results)

Some words used here: the **guest** is the simulated machine. A **board** is the machine's design. A **run** is one simulation of a board,
and its name is the `run_id`.

## Use cases

### 1. Test a CPU or cache design with one program

> Compile `bench.c` and run it with a 32 KiB and a 64 KiB L1 data cache. Compare the results.

`compile_guest` → `create_board(program=...)` twice → `start_run` twice → `stats([run1, run2])`

No operating system is needed, so this is the fastest kind of experiment.

### 2. Boot Linux and use it

> Boot Alpine Linux and run `cat /proc/cpuinfo` in it.

`make_disk(system="alpine")` → `create_board(disk=...)` → `start_run(until="/ # ")` → `console_send`

### 3. Find out why a boot fails

> This board prints nothing. Find out why.

`boot_report` → `kernel_log` → `gdb`

`boot_report` names the last step reached and known problems, such as a wrong `root=`. `kernel_log` reads the kernel's messages from
memory, even when the console is silent.

When the OS is up and then hangs, `os_tasks` shows every process and what it waits for. When gem5 itself crashes or hangs,
`gdb(target="gem5")` shows where in its C++ code.

### 4. Debug from the very first instruction

> Stop at the first instruction and take me to `start_kernel`.

`start_run(wait_for_gdb=True)` → `gdb(["x/5i $pc", "hbreak start_kernel", "continue", "bt"])`

### 5. Boot once, experiment many times

> Boot with my program on the disk, save a checkpoint when the OS is up, then run the program on an `o3` CPU with 3 cache levels.

`make_disk(run=..., files=...)` → `start_run(checkpoint=True)` → `create_board(cpu="o3", l3="2MiB")` → `start_run(restore=...)` → `stats`

On one PC, a RISC-V board with an `o3` CPU needed about 8 minutes to boot and run a small program. From the checkpoint, the program was
done after 37 seconds.

### 6. Check that a boot is correct, and watch the OS

> Did the boot go well? Then run my program and tell me if the OS reports a problem.

`boot_report` → `console_send`

`boot_report` gives a verdict, the time of each step, and kernel messages that mention an error. `console_send` says when a program
crashes or the kernel complains.

### 7. See instructions move through the pipeline

> Run my program on the `o3` CPU and show me its pipeline.

`start_run(debug_flags=["O3PipeView"])` → `pipeline`

This also saves `konata.log`, which you can open in [Konata](https://shioyadan.github.io/Konata/).

### 8. Work with ARM or RISC-V

> Boot Alpine Linux on a RISC-V board.

`setup_build(isa="ALL")` once → `make_disk(arch="riscv")` → `create_board(arch="riscv")` → `start_run`

### 9. Teach or learn how a computer starts

> Boot Linux step by step and explain what each stage does.

`start_run(wait_for_gdb=True)` → `gdb` → `boot_report`

### 10. Build a machine that `create_board` does not cover

> Take my board and change the branch predictor.

`write_board` → `check_board` → `board_map`

Boards are normal gem5 Python scripts, so everything gem5 supports is possible.

## Functions

A parameter with a value, such as `cores=1`, is optional.

### Set up

#### `setup_status()`
Shows what is ready: Docker, the gem5 build, plugins, kernels, guest tools and KVM. Shows the error if the last build failed. Start here.

#### `setup_build(isa="X86", jobs=0)`
Downloads and compiles gem5 in the background, once. On an 8-core PC, `X86` took 52 minutes and `ALL` took 81.
- `isa`: `X86`, `ARM`, `RISCV`, or `ALL` for all three in one build.
- Plugins: every folder in the workspace's `plugins/` is compiled into gem5, through gem5's own `EXTRAS` setting. Build again after you
  add, change or remove one. On an 8-core PC with 6 jobs, the first build with a plugin took 31 minutes, because gem5 compiles most of
  itself again. After a change in the plugin it took 3.5 minutes.
- Editor: puts settings for VS Code and VSCodium in the workspace, if it has none. [How to use them](../skills/gem5/references/editor.md).
- `jobs`: compile jobs at the same time. Use fewer if memory runs out; each can need about 2 GB.

#### `guide(topic="")`
Step-by-step instructions for the assistant. Without a `topic` it returns the map, which shows where each kind of request goes. Topics
have the names of the [skills](../skills) without `gem5-`, such as `board` and `debug`. Longer subjects have their own file, such as
`debug/boot`.

### Boards

#### `create_board(name, ...)`
Writes a board as a gem5 script in `boards/<name>.py` and checks it. Give either `disk` (boot an OS) or `program` (run one program).

| Parameter | Meaning |
|---|---|
| `arch="x86"` | `x86`, `arm` or `riscv` (all 64-bit) |
| `cpu="atomic"` | `atomic`, `timing`, `minor`, `o3`, or `kvm` (x86 only) |
| `cores=1` | 1 to 64 |
| `memory="1GiB"`, `clock="3GHz"` | Size and speed |
| `cache="classic"` | `none`, `classic`, or `ruby` (x86 only, not with `atomic`) |
| `l1i="32KiB"`, `l1d="32KiB"`, `l2="256KiB"` | Cache sizes, for each core. With `ruby`, the L2 is shared |
| `l3=""` | A third level shared by all cores, such as `2MiB` (`classic` only) |
| `disk=""` | Disk image to boot, from `make_disk` |
| `kernel=""`, `root=""`, `kernel_args=[]` | Your own kernel, root device, and extra kernel options |
| `program=""`, `program_args=[]` | A static program to run without an OS |
| `switch_to=""` | Change to this CPU model when the guest runs `m5 workbegin 0 0` |
| `overwrite=False` | Replace a board of the same name |

#### `write_board(name, code, overwrite=False, isa="")`
Saves your own gem5 Python script as a board, and checks it.

#### `check_board(name, isa="")`
Builds the board in gem5 without running it. Finds bad settings, unconnected ports and boot mistakes in seconds.

#### `board_map(name, filter="", ports=False)`
Shows the parts of a checked board. `filter` picks parts by name or type and shows their settings. `ports=True` shows what is connected to what.

### Guest software

#### `compile_guest(name, source, flags=["-O1"], arch="x86")`
Compiles C code to a static program in `programs/<name>`. `source` is the code itself, or a bundled example such as `examples/spectre_v1.c`.

#### `make_disk(name, ...)`
Makes a small bootable Linux disk in seconds.

| Parameter | Meaning |
|---|---|
| `system=""` | `busybox` (x86 only, the default there), `alpine` (the default on ARM and RISC-V), or your own root filesystem as `.tar.gz` |
| `run=""` | Commands to run after the boot, such as `/root/bench` |
| `files={}` | Files to add: `{"/root/bench": "programs/bench"}` |
| `shell=True` | Leave a shell open afterwards. `False` ends the simulation |
| `arch="x86"`, `size_mb=32`, `overwrite=False` | Must match the board; disk size; replace a disk of the same name |

### Runs

#### `start_run(board, ...)`
Starts a board in the background and returns its `run_id`.

| Parameter | Meaning |
|---|---|
| `run_id=""` | Your own name for the run |
| `until=""`, `timeout=120` | Also wait for this console text. `"/ # "` is the shell prompt |
| `checkpoint=False` | Save the machine when the OS is up, just before the disk's `run` commands |
| `restore=""` | Continue from another run's checkpoint. Kernel, disk, memory and cores must be the same; CPU model and caches may differ |
| `wait_for_gdb=False` | Stop before the first instruction, for `gdb` |
| `debug_flags=[]`, `debug_start=0`, `debug_end=0` | gem5 traces, and the ticks between which to record them |
| `args=[]`, `isa=""` | Arguments for your own board script, and its architecture if the script does not name it |

#### `wait_for(run_id, pattern="", timeout=120, from_offset=0)`
Waits for text on the console, a kernel panic, the end of the run, or the timeout (at most 600 seconds).

#### `list_runs()`
Lists all runs and their state.

#### `stop_run(run_id)`
Stops a run cleanly, so gem5 writes its statistics. The files are kept.

#### `control_run(run_id, action)`
Acts on a live run. `action`: `status`, `checkpoint`, `reset_stats`, `dump_stats`, or `switch_cpu` (the board needs `switch_to`).

### Console

#### `console_read(run_id, offset=-4000, limit=8000)`
Reads what the guest printed. A negative `offset` counts from the end.

#### `console_send(run_id, text, wait=20, enter=True)`
Types into the guest and returns the answer. Also says when a program crashes or the kernel reports a known error.

### Debugging

#### `boot_report(run_id, sample_cpu=True)`
Checks a boot: how far it got, the time of each step, known problems with advice, and the function each CPU is in.

#### `kernel_log(run_id)`
Reads the kernel's messages from guest memory, for when the console shows nothing. Does not work with the default RISC-V kernel.

#### `os_tasks(run_id, pid=-1)`
Lists the processes of a simulated Linux, their state, and the kernel function each one waits in. Works when the console hangs, because it reads
the kernel's memory. `pid` shows the kernel calls of one process. x86 and ARM; the default RISC-V kernel does not have the names it needs.

#### `gdb(run_id, commands, timeout=60, target="guest")`
With `target="gem5"` it debugs the gem5 program itself, with its C++ source lines: for crashes of gem5 and for your own plugins.
Otherwise it runs GDB commands on the simulated CPU. Breakpoints stay between calls. Send `["detach"]` to let the guest run on.

#### `trace(run_id, flags, seconds=0)`
Turns gem5 traces on or off while it runs. `-Exec` turns `Exec` off. Give `seconds`, because traces grow by many MB each second.

#### `debug_flags_list(search="")`
Lists the gem5 trace flags that match the text.

#### `search_log(run_id, pattern="", file="trace", tail=0, limit=60, context=0)`
Searches a run's files, or shows the last lines with `tail`. `file`: `trace`, `console`, `kernel`, `stdout`, `stderr`, `dmesg`, `stats`,
`config` or `board`.

### Results

#### `stats(run_ids, pattern="", limit=60)`
Shows gem5's statistics, side by side for several runs. Without a `pattern`: instructions per cycle, miss rates and wrong predictions.

#### `pipeline(run_id, pattern="", limit=40)`
Shows how instructions moved through the `o3` CPU, and saves the trace for Konata. Needs the `O3PipeView` trace.
