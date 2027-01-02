"""Runs inside gem5, around any config script (stdlib or classic).

Puts the console and GDB on Unix sockets in the run folder and lets the MCP
server send commands to a simulation that is already running.
"""
import ctypes
import json
import os
import runpy
import sys
import traceback

import m5
from m5.objects import Root, Terminal, Workload

RUN = os.environ["GEM5MCP_RUN"]
CONTROL_ID = 7700  # hypercall id, outside gem5's built-in range
SHM = f"/dev/shm/shared_gem5_signal_mem_{os.getpid()}"

Terminal.port = f"{RUN}/console.sock"
Workload.remote_gdb_port = f"{RUN}/gdb.sock"
Workload.wait_for_remote_gdb = os.environ.get("GEM5MCP_WAIT_GDB") == "1"
try:
    from m5.objects import BaseKvmCPU

    BaseKvmCPU.usePerf = False  # containers normally may not use perf
except ImportError:
    pass


# Lets a GDB in the same container attach to gem5 itself (PR_SET_PTRACER, PR_SET_PTRACER_ANY). Needs no extra rights.
ctypes.CDLL(None).prctl(0x59616D61, ctypes.c_ulong(-1), 0, 0, 0)


def arm():
    """Refill the mailbox gem5 reads on SIGCONT (it overwrites it each time)."""
    msg = json.dumps({"id": CONTROL_ID, "payload": {"from": "gem5mcp"}})
    with open(SHM, "wb") as f:
        f.write(msg.encode().ljust(4096, b"\0"))


def command(req):
    action = req["action"]
    if action == "status":
        pass
    elif action == "trace":
        bad = [f for f in req["flags"] if f.lstrip("-") not in m5.debug.flags]
        if bad:
            raise ValueError(f"unknown debug flags: {bad}")
        for f in req["flags"]:
            flag = m5.debug.flags[f.lstrip("-")]
            flag.disable() if f.startswith("-") else flag.enable()
    elif action == "dump_stats":
        m5.stats.dump()
    elif action == "reset_stats":
        m5.stats.reset()
    elif action == "checkpoint":
        m5.checkpoint(req["path"])
    elif action == "switch_cpu":
        Root.getInstance().board.processor.switch()
        print("switching CPU model")  # server.py looks for this text
    else:
        raise ValueError(f"unknown action {action}")
    return {"ok": True, "tick": m5.curTick()}


handled = [None]


def handle_control():
    with open(f"{RUN}/control.json") as f:
        req = json.load(f)
    if req["seq"] == handled[0]:  # the server repeats its signal until it is answered
        arm()
        return
    handled[0] = req["seq"]
    try:
        reply = command(req)
    except Exception as e:
        reply = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    reply["seq"] = req["seq"]
    arm()
    with open(f"{RUN}/reply.tmp", "w") as f:
        json.dump(reply, f)
    os.replace(f"{RUN}/reply.tmp", f"{RUN}/reply.json")


sim_module = sys.modules["m5.simulate"] if "m5.simulate" in sys.modules else m5._simulate_module
real_fix = sim_module._fix_all_objects


def fix_all_objects(root):
    """One KVM core needs no event queue of its own. Sharing the main queue keeps gem5 out of
    parallel mode, in which attaching GDB aborts the simulation (assert in eventq.cc).
    Also gives every serial port a socket of its own."""
    real_fix(root)
    kvm_cores = [o for o in root.descendants() if "KvmCPU" in type(o).__name__]
    if len(kvm_cores) == 1:
        for obj in root.descendants():
            obj.eventq_index = 0
        root.sim_quantum = 0
    # ARM boards have four serial ports. The console is the one nearest the board; the others may not take its socket.
    terminals = sorted((o for o in root.descendants() if isinstance(o, Terminal)), key=lambda o: o.path().count("."))
    for n, obj in enumerate(terminals[1:], 2):
        obj.port = f"{RUN}/console{n}.sock"


sim_module._fix_all_objects = fix_all_objects
real_create = sim_module._create_cpp_objects


def create_cpp_objects(root, ckpt_dir=None):
    real_create(root, ckpt_dir or os.environ.get("GEM5MCP_RESTORE") or None)


sim_module._create_cpp_objects = create_cpp_objects
real_simulate = m5.simulate


def simulate(*args, **kwargs):
    if os.environ.get("GEM5MCP_CHECK") == "1":
        print("GEM5MCP: board instantiated OK")
        sys.stdout.flush()
        sys.exit(0)
    ticks = args[0] if args else kwargs.get("ticks", m5.MaxTick)
    end = ticks if ticks == m5.MaxTick else m5.curTick() + ticks
    while True:
        event = real_simulate(end if end == m5.MaxTick else end - m5.curTick())
        if event.getCause() == "checkpoint":  # the guest's init asks for one when the OS is up
            if os.environ.get("GEM5MCP_CHECKPOINT") == "1":
                m5.checkpoint(f"{RUN}/saving")
                os.rename(f"{RUN}/saving", f"{RUN}/checkpoint-os-ready-{m5.curTick()}")  # it is complete once it has this name
            continue
        if event.getHypercallId() != CONTROL_ID:
            print(f"GEM5MCP: exit event '{event.getCause()}' code {event.getCode()} at tick {m5.curTick()}")
            sys.stdout.flush()
            return event
        handle_control()


m5.simulate = simulate
arm()
config = sys.argv[1]
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(config))
try:
    runpy.run_path(config, run_name="__m5_main__")
except Exception:
    traceback.print_exc()
    sys.stderr.flush()
    sys.exit(1)
