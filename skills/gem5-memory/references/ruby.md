# Ruby: coherence protocols and the network inside the chip

Ruby describes caches as state machines that send each other messages. The protocols are written in SLICC (`.sm` files) in
`src/mem/ruby/protocol`.

## Which protocols are in which build

| Build | Protocols |
|---|---|
| `X86` | `MESI_Two_Level` only |
| `ALL` | All of them, including `CHI`, `MESI_Three_Level`, `MOESI_hammer`, `GPU_VIPER` and `Garnet_standalone` |

A board that asks for a protocol that is not in the build stops with an error. A board's first `ISA.` word
chooses the build, so start the script with the line `# ISA.ALL: the gem5 build to use`.

## Ready hierarchies

From `gem5.components.cachehierarchies`:

- `ruby.mesi_two_level_cache_hierarchy`: what `create_board(cache="ruby")` uses.
- `ruby.mesi_three_level_cache_hierarchy`: tested with two x86 `timing` cores and the `ALL` build. Here the `assoc` values are strings:
  `MESIThreeLevelCacheHierarchy(l1i_size="32KiB", l1i_assoc="8", l1d_size="32KiB", l1d_assoc="8", l2_size="256KiB", l2_assoc="8", l3_size="1MiB", l3_assoc="16", num_l3_banks=1)`
- `chi.private_l1_private_l2_cache_hierarchy`: ARM's CHI. Tested with two x86 `timing` cores:
  `PrivateL1PrivateL2CacheHierarchy(l1i_size="32KiB", l1i_assoc=8, l1d_size="32KiB", l1d_assoc=8, l2_size="256KiB", l2_assoc=8)`
- `chi.private_l1_private_l2_shared_l3_mesh_cache_hierarchy`: CHI on a mesh network. It needs a board with DMA ports, so it stops on
  `SimpleBoard` with `does not have DMA Ports`. gem5's example for ARM is `configs/example/arm/noc_configs/mesh_2x4.py`. Not tested on such a board.

## The network

- The default is a simple network: right for most studies. Garnet models routers and links in detail.
- To study a network alone, gem5 has `configs/example/garnet_synth_traffic.py`, which sends made-up traffic. Save this as a board with `write_board`:

```python
# ISA.ALL: the gem5 build to use
import runpy, sys
import m5.objects
G = "/home/you/gem5-mcp/gem5"
sys.argv = ["garnet", *"--network=garnet --num-cpus=16 --num-dirs=16 --topology=Mesh_XY --mesh-rows=4 --synthetic=uniform_random "
            "--injectionrate=0.1 --sim-cycles=20000000 --inj-vnet=0 --protocol=Garnet_standalone".split()]
sys.path[:0] = [f"{G}/configs/example", f"{G}/configs"]
# The ALL build puts the protocol's name before its parts; the script expects the short names.
for n in [n for n in dir(m5.objects) if n.startswith("Garnet_standalone_")]:
    setattr(m5.objects, n.removeprefix("Garnet_standalone_"), getattr(m5.objects, n))
runpy.run_path(f"{G}/configs/example/garnet_synth_traffic.py", run_name="__m5_main__")
```

- `--sim-cycles` counts ticks here, not cycles: 20000 gave only 33 packets, 20000000 gave 32105.
- Results: `stats([run_id], "average_(packet_latency|hops)$|packets_received::total")`. Raise `--injectionrate` step by step; where the latency rises steeply, the network is full.
- Topologies are in `configs/topologies`.

## When a protocol fails

- `Possible Deadlock detected` names the controller and address that waited too long. Trace it with the `ProtocolTrace` flag, shortly before that tick.
- `Invalid transition` means that the state machine has no rule for this message in this state.
- After a change to a `.sm` file, build again with `setup_build`. Never edit the generated files in `build/`.
- Test a changed protocol with gem5's random tester, `configs/example/ruby_random_test.py`, before any real program. Tested with
  `--maxloads=100 --num-cpus=4 --protocol=MESI_Two_Level`, in a board that runs it as shown in `gem5-gpu` for the GPU tester. It ends with `Ruby Tester completed`.
