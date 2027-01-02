# gem5 skill map: design

Status: approved on 2027-01-02. Nothing here is built yet.

## Why

gem5-MCP should help an LLM with everything gem5 is used for. Today its skills cover boards, boot debugging and one attack
(Spectre). The attack is the wrong focus: hardware attacks may become a separate project later.

## Goals

- One map skill that sends each request to the right topic skill.
- Topic skills for all the main uses of gem5, based on gem5's own source and on real gem5 projects.
- The same content for other AI tools, through the `guide` tool.

## Not goals

- Hardware attacks.
- Custom subagents. Skills work in every client, and debugging shares the live run with the main chat.
- A tool search like rea's. We have 24 tools, not 288.
- New tools. Extend the existing ones first.
- Our own editor, editor extension or graphical board designer.

What would make this a failure: skills full of commands that look right and do not work.

## Approaches considered

1. **A map and separate topic skills, with topic files for long details (chosen).** The user can call a topic by name, and the LLM can
   open it directly or through the map. Cost: ten short descriptions are always in the chat, so they must not overlap.
2. **One skill with topic files, like rea.** Smallest cost in the chat, but `/gem5-debug` and `/gem5-board` would not exist.
3. **Subagents for each topic.** Each starts without the conversation, costs more, and is set up differently in each AI tool.

## The skills

| Skill | Covers | Topic files | Proved by |
|---|---|---|---|
| `gem5` | The map: request -> skill -> tools -> files -> companion program. Common chains, such as board -> run -> compare | `editor.md`: VS Code and VSCodium | Sample requests reach the right skill; a board run from the editor |
| `gem5-board` | Create, connect, check, change a machine. Exists; keeps its content | | Existing tests |
| `gem5-debug` | Find the cause in gem5, the OS or a program, then hand the fix to `gem5-board` or `gem5-extend` | `boot.md`: today's boot-debug skill | Existing tests, and a program that crashes |
| `gem5-extend` | Plugins: a new SimObject, a changed gem5 part, outside code | `external.md`: DRAMSim3, DRAMSys, SST, SystemC | A small plugin compiled and run |
| `gem5-workload` | Programs, disks, kernels, gem5 Resources, benchmark suites, m5 ops | | A benchmark that marks its measured region |
| `gem5-cpu` | CPU models, `o3` settings, branch predictors, pipeline view | | Two predictors compared on one program |
| `gem5-memory` | Caches, replacement, prefetchers, DRAM | `ruby.md`: protocols, SLICC, CHI, Garnet | A cache and a prefetcher comparison; one Ruby run |
| `gem5-experiment` | Statistics, fair comparisons, many runs, checkpoints, SimPoints, LoopPoints | | A small sweep with a results table |
| `gem5-gpu` | AMD GPU models (`VEGA_X86` build) | | **Not tested in this version**, and it says so |
| `gem5-power` | gem5 power models, temperature, DVFS, McPAT, DRAMPower | | A power model run on a board |

Each skill has the same short shape: when to use it, which tools in which order, how to know the result is real, common mistakes, and
which skill comes next. Where gem5 has its own `AGENTS.md` for a subject (CPU, memory, Ruby, Python, configs, tests), the skill points
to that file in the downloaded source instead of copying it.

### How skills hand over to each other

Any skill can send the LLM to another one in the middle of its work, and get it back. Every topic skill has:

- **"Check that it works"**: how to prove the change took effect, and the jump to `gem5-debug` when it did not. Example: `gem5-memory`
  changes a cache, `gem5-board` checks the wiring, a run fails or gives strange numbers, `gem5-debug` finds why, back to `gem5-memory`.
- **"Next"**: where to go when it worked, such as `gem5-experiment` to measure it.

Each jump says what to pass on: board name, `run_id`, what was found. The skills share the chat, the files and the runs.

### How debug and board work together

`gem5-debug` ends with a cause and its evidence. If the board is wrong, it names the setting to change and sends the LLM to
`gem5-board`, which changes it and runs `check_board`. Then `gem5-debug` runs the same case again to confirm the fix.

### The map also says where things are

