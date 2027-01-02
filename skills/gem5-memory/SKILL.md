---
name: gem5-memory
description: Use when choosing, changing or studying gem5 caches, prefetchers, replacement policies, DRAM, cache coherence, Ruby, CHI or the network inside the chip (Garnet).
---

# The memory system

Before you change gem5's C++ code here, read `src/mem/AGENTS.md` in gem5's source, and `src/mem/ruby/AGENTS.md` for Ruby.

| | Classic caches | Ruby |
|---|---|---|
| Use for | Cache sizes, prefetchers, replacement, DRAM | Coherence protocols, on-chip networks, many cores |
| Speed | Faster | Slower |
| Board | `create_board(cache="classic")` | `create_board(cache="ruby")`, or see [Ruby](references/ruby.md) |

Use classic caches unless coherence or the network is the question. Use `timing`, `minor` or `o3`: `atomic` has no memory timing.

## Prefetchers and replacement

`create_board` sets the sizes. For the rest, make a class in the board script, use it for `cache = ...`, and save it with `write_board`:

```python
from m5.objects import NULL, Cache, BOPPrefetcher, LRURP
class Caches(PrivateL1PrivateL2CacheHierarchy):
    def incorporate_cache(self, board):
        super().incorporate_cache(board)
        for c in [o for o in self.descendants() if isinstance(o, Cache)]:
            c.prefetcher = BOPPrefetcher()    # NULL for none
            c.replacement_policy = LRURP()
```

- **Every cache has a `StridePrefetcher` unless you change it.** Set `NULL` to study cache sizes alone.
- Prefetchers: `src/mem/cache/prefetch/Prefetcher.py` (`StridePrefetcher`, `TaggedPrefetcher`, `BOPPrefetcher`, `AMPMPrefetcher`, `SignaturePathPrefetcher` and more).
- Policies: `src/mem/cache/replacement_policies/ReplacementPolicies.py` (`LRURP`, `TreePLRURP`, `RandomRP`, `BRRIPRP`, `SHiPPCRP` and more).
- For one level only, choose by size or path: `c.path()` contains `l1d-cache` or `l2-cache`.

## DRAM

Change the `memory = ...` line. From `gem5.components.memory`: `SingleChannelDDR3_1600`, `SingleChannelDDR4_2400`, `DualChannelDDR4_2400`, `DIMM_DDR5_6400`, `HBM2Stack`.
`DIMM_DDR5_6400("1GiB")` was tested. DRAMSim3 and DRAMSys are other DRAM simulators that gem5 can use: `gem5-extend`.

To load a memory system without a CPU, use the traffic generators in `gem5.components.processors` (`LinearGenerator`, `RandomGenerator`). gem5's example is
`configs/example/gem5_library/memory_traffic.py`. Tested: 40 GB/s asked from one DDR4-2400 channel gave 13.9 GB/s (`dram.bwTotal`).

```python
from gem5.components.boards.test_board import TestBoard
from gem5.components.processors.linear_generator import LinearGenerator
board = TestBoard(clk_freq="3GHz", generator=LinearGenerator(num_cores=1, duration="100us", rate="40GB/s", max_addr=2**27),
                  memory=SingleChannelDDR4_2400("1GiB"), cache_hierarchy=None)
```

## Read the result

| Question | `stats` pattern |
|---|---|
| Miss rates, classic | `overallMissRate::total` |
| Ruby hits and misses | `cache\.m_demand` |
| Time for a miss | `overallAvgMissLatency::total` |
| DRAM traffic | `mem_ctrl.*bwTotal::total` |
| Is it faster? | `simSeconds` and `core\.ipc$` |

A lower miss rate is not the goal: time is. An `o3` CPU overlaps misses, so a better cache can change the miss rate and hardly the time.

## Check that it works

1. `board_map(name, filter="l2")` shows the new size, prefetcher and policy.
2. Use a program whose data is larger than the cache you study, and measure only its main loop: `gem5-workload`.
3. Test the extremes first: no prefetcher, a tiny cache. If even those change nothing, the program does not use that part.
4. A run fails, or the numbers make no sense: `gem5-debug`, with the `run_id`. Come back here with the cause.

## Next

- `gem5-experiment` to compare designs fairly.
- `gem5-extend` to write a new prefetcher or policy, or to use another DRAM simulator.
- `gem5-power` for what a larger cache costs.
