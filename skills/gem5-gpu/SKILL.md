---
name: gem5-gpu
description: Use when simulating a GPU in gem5. AMD Vega and MI-series models, ROCm programs, GPU caches (VIPER).
---

# GPU models

gem5 models AMD GPUs (Vega instructions, and the MI200 and MI300 families). Code: `src/gpu-compute`, `src/arch/amdgpu`, `src/dev/amdgpu`.
NVIDIA GPUs are not in gem5.

**What was tested here:** only the GPU's memory system, with gem5's random tester. Running a real GPU program has not been tested. Say so to the user.

## Which build

The `ALL` build has the GPU model. `VEGA_X86` is a smaller build with only x86 and the GPU: `setup_build(isa="VEGA_X86")`. The `X86` build has no GPU.

A board's first `ISA.` word chooses the build, so start the script with `# ISA.ALL: the gem5 build to use` (or `# ISA.VEGA_X86`). Then every tool and the
editor use the same one.

## Test the GPU's memory system

No GPU software is needed. Save this with `write_board`:

```python
# ISA.ALL: the gem5 build to use
import runpy, sys
G = "/home/you/gem5-mcp/gem5"
sys.argv = ["gputest", "--test-length=10", "--num-dmas=0", "--protocol=GPU_VIPER"]
sys.path[:0] = [f"{G}/configs/example", f"{G}/configs"]
runpy.run_path(f"{G}/configs/example/ruby_gpu_random_test.py", run_name="__m5_main__")
```

A good run ends with `GPU Ruby Tester: Passed!`.

## Run a GPU program (not tested)

gem5 runs the real AMD driver and ROCm on a simulated PC, so this needs:

- KVM on the host, because booting this software without it takes far too long.
- A disk image with ROCm and a matching kernel. They are very large: tell the user the size before you download them.
- gem5's own scripts as a start: `configs/example/gem5_library/x86-mi300x-gpu.py`, `x86-mi200-gpu.py`, and `configs/example/gpufs`.

Read gem5's page first: https://www.gem5.org/documentation/general_docs/gpu_models/gpufs. Programs must be compiled for exactly the GPU that is simulated.

## Check that it works

1. The random tester passes on the build you use.
2. A tiny program (a square or vector addition) gives the right answer before you try a real one.
3. `stats` with the pattern `shaderActiveTicks|numInstrExecuted` is not zero. If it is, the GPU did nothing: `gem5-debug`, then come back here.

## Next

- `gem5-memory` for caches and protocols.
- `gem5-experiment` to compare designs.