For each subject (board, kernel, disk, program, plugin, run, experiment, gem5 source) the map gives the skill, the MCP tools, the folder
in `~/gem5-mcp`, the matching folder in gem5's source, and the program that opens it.

The parts inside the machine are in the map too. Their settings are in the board file, and their results are in the run's statistics:

| Part | Skill | gem5 source |
|---|---|---|
| CPU models, pipeline, branch prediction | `gem5-cpu` | `src/cpu` |
| Caches, replacement, prefetchers | `gem5-memory` | `src/mem/cache` |
| DRAM and memory controllers | `gem5-memory` | `src/mem` |
| Coherence protocols | `gem5-memory` (`ruby.md`) | `src/mem/ruby/protocol` |
| On-chip network (Garnet) | `gem5-memory` (`ruby.md`) | `src/mem/ruby/network` |
| Devices: disk controller, PCI, Ethernet | `gem5-board` | `src/dev` |
| Power and heat | `gem5-power` | `src/sim/power`, `ext/mcpat`, `ext/drampower` |
| GPU | `gem5-gpu` | `src/gpu-compute`, `src/dev/amdgpu` |

### Editor

gem5's own source is set up for VS Code: it has `.vscode`, a VS Code dev container that lists a SLICC extension, a generator for Python
completion files (`util/gem5-stubgen.py`) and a build target for `compile_commands.json`. So VS Code is the supported editor, and
VSCodium too, except that its extension shop does not have the SLICC extension. Any other editor still works, because everything is files.

`setup_build` writes `~/gem5-mcp/.vscode` if it does not exist, and never changes an existing one. It gives the user "Check this board" and
"Run this board" on the open file. Both use the server's own code, so a run started in the editor also shows up in `list_runs`, and the
LLM can debug it. The LLM edits files directly and does not need the editor.

## Changes to the server

1. **Plugins.** `setup_build` compiles every folder in `~/gem5-mcp/plugins` into gem5, through gem5's own `EXTRAS` setting. No new
   tool and no new parameter. Moving a folder out and building again removes the plugin. `setup_status` lists the plugins found.
2. **Guides.** `guide(topic)` finds its topics in the `skills` folder, including topic files such as `memory/ruby`. With no topic it
   returns the map.

## What is removed

- `skills/gem5-spectre`. `examples/spectre_v1.c` stays, because a test uses it to check speculation on `o3`. The skill's general advice
  on reading squashed instructions goes to
  `gem5-board` in step 1, and to `gem5-cpu` when that exists.
- `skills/gem5-boot-debug` as a skill of its own. Its content becomes `gem5-debug/references/boot.md`.

## Also to update

`README.md`, `docs/tools.md` (the `guide`, `setup_build` and `setup_status` entries), `docs/clients.md`, the server's start-up
instructions, and the description, keywords and version in `.claude-plugin`.

## How it is checked

- Fast tests, without gem5: every skill has a name and description, every tool a skill names exists, every linked file and every skill named under "Next" exists, and
  `guide` returns every topic.
- Real runs: the "Proved by" column above. A command that was not run is marked as not tested in the skill.

## Research before writing each skill

Read gem5's source, examples and documentation for the subject, then published projects that do that kind of work. Only a first search
has been done so far. gem5 Co-Pilot (design comparison with an LLM), gem5-SALAM (accelerators) and gem5-X are on the list.

## Order of work

1. Server changes, the map, the editor setup, `gem5-board`, `gem5-debug`, and removing Spectre.
2. `gem5-extend`, because plugins were asked for by name.
3. `gem5-workload`, `gem5-experiment`, `gem5-cpu`, `gem5-memory`.
4. `gem5-power`, then `gem5-gpu`.

Each step is usable by itself.

## Known limits

- A plugin needs gem5 to compile again. How long that takes will be measured in step 2.
- SPEC benchmarks need a paid license, so the skill explains the setup but cannot be tested with them.
- McPAT's source comes with gem5, but turning gem5's results into McPAT's input needs a converter. Research decides which one.
- SST and DRAMSim3 need extra downloads and builds. Any that are not run are marked as not tested.
