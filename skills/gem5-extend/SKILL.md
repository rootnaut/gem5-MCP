---
name: gem5-extend
description: Use when adding to or changing gem5 itself. Plugins, new SimObjects (devices, prefetchers, predictors), EXTRAS, rebuilding gem5, and outside simulators such as DRAMSim3, DRAMSys, SST or SystemC.
---

# Add your own parts to gem5

## Do you need new code?

1. **A setting or another part that gem5 already has**: no. Change the board script: `gem5-board`, `gem5-cpu`, `gem5-memory`.
2. **A new combination of existing parts**: no. Write a Python class in the board script.
3. **New behaviour** (a device, a prefetcher, a predictor): yes, a plugin in C++.
4. **Another simulator** connected to gem5: see [outside simulators](references/external.md).

## A plugin

A plugin is a folder in the workspace's `plugins/`. `setup_build` compiles every folder there into gem5, and gem5's own source stays as it
is. Example: `plugins/hello/` with four files. Files include each other by the name of the folder.

`SConscript`:
```python
Import('*')
SimObject('HelloPlugin.py', sim_objects=['HelloPlugin'])
Source('hello_plugin.cc')
DebugFlag('HelloPlugin')
```

`HelloPlugin.py`, the settings that a board can change:
```python
from m5.params import *
from m5.SimObject import SimObject

class HelloPlugin(SimObject):
    type = "HelloPlugin"
    cxx_header = "hello/hello_plugin.hh"
    cxx_class = "gem5::HelloPlugin"
    times = Param.Unsigned(1, "How many times to say hello")
```

`hello_plugin.hh`:
```cpp
#ifndef __HELLO_HELLO_PLUGIN_HH__
#define __HELLO_HELLO_PLUGIN_HH__
#include "params/HelloPlugin.hh"  // made by gem5 from HelloPlugin.py
#include "sim/sim_object.hh"

namespace gem5
{
class HelloPlugin : public SimObject
{
  public:
    HelloPlugin(const HelloPluginParams &p);
    void startup() override;
  private:
    void sayHello();
    EventFunctionWrapper event;
    unsigned left;
};
} // namespace gem5
#endif
```

`hello_plugin.cc`:
```cpp
#include "hello/hello_plugin.hh"
#include "base/trace.hh"
#include "debug/HelloPlugin.hh"

namespace gem5
{
HelloPlugin::HelloPlugin(const HelloPluginParams &p)
    : SimObject(p), event([this]{ sayHello(); }, name()), left(p.times) {}

void HelloPlugin::startup() { schedule(event, curTick() + 1000); }

void HelloPlugin::sayHello()
{
    --left;  // not inside DPRINTF: its arguments are skipped when the flag is off
    DPRINTF(HelloPlugin, "hello, %u left\n", left);
    if (left)
        schedule(event, curTick() + 1000);
}
} // namespace gem5
```

Then:

1. `setup_build(isa)` with the build the board uses. Follow it with `setup_status`. If it says LAST BUILD FAILED, the first `error:` in the
   workspace's `build.log` is the cause. The older gem5 stays usable.
   Tell the user the time: on an 8-core PC the first build with a plugin took 31 minutes, and after a change in it 3.5 minutes.
2. Use it in a board: `from m5.objects import HelloPlugin`, then `board.hello = HelloPlugin(times=3)`. Save with `write_board`.
3. See it work: `start_run(board, debug_flags=["HelloPlugin"])`, then `search_log(run_id, file="trace", tail=20)`.

To take a plugin out, move its folder out of `plugins/` and build again. Boards that use it then fail in `check_board`.

## Start from the nearest existing part

Copy the idea of a small class in gem5, and inherit from its base class:

| You want | Base class | Look at |
|---|---|---|
| Something with events and no connections | `SimObject`, `ClockedObject` | `src/learning_gem5/part2/hello_object.cc` |
| Something between CPU and memory | `ClockedObject` with ports | `src/learning_gem5/part2/simple_memobj.cc`, `simple_cache.cc` |
| A device with registers | `BasicPioDevice`, `DmaDevice` | `src/dev/io_device.hh`, `src/dev/isa_fake.cc` |
| A prefetcher | `QueuedPrefetcher` | `src/mem/cache/prefetch/tagged.cc` |
| A replacement policy | `BaseReplacementPolicy` | `src/mem/cache/replacement_policies/lru_rp.cc` |
| A branch predictor | `ConditionalPredictor` | `src/cpu/pred/2bit_local.cc` |
| A coherence protocol | SLICC files | the Ruby part of `gem5-memory` |

Read the `AGENTS.md` of that folder in gem5's source first (`src/cpu`, `src/mem`, `src/mem/ruby`, `src/python`). For code that should go into gem5 itself, also
read `CONTRIBUTING.md` and `TESTING.md` there.

## Rules that save time

- gem5 is driven by events. Never wait in a loop: schedule an event for later.
- A port that answers "busy" must call the other side again later (`sendRetryReq`, `sendRetryResp`). Forgetting this is the usual cause of a hang.
- Count what matters with gem5's statistics, and print with `DPRINTF`, not `printf`: it costs nothing when its flag is off.
- State that must survive a checkpoint needs `serialize` and `unserialize`.
- Prefer a plugin to editing `gem5/src`. If an edit there is unavoidable, tell the user, and keep it as a patch.

## Check that it works

1. `setup_status` shows no failed build, and `check_board` accepts a board that uses the part.
2. `search_log` shows its debug messages, at ticks that make sense.
3. The program still gives the right answer, and a run without the part gives the same numbers as before.
4. It hangs, crashes or does nothing: `gem5-debug`, which can also stop inside your C++ code with `gdb(..., target="gem5")`. Fix the plugin here, build, and run the same case again.

## Next

- `gem5-board` to put it into a full machine.
- `gem5-experiment` to compare it with what gem5 already has.
