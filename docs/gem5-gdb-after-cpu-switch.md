# base: gem5 exits when GDB attaches after a CPU switch (stale `tc` in `BaseRemoteGDB`)

**Describe the bug**

If GDB attaches after `processor.switch()`, gem5 stops with a fatal error:

```
switching cpus
4002769000: board.remote_gdb: remote gdb attached
src/sim/port.cc:62: fatal: board.processor.start.core.dcache_port: Unconnected port!
```

`BaseRemoteGDB` keeps the selected thread context in `tc`, as well as the `threads` map.
`BaseRemoteGDB::replaceThreadContext()` in `src/base/remote_gdb.cc` updates the map, but not `tc`.
After the switch, `tc` still points to the context of the switched-out CPU. The next GDB memory
access goes through that CPU's ports, which are no longer connected.

`trap()` does not correct this: it only selects a context again when the context ID differs, and
the ID is the same before and after the switch.

**Affects version**

v26.0.0.0 (stable, 253fdb826c). The function is the same on develop (read on 2026-12-25, not built).

**gem5 Modifications**

The build I tested has one unrelated change, in the x86 decoder (the `xchg` fix for #3880).

**To Reproduce**

1. Build with `scons build/X86/gem5.opt`.
2. Save this as `loop.c` and compile it with `gcc -O1 -g -static -o loop loop.c`:

```c
int main(void) { volatile unsigned long i = 0; for (;;) i++; }
```

3. Save this as `repro.py`:

```python
import sys
import m5
from gem5.components.boards.simple_board import SimpleBoard
from gem5.components.cachehierarchies.classic.private_l1_cache_hierarchy import PrivateL1CacheHierarchy
from gem5.components.memory import SingleChannelDDR3_1600
from gem5.components.processors.cpu_types import CPUTypes
from gem5.components.processors.simple_switchable_processor import SimpleSwitchableProcessor
from gem5.isas import ISA
from gem5.resources.resource import BinaryResource
from gem5.simulate.simulator import Simulator

processor = SimpleSwitchableProcessor(
    starting_core_type=CPUTypes.ATOMIC, switch_core_type=CPUTypes.TIMING,
    clk_freq="1GHz", isa=ISA.X86, num_cores=1)
board = SimpleBoard(clk_freq="1GHz", processor=processor,
    memory=SingleChannelDDR3_1600("512MiB"),
    cache_hierarchy=PrivateL1CacheHierarchy("32KiB", "32KiB"))
board.set_se_binary_workload(BinaryResource(sys.argv[1]))
sim = Simulator(board=board)
sim.run(max_ticks=100_000_000)
if len(sys.argv) < 3:  # any second argument: control run without the switch
    processor.switch()
print("READY", flush=True)
sim.run(max_ticks=10**15)
```

4. Run `build/X86/gem5.opt --listener-mode=on repro.py $PWD/loop` and wait for `READY`.
5. In a second terminal, run `gdb -ex 'target remote :7000' ./loop`.

gem5 exits with the fatal error above. Without the switch
(`build/X86/gem5.opt --listener-mode=on repro.py $PWD/loop noswitch`), GDB attaches and `stepi` works.

**Expected behavior**

GDB attaches to the CPU that is now running, and can read registers and memory and step.

**Possible fix**

Update `tc` when the context it points to is replaced:

```diff
@@ -534,6 +534,9 @@ BaseRemoteGDB::replaceThreadContext(ThreadContext *_tc)
     auto it = threads.find(_tc->contextId());
     panic_if(it == threads.end(), "No context with ID %d found.",
             _tc->contextId());
+    // The selected context may be the one that is going away.
+    if (tc == it->second)
+        tc = _tc;
     it->second = _tc;
 }
 
```

With this change, the same script lets GDB attach after the switch, read memory and `stepi`.

**Host Operating System**

Ubuntu 24.04 (Docker container)

**Host ISA**

x86
