# Look inside gem5 itself

For a gem5 that crashes, hangs or calculates something wrong, and for your own plugin (`gem5-extend`). `gdb(..., target="gem5")` debugs the gem5 program, with its
C++ functions, source lines and variables. The normal `gdb` debugs the simulated machine.

Try the cheaper ways first: the message in `search_log(run_id, file="stderr", tail=40)`, and a trace flag.

## Use it

```
gdb(run_id, ["bt 12"], target="gem5")                                        where is gem5 now?
gdb(run_id, ["break gem5::HelloPlugin::sayHello", "continue", "bt 5", "info locals", "p left"], target="gem5")
gdb(run_id, ["p (void)gem5::schedBreak(5000000)", "continue", "bt 5"], target="gem5")    stop at this tick
gdb(run_id, ["detach"], target="gem5")                                       let it run on
```

- The first call takes 15 to 30 seconds: GDB reads the symbols of gem5.
- gem5 stands still while it is stopped there, and so does the guest. Other tools say so. Always end with `detach`.
- C++ names start with `gem5::`. Find them with `info functions NAME`.
- Useful: `p (void)gem5::eventqDump()` prints the coming events to the run's `stdout`, `p *this`, `p pkt->print()`, `frame N`.
- gem5 is compiled with optimization, so some variables show as `<optimized out>`. Look one frame higher.

## Which case is it?

| Case | How |
|---|---|
| It crashes soon after the start | `start_run(wait_for_gdb=True)` holds the simulation at its first instruction. Attach with `target="gem5"`, `continue`, and let the guest go in a second call with `gdb(run_id, ["detach"])`. GDB stops at the crash: `bt` |
| `panic` or `assert` | The same, with `["break abort", "continue"]` |
| It hangs and the tick does not move (`control_run(run_id, "status")`) | `bt 20` two or three times. The function that is always there is the loop |
| The tick moves but nothing happens | Something waits for an event that never comes: usually a port that was told "busy" and never called back. `eventqDump` shows what is still planned |
| It ended already | gem5 prints its own backtrace for a crash: `search_log(run_id, file="stderr", tail=60)`. Runs repeat exactly, so start it again and attach |

## Then

Fix a plugin with `gem5-extend`. For a bug in gem5, make the smallest board and program that show it, and look at https://github.com/gem5/gem5/issues before you report it.
