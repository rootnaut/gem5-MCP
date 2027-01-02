---
name: gem5
description: Use when starting any work with the gem5 simulator, or when a gem5 request is unclear or needs several steps. Finds the right gem5 skill, tools and files.
---

# The map of gem5

1. `setup_status` first. If gem5 is not built, `setup_build`.
2. Find the request below and open its skill. Clients without skills read the same text with `guide(topic)`: `board`, `debug`, and so on.
3. Skills send you to each other in the middle of the work. Go there, then come back. Pass on the board name, the `run_id` and what was found.

## What do you want to do?

| Request | Skill | First tools |
|---|---|---|
| Make, change or connect a machine: cores, caches, memory size, disk controller, PCI, Ethernet | `gem5-board` | `create_board`, `check_board`, `board_map` |
| A run, an OS or a program fails, hangs, prints nothing or gives a wrong result | `gem5-debug` | `boot_report`, `os_tasks`, `search_log`, `gdb` |
| Programs, disks, kernels, benchmarks; mark the part to measure | `gem5-workload` | `compile_guest`, `make_disk` |
| CPU models, pipeline, branch prediction | `gem5-cpu` | `create_board`, `write_board`, `pipeline` |
| Caches, prefetchers, DRAM, coherence, the network inside the chip | `gem5-memory` | `write_board`, `stats` |
| Compare designs, many runs, long programs | `gem5-experiment` | `start_run`, `stats` |
| Add a new part to gem5, or connect another simulator | `gem5-extend` | `setup_build`, `write_board` |
| Power, energy, heat | `gem5-power` | `write_board`, `stats` |
| GPU | `gem5-gpu` | `setup_build`, `write_board` |

"Network" has two meanings. Inside the chip, between caches: Ruby's Garnet, `src/mem/ruby/network`. Between whole machines: Ethernet,
`src/dev/net`. Ask which one is meant if the request does not show it.

## Where things are

The workspace is the folder that `setup_status` prints, usually `~/gem5-mcp`.

| Thing | Folder | Opens with |
|---|---|---|
| Boards (gem5 Python scripts) | `boards/` | an editor; `board_map` |
| Kernels, boot loaders | `resources/` | `gdb` during a run |
| Disks | `disks/` | `make_disk` makes them; a disk cannot be edited afterwards |
| Programs for the guest | `programs/` | an editor (the `.c` file is beside the program) |
| Runs: console, trace, statistics, checkpoints | `runs/<run_id>/` | `search_log`, `stats`; `konata.log` in Konata |
| Plugins: your own gem5 parts | `plugins/` | an editor; `setup_build` compiles them |
| gem5 itself | `gem5/` | an editor |

To check and run boards from VS Code or VSCodium: [editor](references/editor.md).

## Common chains

- **Compare two designs:** board A and board B that differ in one thing -> same program on both -> `stats([a, b])`. See `gem5-experiment`.
- **Boot once, experiment many times:** boot on a fast CPU -> checkpoint -> restore on each design. See `gem5-board`.
- **Change, prove, fix:** change the board -> `check_board` -> short run -> if it fails, `gem5-debug` finds the cause -> back to the change.
- **"Does a bigger L2 save energy?"** `gem5-board` makes two machines -> `gem5-workload` marks the measured part -> `gem5-memory` checks the
  caches -> `gem5-power` adds the energy -> `gem5-experiment` compares.
