<div align="center">

<h1><img src="docs/logo.svg" alt="gem5-MCP" width="640"></h1>

**Build, run, measure and debug gem5 machines, from the first instruction to the last statistic. Just ask.**

An [MCP](https://modelcontextprotocol.io) server for the [gem5](https://www.gem5.org) computer simulator.<br>
Works with **Claude Code**, **OpenAI Codex**, **Kimi Code**, and **DeepSeek** or other models through OpenCode.

[![tests](https://github.com/rootnaut/gem5-MCP/actions/workflows/tests.yml/badge.svg)](https://github.com/rootnaut/gem5-MCP/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![gem5 v26.0](https://img.shields.io/badge/gem5-v26.0-orange.svg)
![python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

[Quick start](#quick-start) · [Create](#create-a-board) · [Boot](#boot-an-os) · [Debug](#debug-the-boot) · [How it works](#how-it-works) · [Functions and use cases](docs/tools.md) · [AI tools](docs/clients.md) · [Limits](#limits)

<img src="docs/demo.svg" alt="Claude creates a gem5 board, finds out why Linux does not boot, fixes it, and debugs the kernel from its first instruction" width="820">

<sub>Drawn from the output of real runs. Tool calls and output are shortened.</sub>

</div>

## Why

gem5 can simulate a whole computer, down to each instruction in the CPU pipeline. It is also hard to start with: a long build,
Python board scripts, slow boots, and a black screen when something goes wrong.

gem5-MCP gives an AI assistant the tools to do that work, and to **look inside the machine when it fails**.

| | gem5 by hand | with gem5-MCP |
|---|---|---|
| **Install** | Find and install the build dependencies | One request. Everything is built in Docker |
| **Make a board** | Write a Python script and connect the parts | "2 cores, 1 GB, 64 KiB L1". You get a normal gem5 script you can edit |
| **Wiring mistakes** | Found when the run crashes | Found in seconds, before the run |
| **Reach a shell on a detailed CPU** | Many minutes for each run | Boot once in seconds, save, continue on any CPU model |
| **The boot hangs** | Read raw traces | A report: how far it got, what failed, where each CPU is |
| **Stripped kernel** | `0xffffffff8139cdc0 in ?? ()` | `0xffffffff8139cdc0 in vfs_read ()` |

## Quick start

You need **Linux on x86-64**, **Docker**, **Python 3.11+** with `venv`, `git` 2.29+, `curl`, and about 10 GB of disk space.
[KVM](#do-i-need-kvm) is optional, but makes boots far faster. There is no API key: the server runs on your PC.

**1. Install it.** In a Claude Code session (for Codex, Kimi, DeepSeek and others, see [their setup](docs/clients.md)):

```
/plugin install gem5-mcp --marketplace rootnaut/gem5-MCP
```

**2. Build gem5, once.** Start a new session and ask:

> Set up gem5 and tell me when it is ready.

This downloads gem5, compiles it in the background and fetches two test kernels. The compile is long, but it happens only once.
It took 52 minutes on an 8-core PC,
downloads included. Ask for the status whenever you like.

**3. Use it.**

> Boot Linux on gem5 and show me the first instructions the kernel runs.

## Create a board

> Make a 2-core board with 1 GB of memory and a 64 KiB L1 data cache.

> Show me what the L1 data cache is connected to.

> Make a RISC-V board with an `o3` CPU and 3 cache levels: 32 KiB L1, 512 KiB L2 and a shared 2 MiB L3.

Choose the CPU model, cores, clock, memory, caches (two or three levels, classic or Ruby), kernel and disk. The server writes a **normal gem5 script**
that you can read, edit and use without this project. It then builds the board in gem5 without running it, so unconnected ports
and bad settings show up in seconds. For anything else, the assistant can write its own gem5 script, and it gets the same check.

| CPU model | Use it for |
|---|---|
| `kvm` | Reaching a shell in seconds |
| `atomic` | Debugging a boot: breakpoints and full traces |
| `timing`, `minor` | Memory timing, in-order pipeline |
| `o3` | Out-of-order pipeline: IPC, branch prediction, caches |

## Boot an OS

> Boot Linux to a shell and run `uname -a` in it.

> Put my program on a disk, boot Linux, and run it on the out-of-order CPU.

The setup fetches the kernels, and `make_disk` makes a small bootable disk in seconds, with your files on it: a tiny BusyBox
system, **Alpine Linux**, or a root filesystem that you give it.
The assistant can read the console and type into it.

> Boot Alpine Linux on a RISC-V board and stop at `start_kernel`.

| | Boots to a shell | Stops at the first instruction and at `start_kernel` | KVM |
|---|---|---|---|
| **x86-64** | Linux 5.4 and 5.15, BusyBox or Alpine | yes | yes |
| **ARM** (64-bit) | Linux 5.15, Alpine | yes | no |
| **RISC-V** (64-bit) | Linux 5.10, Alpine | yes | no |

ARM and RISC-V need a gem5 built for them: ask to set up gem5 for `ALL`. That build took 81 minutes on the same PC, and the
folder then uses about 16 GB.

**Boot once, then experiment.** A Linux boot on a detailed CPU model takes many minutes. With KVM you do it once, on the real CPU:

```mermaid
flowchart LR
    K["Boot on KVM<br/>about 3 s"] --> C[("Checkpoint<br/>about 4 s")]
    C --> A["atomic CPU<br/>breakpoints, traces"]
    C --> O["o3 CPU<br/>pipeline"]
    C --> X["o3 CPU<br/>other caches"]
```

On an 8-core PC, a restored machine answered its first shell command after 7 to 9 seconds, with its memory, files and shell
variables intact.

The checkpoint can save itself: the machine is stored when the OS is up, **just before your program starts**. Each board you
restore it on then runs your program from its beginning.

> Boot Alpine on RISC-V with my program on the disk, and save a checkpoint when the OS is up. Then run my program on an `o3` CPU
> with 3 cache levels, show me the hit rate of each level, and check the logs for errors.

The server refuses a board that does not match the checkpoint, instead of letting it fail in strange ways.

## Debug the boot

> This boot prints nothing. Find out why.

> Stop at the first kernel instruction and walk me to `start_kernel`.

> Break on `vfs_read` and show me who called it.

> Linux is up but hangs. Which process is stuck, and on what?

> gem5 itself crashes with my plugin. Stop it there and show me the C++ code.

This is what the project is really for. Each stage of a boot has a tool that can see it:

| Where it fails | What helps |
|---|---|
| Before gem5 starts | `check_board`: unconnected ports, bad settings, missing `console=` or `root=` |
| At the first instructions | `start_run(wait_for_gdb=True)`: GDB stops before the kernel runs anything |
| Before the console works | `kernel_log`: reads the kernel's messages from the simulated memory |
| Later in the boot | `boot_report`: how far it got, what failed, and which function each CPU is in |
| The OS is up, then hangs | `os_tasks`: every process, and the kernel function each one waits in. Works when the console is dead |
| In a program inside the OS | `gdb`: breakpoints in your program, with its source lines and variables |
| In gem5 itself, or your plugin | `gdb(target="gem5")`: breakpoints in gem5's C++ code |
| Anywhere | `trace`: turn gem5's traces on and off while it runs, without a restart |

`boot_report` also confirms a good boot, step by step, and lists kernel messages that mention an error or a failure. When a
program crashes while you use the machine, `console_send` says so.

A real `boot_report`, shortened, for a board with the wrong root disk:

```
boot reached: disk controller found
problems found:
- [    0.611853] VFS: Cannot open root device "sdz" or unknown-block(0,0): error -6
  -> The kernel cannot find or read its root disk. Check root= (...)
- [    0.613947] Kernel panic - not syncing: VFS: Unable to mount root fs on unknown-block(0,0)
  -> Kernel panic. The message after 'not syncing' is the reason.
```

A real `os_tasks`, shortened, and then one process of it. The shell waits for typing, and another program is asleep:

```
  pid  name ([kernel thread])  state
    1  sh                   sleeping, in do_poll.constprop
    2  [kthreadd]           sleeping, in kthreadd
  116  [jbd2/sda-8]         sleeping, in kjournald2
  124  sh                   sleeping, in do_nanosleep
```

And a real session from the first instruction. There is no BIOS or boot loader: gem5 starts the kernel directly.

```
(gdb) x/3i $rip
=> 0x1000000:   lea    0xe03f51(%rip),%rsp
   0x1000007:   call   0x10000e0
   0x100000c:   lea    -0x13(%rip),%rdi
(gdb) x/s 0x90000
0x90000: "earlyprintk=ttyS0 console=ttyS0 lpj=7999923 root=/dev/hda rw"
(gdb) hbreak start_kernel
(gdb) continue
Breakpoint 1, 0xffffffff82123a96 in start_kernel ()
```

Kernels without symbols work too: the server restores the function names from the kernel's own tables.

## See the pipeline

> Run my program on the out-of-order CPU and show me its pipeline.

The `pipeline` tool shows when each instruction was decoded, issued and retired, and which ones were squashed. It also saves the
trace for [Konata](https://github.com/shioyadan/Konata), a pipeline viewer that runs in your browser. Your trace stays on your PC.

<img src="docs/konata.png" alt="A gem5 trace in Konata: each row is one instruction moving through the stages of the pipeline" width="820">

## How it works

```mermaid
flowchart LR
    U["You"] --> A["Claude Code<br/>or another MCP client"]
    A <-->|MCP| S["gem5-MCP server<br/>25 tools, a map of guides"]
    subgraph D["Docker container"]
        G["gem5"] --> L["Simulated PC<br/>Linux or one program"]
        B["GDB"] --> G
    end
    S -->|starts, controls, saves| G
    S -->|registers, breakpoints| B
    L -->|console| S
```

There is no AI in the server. The assistant decides what to do, and the server does it in gem5 and reports facts.

## Tools

**[All functions, their parameters and 10 use cases](docs/tools.md)**

| Purpose | Tools |
|---|---|
| Set up | `setup_status` `setup_build` `guide` |
| Boards | `create_board` `write_board` `check_board` `board_map` |
| Guest software | `compile_guest` `make_disk` |
| Runs | `start_run` `wait_for` `list_runs` `stop_run` `control_run` |
| Console | `console_read` `console_send` |
| Debugging | `boot_report` `os_tasks` `kernel_log` `gdb` `trace` `debug_flags_list` `search_log` |
| Results | `stats` `pipeline` |

### Skills: a map of gem5

The plugin also has skills, which teach the assistant how to work. [`gem5`](skills/gem5/SKILL.md) is the map: it shows which skill, tools
and files fit a request. Skills send the assistant to each other, for example from a changed board to debugging and back.

| Skill | For |
|---|---|
| [`gem5-board`](skills/gem5-board/SKILL.md) | Making, connecting and changing machines |
| [`gem5-debug`](skills/gem5-debug/SKILL.md) | Runs, boots and programs that fail or give wrong results |
| [`gem5-workload`](skills/gem5-workload/SKILL.md) | Programs, disks, kernels and benchmarks |
| [`gem5-cpu`](skills/gem5-cpu/SKILL.md) | CPU models, the pipeline and branch prediction |
| [`gem5-memory`](skills/gem5-memory/SKILL.md) | Caches, DRAM, coherence and the network inside the chip |
| [`gem5-experiment`](skills/gem5-experiment/SKILL.md) | Comparing designs and running long programs |
| [`gem5-extend`](skills/gem5-extend/SKILL.md) | Plugins: your own gem5 parts, and other simulators |
| [`gem5-power`](skills/gem5-power/SKILL.md) | Power and energy |
| [`gem5-gpu`](skills/gem5-gpu/SKILL.md) | AMD GPU models |

What has been tried on real gem5 v26.0, on an x86 PC:

| | Tested | Not tested |
|---|---|---|
| Machines | x86 Linux on KVM, `atomic` and `o3`; ARM and RISC-V Linux on `atomic` | Two machines on one network, ARM and RISC-V with several cores |
| Memory | Classic caches with 2 and 3 levels, MESI with 2 and 3 levels, CHI, Garnet, DDR4, DDR5, traffic generators, the random protocol tester | The CHI mesh: it needs a board with DMA ports |
| CPU | Branch predictors, pipeline view, SimPoint profiling | LoopPoints, running from SimPoints |
| Power | Power models, DRAM energy, one example of the original McPAT | Temperature, DVFS, gem5's numbers in McPAT |
| Your own parts | A plugin: build, use, change, remove | DRAMSim3, DRAMSys, SST, SystemC |
| GPU | The GPU memory tester | GPU programs (they need a disk image of many GB) |
| Benchmarks | Your own C programs, gem5 Resources | GAPBS, NPB, SPEC |

The skills say the same at each place.

AI tools without skills get the same text from the `guide` tool.

## Your files

Everything you make is in `~/gem5-mcp`: boards, disks, programs, plugins and runs. Updating or removing the plugin does not touch it.
Set `GEM5MCP_HOME` to use another folder. Boards are normal gem5 scripts, so you can use them without this project.

**Your own gem5 parts.** Put a folder with gem5 code in `~/gem5-mcp/plugins` and ask to build gem5 again. It is compiled in, and gem5's own
source stays as it is.

**VS Code and VSCodium.** Open `~/gem5-mcp` as a folder. Terminal > Run Task has "Check this board" and "Run this board" for the open file, and
the assistant sees those runs too. [More about the editor](skills/gem5/references/editor.md).

## Limits

- ARM and RISC-V boards are tested with one core on the `atomic` CPU. KVM needs an x86 board, so on ARM and RISC-V there is no fast boot.
- Breakpoints do not work on the KVM CPU, which is a gem5 limit. Save a checkpoint and continue on `atomic`.
- GDB does not work on boards with more than one KVM core.
- Checkpoints with several cores or Ruby caches have not been tested. Take the checkpoint before a CPU switch.
- Function names can be restored for x86-64 and RISC-V kernels from Linux 4.6 to 6.3. Tested with 5.4 and 5.15 on x86, 5.10 on RISC-V.
- `os_tasks` was tested with Linux 5.15 on x86 and the default ARM kernel, with one core. On x86 it works out a process's calls without debug
  information, so a wrong entry is possible.
- `gdb(target="gem5")` needs 15 to 30 seconds to attach, and the simulation stands still while you look.
- `kernel_log` and `os_tasks` do not work with the default RISC-V kernel, which holds the names of functions only. Its messages are on the console.
- The Linux 5.4 kernel does not boot on KVM on hosts with split-lock protection. The default there is 5.15.

## Questions

#### Do I need KVM?

No. Without it, Linux boots on the `atomic` CPU, which takes more than 10 minutes to reach a shell. Debugging the first
instructions, and running programs without an OS, do not need KVM. To enable it, your user needs access to `/dev/kvm`.

#### Is it safe?

gem5 runs in a container as your user, not as root. The container can write to the workspace folder. Board scripts are Python
programs, so read a script from someone else before you run it. The server needs access to Docker, which is a powerful
permission on any PC.

#### Why does it patch gem5?

Two bugs in gem5 v26.0 got in the way. The [patches](patches) are small, and are applied during the build:

- `xchg %rax,%r8` did nothing, which crashed BusyBox. It is reported as [gem5 #3880](https://github.com/gem5/gem5/issues/3880).
- gem5 stopped when GDB attached after a CPU switch. [Details and a test script](docs/gem5-gdb-after-cpu-switch.md).

#### The build failed

Ask for the setup status: it shows the end of the build log. The most common cause is too little memory, so ask for a build
with fewer jobs. Each job can need about 2 GB.

## Contributing

Reports of boards that do not boot are very welcome, with the output of `boot_report`. Good places to start are ARM and RISC-V
boards with several cores or an `o3` CPU, checkpoints with several cores, and more kernels.

```bash
git clone https://github.com/rootnaut/gem5-MCP && cd gem5-MCP
python3 -m venv .venv && .venv/bin/pip install "mcp>=2.4,<3" pytest
.venv/bin/pytest -q tests/test_unit.py   # seconds, needs no gem5
.venv/bin/pytest -q tests                # everything, 3 minutes once gem5 is built, 7 with ARM and RISC-V
```

[`server.py`](server.py) holds the tools, [`launch.py`](launch.py) runs inside gem5, and [`symbols.py`](symbols.py) restores
kernel function names.

## License

[MIT](LICENSE). gem5 is a separate project with its own license, and is downloaded during setup. This project is not
affiliated with the gem5 project, Anthropic, OpenAI, Moonshot AI or DeepSeek.

<div align="center">

**If this saved you a gem5 headache, a ⭐ helps others find it.**

</div>
