# Outside simulators and projects

**None of these has been tested with these tools.** The steps are from the README files in gem5's own source. Each needs a download from
the internet: tell the user what comes from where before you fetch it.

## Connected by gem5 itself

| Project | What it adds | How | Details in gem5's source |
|---|---|---|---|
| DRAMSim3 | Another DRAM model | Clone into `ext/dramsim3/DRAMsim3`, build it with CMake, then build gem5 again | `ext/dramsim3/README` |
| DRAMSys | DRAM model in SystemC | Clone version v5.6.0 into `ext/dramsys/DRAMSys`, then build gem5 again. Needs CMake 3.25. Only with a cache | `ext/dramsys/README` |
| SST | Large parallel systems, with gem5 as one part | gem5 is built as a library, and SST starts it | `ext/sst/README.md`, `configs/example/sst` |
| SystemC and TLM | Your own SystemC models beside gem5 | Built into gem5 | `src/systemc`, `util/tlm`, `ext/systemc/README.gem5.md` |
| DRAMPower | DRAM energy | Already on for gem5's own DRAM | `gem5-power` |

- Build inside the project's container, where gem5 is built, so that compilers and libraries match.
- In board scripts the classes are in `gem5.components.memory.dramsim_3` and `gem5.components.memory.dramsys`.
- These folders are inside gem5's source, not in `plugins/`. To undo, remove the cloned folder and build again.

## Projects with their own copy of gem5

These are changed versions of gem5, often of an old release. They do not fit into this workspace's gem5: a user who needs one builds it separately, by its
own instructions. Look at the last commit date and the gem5 version first, and tell the user.

| Project | For |
|---|---|
| [gem5-SALAM](https://github.com/TeCSAR-UNCC/gem5-SALAM) | Hardware accelerators described in C and compiled with LLVM. Needs LLVM 9 or newer |
| [gem5-Aladdin](https://vlsiarch.eecs.harvard.edu/gem5-aladdin) | Early accelerator studies. Without full-system simulation |
| [gem5-NVDLA](https://github.com/suchandler96/gem5-NVDLA) | NVIDIA's open deep-learning accelerator, from its Verilog |
| [gem5-X](https://github.com/gem5-X) | ARM 64-bit full systems with extensions, such as computing near memory |

For a small accelerator, a plugin with registers and DMA (`DmaDevice`) is often enough and stays with a current gem5.
