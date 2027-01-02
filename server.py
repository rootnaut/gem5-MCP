#!/usr/bin/env python3
"""MCP server for building, booting and debugging gem5 machines."""
import fcntl
import functools
import itertools
import json
import os
import queue
import re
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

import symbols

CODE = Path(__file__).resolve().parent
# The workspace: gem5, boards, runs. Apart from the code, so a plugin update or uninstall leaves it alone.
ROOT = Path(os.environ.get("GEM5MCP_HOME") or CODE).expanduser().resolve()
GEM5 = ROOT / "gem5"
RUNS = ROOT / "runs"
GEM5_COMMIT = "253fdb826cb6fbdffadb59d4e30994d831e18e9f"  # v26.0.0.0; the patches are made for it
IMAGE = os.environ.get("GEM5MCP_IMAGE", "gem5mcp:2")  # raise the number when docker/Dockerfile changes
KERNEL = ROOT / "resources" / "vmlinux-5.4.49"
KVM_KERNEL = ROOT / "resources" / "vmlinux-5.15.180"
ARM_KERNEL = ROOT / "resources" / "arm64-vmlinux-5.15.36"
ARM_BOOTLOADER = ROOT / "resources" / "arm64-boot-foundation"
RISCV_KERNEL = ROOT / "resources" / "riscv-bootloader-vmlinux-5.10"
DIST = "https://dist.gem5.org/dist"
ALPINE = "https://dl-cdn.alpinelinux.org/alpine/v3.25/releases"
# Architecture: gem5 ISA name, GNU compiler prefix, m5 build name, Alpine name, and the files it needs (path, URL, sha256 or md5).
ARCHES = {
    "x86": ("X86", "", "x86", "x86_64", [
        (KERNEL, f"{DIST}/v22-1/kernels/x86/static/vmlinux-5.4.49", "60a53c7d47d7057436bf4b9df707a841"),
        (KVM_KERNEL, f"{DIST}/develop/kernels/x86/static/x86-linux-kernel-5.15.180", "77862361249ad1c5abc6d55f3a5de552")],
        "b1382140c8e6c1b83d2aa7a1e2f1ea96d049110e9e75f79ea64af63ec0fa5a53"),
    "arm": ("ARM", "aarch64-linux-gnu-", "arm64", "aarch64", [
        (ARM_KERNEL, f"{DIST}/v22-1/kernels/arm/static/arm64-vmlinux-5.15.36", "03bd04c44efc155d3a678ac3d7ed9b74"),
        (ARM_BOOTLOADER, f"{DIST}/v22-1/bootloaders/arm/boot_foundation.arm64-20220707", "15ffc9c932c6a52da0b560fe8b7b58a2")],
        "ec3045bc27d4fdb0a6f4405f7f8a71058477832225c03f853f062e949d442964"),
    "riscv": ("RISCV", "riscv64-linux-gnu-", "riscv", "riscv64", [
        (RISCV_KERNEL, f"{DIST}/v22-1/kernels/riscv/static/bootloader-vmlinux-5.10", "ac29fe5f71c096e6b2044b4e4d623edc")],
        "a063c755016f21902d3fee36674737e9dffd2008b610eeefe59221512c93cd72"),
}
MAX_TEXT = 12000
FILE_LIMIT = 20 * 1024**3  # a trace left on can otherwise fill the disk

mcp = MCPServer(
    "gem5",
    instructions=(
        "Build, run, measure and debug gem5 simulated machines. Start with setup_status. "
        "Usual flow: create_board -> start_run(until=...) -> boot_report. "
        "To debug or measure a booted Linux: boot once with cpu='kvm', control_run(checkpoint), then start_run(restore=...) "
        "on an atomic or o3 board. That takes seconds instead of a slow boot. "
        "Call guide() first for the map of gem5 topics: it names the guide, tools and files for each kind of request."
    ),
)


def tool(fn):
    """Register a tool. The SDK hides the text of ordinary exceptions, and the caller needs it to fix the problem."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired, re.error) as e:
            raise ToolError(f"{type(e).__name__}: {e}") from e

    mcp.tool()(wrapper)
    return fn


# ---------------------------------------------------------------- helpers


def sh(cmd, timeout=60, stdin=None):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin, errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


def clip(text, limit=MAX_TEXT):
    if len(text) <= limit:
        return text
    return f"[... {len(text) - limit} earlier characters cut ...]\n" + text[-limit:]


def safe_name(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,40}", name):
        raise ValueError("names may only use letters, digits, - and _ (max 41 characters)")
    return name


def inside(path):
    """Resolve a path and require it to be in the workspace, the only folder containers can see."""
    p = Path(path)
    p = (p if p.is_absolute() else ROOT / p).resolve()
    if not p.is_relative_to(ROOT):
        raise ValueError(f"{p} is outside {ROOT}; copy it into {ROOT}/resources first")
    if not p.exists():
        raise ValueError(f"{p} does not exist")
    return p


def docker_run(args, *opts):
    code = [] if CODE.is_relative_to(ROOT) else ["-v", f"{CODE}:{CODE}:ro"]
    return ["docker", "run", *opts, *code, "-u", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp",
            "-v", f"{ROOT}:{ROOT}", "-w", str(ROOT), IMAGE, *map(str, args)]


def arch_info(arch):
    if arch not in ARCHES:
        raise ValueError(f"arch must be one of {list(ARCHES)}")
    return ARCHES[arch]


def m5_tool(arch):
    return ROOT / "resources" / ("m5" if arch == "x86" else f"m5-{arch}")


def alpine(arch):
    return ROOT / "resources" / f"alpine-{arch}.tar.gz"


def gem5_binary(isa="X86"):
    for name in (isa, "ALL"):
        p = GEM5 / "build" / name / "gem5.opt"
        if p.exists():
            return p
    raise ValueError(f"gem5 for {isa} is not built yet; call setup_build(isa='{isa}')")


def script_isa(path, isa=""):
    """The ISA to run a board script with: as asked, or the one the script names."""
    m = re.search(r"\bISA\.(\w+)", read(path))
    return isa or (m[1].upper() if m else "X86")


def is_x86(path):
    """Whether the guest is x86. script_isa may name the ALL build instead."""
    return not {"ARM", "RISCV"} & set(re.findall(r"\bISA\.(\w+)", read(path)))


def run_dir(run_id):
    d = RUNS / safe_name(run_id)
    if not (d / "meta.json").exists():
        raise ValueError(f"no run '{run_id}'; known runs: {sorted(p.name for p in RUNS.iterdir()) if RUNS.exists() else []}")
    return d


def container(run_id):
    return f"gem5mcp-{run_id}"


def state(run_id):
    """Current run state. Records the exit code and removes the container once it has ended."""
    d = run_dir(run_id)
    meta = json.loads((d / "meta.json").read_text())
    if "exit_code" in meta:
        return meta
    code, out = sh(["docker", "inspect", "-f", "{{.State.Running}} {{.State.ExitCode}} {{.State.OOMKilled}}", container(run_id)])
    if code:
        if "No such" not in out:
            raise RuntimeError(f"docker: {out}")
        meta["exit_code"] = "unknown (container disappeared)"
    else:
        running, exit_code, oom = out.split()
        if running == "true":
            meta["running"] = True
            return meta
        meta["exit_code"] = "out of memory" if oom == "true" else int(exit_code)
        _, log = sh(["docker", "logs", container(run_id)])
        if log:
            (d / "docker.log").write_text(log)
    meta["running"] = False
    # Another process may watch the same run: save the exit code whole, and before the container that holds it goes.
    part = d / f"meta.{os.getpid()}.part"
    part.write_text(json.dumps(meta, indent=1))
    part.replace(d / "meta.json")
    if not code:
        sh(["docker", "rm", container(run_id)])
    return meta


def read(path, default=""):
    try:
        return Path(path).read_text(errors="replace")
    except FileNotFoundError:
        return default


def console_file(d):
    """The guest's serial output; the board with most output wins when there are several UARTs."""
    files = [p for p in d.glob("*") if re.search(r"(terminal|com_\d.*device|\.device)$", p.name)]
    return max(files, key=lambda p: p.stat().st_size, default=None)


def console_text(d):
    f = console_file(d)
    return read(f).replace("\r", "") if f else ""


def config_json(d):
    text = read(d / "config.json")
    return json.loads(text) if text else {}


def objects(node, path="root"):
    """Yield (path, params) for each SimObject in a gem5 config.json tree."""
    if isinstance(node, list):
        for i, child in enumerate(node):
            yield from objects(child, f"{path}{i}" if len(node) > 1 else path)
    elif isinstance(node, dict):
        if "type" in node and "cxx_class" in node:
            yield node.get("path") or path, node
        for key, child in node.items():
            if isinstance(child, (dict, list)):
                yield from objects(child, f"{path}.{key}")


def find_workload(d):
    for path, o in objects(config_json(d)):
        if o.get("object_file"):
            return o
    return {}


control_lock = threading.Lock()


def control(run_id, action, timeout=20, **kw):
    """Send a command to a live simulation (see launch.py)."""
    d = run_dir(run_id)
    if not state(run_id).get("running"):
        raise ValueError(f"run '{run_id}' is not running")
    if run_id in gdbs:
        raise ValueError("GDB has the simulation; detach first with gdb(run_id, 'detach')")
    if gem5_is_stopped(run_id):
        raise ValueError("gem5 itself is stopped in GDB; first gdb(run_id, ['detach'], target='gem5')")
    with control_lock:
        seq = time.time_ns()
        tmp = d / "control.tmp"
        tmp.write_text(json.dumps({"action": action, "seq": seq, **kw}))
        tmp.replace(d / "control.json")
        end, signalled = time.time() + timeout, 0.0
        while time.time() < end:
            if time.time() - signalled > 1:  # a signal sent while gem5 is still starting is lost, so repeat it
                code, out = sh(["docker", "kill", "-s", "CONT", container(run_id)])
                if code:
                    raise RuntimeError(f"the run ended before it answered: {out}")
                signalled = time.time()
            reply = json.loads(read(d / "reply.json") or "{}")
            if reply.get("seq") == seq:
                if not reply["ok"]:
                    raise ValueError(reply["error"])
                return reply
            time.sleep(0.05)
    raise TimeoutError("the simulation did not answer; it may still be starting, or be stopped waiting for GDB")


# ---------------------------------------------------------------- setup


def plugins():
    """The folders with extra gem5 code that setup_build compiles in."""
    folders = sorted(p for p in (ROOT / "plugins").glob("*") if p.is_dir() and not p.name.startswith("."))
    for p in folders:
        try:
            safe_name(p.name)
        except ValueError as e:
            raise ValueError(f"cannot build the plugin folder {p.name!r}: {e}") from None
    return folders


def build_lock():
    """Held by the build script until it ends, so that it also covers the downloads. BlockingIOError if a build runs."""
    f = open(ROOT / "build.lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        raise
    return f


def building():
    try:
        build_lock().close()
        return False
    except BlockingIOError:
        return True


def build_result(log):
    """Empty after a good build, otherwise the end of the build log."""
    return "" if log.strip().endswith("BUILD FINISHED") else log[-1500:].strip()


def write_editor_files():
    """Settings for VS Code and VSCodium. An existing .vscode belongs to the user and is left alone."""
    if not (ROOT / ".vscode").exists():
        shutil.copytree(CODE / "editor", ROOT / ".vscode")


@tool
def setup_status() -> str:
    """Check that everything is ready: Docker, container image, gem5 build, plugins, kernel, guest tools, KVM."""
    lines = []

    def item(ok, name, fix=""):
        lines.append(f"[{'ok' if ok else 'MISSING'}] {name}" + ("" if ok or not fix else f" -> {fix}"))

    lines.append(f"workspace: {ROOT}")
    code, _ = sh(["docker", "version", "-f", "{{.Server.Version}}"])
    item(code == 0, "docker daemon", "start Docker and make sure your user may use it")
    item(code == 0 and sh(["docker", "image", "inspect", IMAGE])[0] == 0, "container image", "setup_build")
    item((GEM5 / "SConstruct").exists(), "gem5 source", "setup_build")
    built = sorted(p.parent.name for p in GEM5.glob("build/*/gem5.opt"))
    item(bool(built), f"gem5 binary {built}", "setup_build")
    try:
        if names := [p.name for p in plugins()]:
            lines.append(f"plugins in the next build: {names}")
    except ValueError as e:
        lines.append(f"[WRONG] {e}")
    for arch, (isa, _, _, _, files, _) in ARCHES.items():
        needed = [m5_tool(arch), alpine(arch), *(f[0] for f in files)]
        if {isa, "ALL"} & set(built) or arch == "x86":
            missing = [p.name for p in needed if not p.exists()]
            item(not missing, f"{arch} kernels and guest tools {missing or ''}".rstrip(), f"setup_build(isa='{isa}')")
        else:
            lines.append(f"[not set up] {arch} (optional) -> setup_build(isa='{isa}'), or isa='ALL' for every architecture")
    kvm = os.access("/dev/kvm", os.R_OK | os.W_OK)
    item(kvm, "KVM (optional, only for cpu='kvm')", "give your user access to /dev/kvm")
    if building():
        lines.append("BUILD IN PROGRESS, last output: " + read(ROOT / "build.log")[-300:].strip())
    elif failed := build_result(read(ROOT / "build.log")):
        lines.append("LAST BUILD FAILED" + (", so the older gem5 is still in use" if built else "") + ". Its last output:\n" + failed)
    return "\n".join(lines)


@tool
def setup_build(isa: str = "X86", jobs: int = 0) -> str:
    """Download gem5 and compile it in Docker, in the background. Safe to repeat: finished steps are skipped.

    isa: X86, ARM, RISCV, or ALL for every architecture. Each compile is slow; follow it with setup_status.
    Every folder in the workspace's plugins/ is compiled into gem5. Call this again after adding, changing or removing one.
    """
    if not re.fullmatch(r"[A-Za-z0-9_]+", isa):
        raise ValueError("bad isa name")
    try:
        lock = build_lock()
    except BlockingIOError:
        return "a build is already running; see setup_status"
    if not jobs:
        # A gem5 compile job can need about 2 GB, so memory limits the job count too.
        mem_gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_AVPHYS_PAGES") / 1024**3
        cached = re.search(r"MemAvailable:\s+(\d+)", read("/proc/meminfo"))
        mem_gb = int(cached[1]) / 1024**2 if cached else mem_gb
        jobs = max(1, min((os.cpu_count() or 2) - 2, int(mem_gb // 2)))
    write_editor_files()
    q = shlex.quote
    extra = plugins()
    # Always given, even when empty: gem5 remembers the value of the build before.
    extras = q("EXTRAS=" + ":".join(map(str, extra)))
    arches = [a for a, info in ARCHES.items() if isa in (info[0], "ALL")]
    # `env`, because a shell cannot set a variable that has a dot in its name.
    m5 = "".join(f" && env {ARCHES[a][2]}.CROSS_COMPILE={ARCHES[a][1]} scons build/{ARCHES[a][2]}/out/m5 "
                 f"&& cp build/{ARCHES[a][2]}/out/m5 {q(str(m5_tool(a)))}" for a in arches)
    build = " ".join(map(q, docker_run(
        ["sh", "-c", f"cd {q(str(GEM5))} && scons build/{isa}/gem5.opt {extras} -j{jobs} --ignore-style && cd util/m5{m5}"],
        "--rm", "--name", "gem5mcp-setup")))
    wanted = [f for a in arches for f in ARCHES[a][4]]
    wanted += [(alpine(a), f"{ALPINE}/{ARCHES[a][3]}/alpine-minirootfs-3.25.1-{ARCHES[a][3]}.tar.gz", ARCHES[a][5]) for a in arches]
    downloads = "".join(f"""if [ ! -e {q(str(path))} ]; then
  curl -fL -o resources/download.part {url}
  echo '{digest}  resources/download.part' | {'md5sum' if len(digest) == 32 else 'sha256sum'} -c
  mv resources/download.part {q(str(path))}
fi
""" for path, url, digest in wanted)
    script = f"""set -e
cd {q(str(ROOT))}
mkdir -p resources
if [ ! -e gem5/SConstruct ]; then
  git init -q gem5
  git -C gem5 fetch -q --depth 1 https://github.com/gem5/gem5 {GEM5_COMMIT}
  git -C gem5 checkout -q FETCH_HEAD
fi
docker image inspect {IMAGE} >/dev/null 2>&1 || docker build -t {IMAGE} {q(str(CODE / "docker"))}
for p in {q(str(CODE / "patches"))}/*.patch; do
  git -C gem5 apply --reverse --check "$p" 2>/dev/null || git -C gem5 apply "$p"
done
{downloads}{build}
echo BUILD FINISHED"""
    with open(ROOT / "build.log", "w") as log:
        subprocess.Popen(["bash", "-c", script], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                         pass_fds=[lock.fileno()])
    lock.close()  # the script has its own copy and holds the lock until it ends
    with_plugins = f" and plugins {[p.name for p in extra]}" if extra else ""
    return f"building {isa}{with_plugins} with {jobs} jobs in the background; check setup_status"


def guides():
    """Every skill and topic file, by the name `guide` takes: 'board', 'debug/boot'."""
    found = {}
    for skill in sorted((CODE / "skills").glob("*/SKILL.md")):
        topic = skill.parent.name.removeprefix("gem5-")
        found[topic] = skill
        found |= {f"{topic}/{f.stem}": f for f in sorted(skill.parent.glob("references/*.md"))}
    return found


@tool
def guide(topic: str = "") -> str:
    """Step-by-step guidance for work with gem5. Without a topic: the map, which shows the topic, tools and files for each request."""
    found = guides()
    if (topic or "gem5") not in found:
        raise ValueError(f"topics: {list(found)}")
    return found[topic or "gem5"].read_text()


# ---------------------------------------------------------------- boards

CPUS = ("atomic", "timing", "minor", "o3", "kvm")


def named_kernel(path):
    """The kernel itself, or a copy with its function names restored if it was stripped of them."""
    try:
        if symbols.has_symbols(path):
            return path
        copy = path.with_name(path.name + "-symbols")
        if not copy.exists() or copy.stat().st_mtime < path.stat().st_mtime:
            symbols.add_symbols(path, copy)
        return copy
    except (ValueError, IndexError, struct.error):  # not a kernel this can read; check_board warns about it
        return path


THREE_LEVELS = '''
class ThreeLevelCacheHierarchy(PrivateL1PrivateL2CacheHierarchy):
    """Private L1 and L2 caches for each core, and one L3 cache shared by all cores."""

    def __init__(self, l3_size, **sizes):
        super().__init__(**sizes)
        self.l3 = L2Cache(size=l3_size, assoc=16, tag_latency=30, data_latency=30, mshrs=32)
        self.l3bus = L2XBar()

    def incorporate_cache(self, board):
        board.connect_system_port(self.membus.cpu_side_ports)
        for _, port in board.get_mem_ports():
            self.membus.mem_side_ports = port
        self.l3.cpu_side = self.l3bus.mem_side_ports
        self.l3.mem_side = self.membus.cpu_side_ports
        cores = board.get_processor().get_cores()
        self.l2buses = [L2XBar() for _ in cores]
        self.l1icaches = [L1ICache(size=self._l1i_size) for _ in cores]
        self.l1dcaches = [L1DCache(size=self._l1d_size) for _ in cores]
        self.l2caches = [L2Cache(size=self._l2_size) for _ in cores]
        for i, cpu in enumerate(cores):
            cpu.connect_icache(self.l1icaches[i].cpu_side)
            cpu.connect_dcache(self.l1dcaches[i].cpu_side)
            self.l1icaches[i].mem_side = self.l2buses[i].cpu_side_ports
            self.l1dcaches[i].mem_side = self.l2buses[i].cpu_side_ports
            self._connect_table_walker(i, cpu)
            self.l2caches[i].cpu_side = self.l2buses[i].mem_side_ports
            self.l2caches[i].mem_side = self.l3bus.cpu_side_ports
            if board.get_processor().get_isa() == ISA.X86:
                cpu.connect_interrupt(self.membus.mem_side_ports, self.membus.cpu_side_ports)
            else:
                cpu.connect_interrupt()
        if board.has_coherent_io():
            self._setup_io_cache(board)
'''


def board_script(arch, name, cpu, cores, memory, clock, cache, l1i, l1d, l2, l3, switch_to, kernel, disk, root, kernel_args, program, program_args):
    """Return a plain gem5 stdlib config. It has no dependency on this server."""
    isa = ARCHES[arch][0]
    cpu_import, cpu_code = "from gem5.components.processors.simple_processor import SimpleProcessor", (
        f"processor = SimpleProcessor(cpu_type=CPUTypes.{cpu.upper()}, isa=ISA.{isa}, num_cores={cores}, clk_freq=\"{clock}\")")
    if switch_to:
        cpu_import = "from gem5.components.processors.simple_switchable_processor import SimpleSwitchableProcessor"
        cpu_code = f"""# Starts on {cpu}; the guest command `m5 workbegin 0 0` changes to {switch_to}.
processor = SimpleSwitchableProcessor(
    starting_core_type=CPUTypes.{cpu.upper()},
    switch_core_type=CPUTypes.{switch_to.upper()},
    isa=ISA.{isa},
    num_cores={cores},
    clk_freq="{clock}",
)"""
    if cache == "none":
        cache_import = "from gem5.components.cachehierarchies.classic.no_cache import NoCache"
        cache_code = "cache = NoCache()"
    elif cache == "classic":
        cache_import = ("from gem5.components.cachehierarchies.classic.private_l1_private_l2_cache_hierarchy import "
                        "PrivateL1PrivateL2CacheHierarchy")
        cache_code = f'cache = PrivateL1PrivateL2CacheHierarchy(l1i_size="{l1i}", l1d_size="{l1d}", l2_size="{l2}")'
        if l3:
            cache_import = "from m5.objects import L2XBar\n" + cache_import + (
                "\nfrom gem5.components.cachehierarchies.classic.caches.l1dcache import L1DCache"
                "\nfrom gem5.components.cachehierarchies.classic.caches.l1icache import L1ICache"
                "\nfrom gem5.components.cachehierarchies.classic.caches.l2cache import L2Cache")
            cache_code = THREE_LEVELS + f'\n\ncache = ThreeLevelCacheHierarchy("{l3}", l1i_size="{l1i}", l1d_size="{l1d}", l2_size="{l2}")'
    else:
        cache_import = ("from gem5.components.cachehierarchies.ruby.mesi_two_level_cache_hierarchy import "
                        "MESITwoLevelCacheHierarchy")
        cache_code = (f'cache = MESITwoLevelCacheHierarchy(l1i_size="{l1i}", l1i_assoc=8, l1d_size="{l1d}", l1d_assoc=8, '
                      f'l2_size="{l2}", l2_assoc=16, num_l2_banks=1)')
    if program:
        board_import = "from gem5.components.boards.simple_board import SimpleBoard as Board"
        workload = f"board.set_se_binary_workload(BinaryResource({program!r}), arguments={program_args!r})"
        resources = "BinaryResource"
    else:
        board = {"x86": "X86Board", "arm": "ArmBoard", "riscv": "RiscvBoard"}[arch]
        board_import = f"from gem5.components.boards.{arch}_board import {board} as Board"
        args = {"x86": ["earlyprintk=ttyS0", "console=ttyS0", "lpj=7999923"],
                "arm": ["earlycon=pl011,0x1c090000", "console=ttyAMA0", "lpj=19988480", "norandmaps", f"mem={memory}"],
                "riscv": ["earlycon=uart8250,mmio,0x10000000", "console=ttyS0"]}[arch] + [f"root={root}", "rw", *kernel_args]
        bootloader = f"\n    bootloader=BootloaderResource({str(ARM_BOOTLOADER)!r})," if arch == "arm" else ""
        workload = f"""board.set_kernel_disk_workload(
    kernel=KernelResource({kernel!r}),
    disk_image=DiskImageResource({disk!r}),{bootloader}
    kernel_args={args!r},
)"""
        resources = ("BootloaderResource, " if arch == "arm" else "") + "DiskImageResource, KernelResource"
    events = ""
    if switch_to:
        events = """

def switch_cpu():
    print("switching CPU model")
    processor.switch()
    m5.stats.reset()
    return False  # keep simulating

"""
    on_exit = ", on_exit_event={ExitEvent.WORKBEGIN: switch_cpu}" if switch_to else ""
    return f'''"""{name}: generated by gem5mcp. Edit freely; this is a normal gem5 script."""
import m5
from gem5.components.boards.{board_import.split("boards.")[1]}
{cache_import}
from gem5.components.memory.single_channel import SingleChannelDDR4_2400
from gem5.components.processors.cpu_types import CPUTypes
{cpu_import}
from gem5.isas import ISA
from gem5.resources.resource import {resources}
from gem5.simulate.exit_event import ExitEvent
from gem5.simulate.simulator import Simulator

{cpu_code}
{cache_code}
memory = SingleChannelDDR4_2400(size="{memory}")
board = Board(clk_freq="{clock}", processor=processor, memory=memory, cache_hierarchy=cache)
{workload}
{events}
simulator = Simulator(board=board{on_exit})
simulator.run()
'''


@tool
def create_board(
    name: str,
    cpu: str = "atomic",
    cores: int = 1,
    memory: str = "1GiB",
    clock: str = "3GHz",
    cache: str = "classic",
    l1i: str = "32KiB",
    l1d: str = "32KiB",
    l2: str = "256KiB",
    l3: str = "",
    switch_to: str = "",
    kernel: str = "",
    disk: str = "",
    root: str = "",
    kernel_args: list[str] | None = None,
    program: str = "",
    program_args: list[str] | None = None,
    arch: str = "x86",
    overwrite: bool = False,
) -> str:
    """Write a board as a normal gem5 Python script in boards/<name>.py, then check that it connects.

    Give either disk (boot Linux) or program (run one static binary, no OS).
    arch: x86, arm or riscv, the same as for the disk or program.
    cpu: atomic (best for boot debugging), timing, minor, o3 (out-of-order), kvm (x86 only; fastest, no tracing).
    switch_to: boot on cpu, then change to this model when the guest runs `m5 workbegin 0 0`.
    cache: none, classic, or ruby (x86 only; MESI; not with atomic).
    l3: third cache level shared by all cores, e.g. '2MiB' (classic only).
    kernel: an uncompressed vmlinux. Default on x86: Linux 5.4, or 5.15 with kvm.
    To restore a checkpoint from a kvm board on this one, give kernel='resources/vmlinux-5.15.180' and the same disk.
    root: default /dev/hda with the x86 5.4 kernel, /dev/sda with other x86 kernels, /dev/vda on arm and riscv. Partitioned images: e.g. /dev/sda1.
    For custom devices use write_board with your own script.
    """
    for value, allowed, what in ((cpu, CPUS, "cpu"), (switch_to, ("", *CPUS), "switch_to"), (cache, ("none", "classic", "ruby"), "cache")):
        if value not in allowed:
            raise ValueError(f"{what} must be one of {[a for a in allowed if a]}")
    arch_info(arch)
    if arch != "x86" and ("kvm" in (cpu, switch_to) or cache == "ruby"):
        raise ValueError("kvm and ruby are for arch='x86' here; use cpu='atomic' and cache='classic'")
    if cache == "ruby" and "atomic" in (cpu, switch_to):
        raise ValueError("ruby caches do not support the atomic CPU; use cache='classic' or cpu='timing'")
    if bool(disk) == bool(program):
        raise ValueError("give exactly one of disk (boot an OS) or program (run one binary)")
    if not 1 <= cores <= 64:
        raise ValueError("cores must be 1 to 64")
    if l3 and cache != "classic":
        raise ValueError("l3 needs cache='classic'")
    for v in (memory, clock, l1i, l1d, l2, l3 or "0B"):
        if not re.fullmatch(r"\d+(\.\d+)?[A-Za-z]+", v):
            raise ValueError(f"bad size or frequency {v!r}; use forms like 32KiB, 1GiB, 3GHz")
    default = {"arm": ARM_KERNEL, "riscv": RISCV_KERNEL}.get(arch) or (KVM_KERNEL if cpu == "kvm" else KERNEL)
    kernel_path = inside(kernel or default) if disk else ""
    root = root or ("/dev/vda" if arch != "x86" else "/dev/hda" if kernel_path == KERNEL else "/dev/sda")
    kernel_path = named_kernel(kernel_path) if disk else ""
    code = board_script(arch, name, cpu, cores, memory, clock, cache, l1i, l1d, l2, l3, switch_to,
                        str(kernel_path), str(inside(disk)) if disk else "", root,
                        kernel_args or [], str(inside(program)) if program else "", program_args or [])
    return write_board(name, code, overwrite)


@tool
def write_board(name: str, code: str, overwrite: bool = False, isa: str = "") -> str:
    """Save your own gem5 Python config as boards/<name>.py and check it. Any stdlib or classic gem5 script works."""
    path = ROOT / "boards" / f"{safe_name(name)}.py"
    if path.exists() and not overwrite:
        raise ValueError(f"{path} exists; pass overwrite=True to replace it")
    path.parent.mkdir(exist_ok=True)
    path.write_text(code)
    return f"wrote {path}\n{check_board(name, isa)}"


def lint_boot(cmdline, kernel, named):
    """Boot mistakes that otherwise show up as a silent hang."""
    notes = []
    if "console=" not in cmdline:
        notes.append("no console= in the kernel command line: the serial console will stay empty")
    if "earlyprintk" not in cmdline and "earlycon" not in cmdline:
        notes.append("no earlyprintk=: messages before the serial driver loads will be lost")
    if "root=" not in cmdline:
        notes.append("no root=: the kernel cannot mount a disk")
    if not named:
        notes.append(f"{kernel} has no symbols: gem5 cannot detect a kernel panic, and GDB cannot name functions. "
                     "Use the uncompressed, unstripped vmlinux")
    return notes


@tool
def check_board(name: str, isa: str = "") -> str:
    """Build the board in gem5 without simulating: finds bad parameters, unconnected ports and boot mistakes early."""
    path = inside(f"boards/{safe_name(name)}.py")
    isa = script_isa(path, isa)
    out = ROOT / "boards" / f"{name}.check"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    cmd = docker_run([gem5_binary(isa), "--listener-mode=off", "-d", out, CODE / "launch.py", path], "--rm",
                     "-e", f"GEM5MCP_RUN={out}", "-e", "GEM5MCP_CHECK=1", *kvm_opts())
    code, text = sh(cmd, timeout=300)
    if "GEM5MCP: board instantiated OK" not in text:
        return f"FAILED (exit {code}). gem5 said:\n{clip(text, 4000)}"
    lines = ["OK: gem5 built the board and all required ports are connected."]
    w = find_workload(out)
    if w:
        kernel = Path(w["object_file"])
        try:
            named = symbols.has_symbols(kernel)
        except (ValueError, IndexError, struct.error):
            named = False
        if on_kvm(out) and kernel == KERNEL and read("/proc/sys/kernel/split_lock_mitigate").strip() == "1" and "split_lock_detect" in read("/proc/cpuinfo"):
            lines.append("WARNING: this kernel will hang on KVM. The host slows down misaligned locks (split_lock_mitigate=1), "
                         f"and Linux 5.4 uses one early in boot. Use {KVM_KERNEL.name}")
        lines += ["WARNING: " + n for n in lint_boot(w.get("command_line", ""), kernel, named)]
        if not named and (copy := named_kernel(kernel)) != kernel:
            lines.append(f"  -> {copy} is the same kernel with its function names restored: use it in the board")
    lines += [ln for ln in text.splitlines() if "warn:" in ln and not re.search(USUAL_WARNINGS, ln)][:8]
    return "\n".join(lines) + "\n\n" + board_map(name)


PLUMBING = r"power_state|replacement_policy|\.tags|snoop_filter|voltage_domain|entries|\.fake_|empty_isa|bad_?addr|dvfs|smbios|description_table"
USUAL_WARNINGS = r"legacy stat|Sockets disabled|Bucket size|orphan SimObject|inactive timer|DRAM device capacity|orphan X86Board|Previously declared|no snooping ports"


@tool
def board_map(name: str, filter: str = "", ports: bool = False) -> str:
    """Show the parts of a checked board and, with ports=True, what each port connects to.

    filter: only parts whose path or type contains this text; adds their main parameters.
    """
    cfg = config_json(ROOT / "boards" / f"{safe_name(name)}.check")
    if not cfg:
        raise ValueError("no checked board with that name; run check_board first")
    rows = []
    for path, o in objects(cfg):
        if filter:
            if filter.lower() not in f"{path} {o['type']}".lower():
                continue
        elif path.count(".") > 3 or re.search(PLUMBING, path):
            continue
        rows.append(f"{path}  ({o['type']})")
        for k, v in o.items():
            if isinstance(v, dict) and "peer" in v:
                if ports:
                    rows.append(f"    {k} <-> {v['peer']}")
            elif filter and isinstance(v, (int, float, str)) and k not in ("type", "cxx_class", "path", "name", "eventq_index"):
                rows.append(f"    {k} = {v}")
    return clip("\n".join(rows) or "nothing matched")


# ---------------------------------------------------------------- guest programs and disks


@tool
def compile_guest(name: str, source: str, flags: list[str] | None = None, arch: str = "x86") -> str:
    """Compile C code to a static program at programs/<name>, for x86, arm or riscv (all 64-bit). flags defaults to ['-O1'].

    source: the C code, or the name of a bundled example: 'examples/spectre_v1.c' or 'examples/xchg_r8.c'.
    """
    if source in {f"examples/{p.name}" for p in (CODE / "examples").glob("*.c")}:
        source = (CODE / source).read_text()
    out = ROOT / "programs" / safe_name(name)
    out.parent.mkdir(exist_ok=True)
    src = out.with_suffix(".c")
    src.write_text(source)
    code, text = sh(docker_run([arch_info(arch)[1] + "gcc", "-static", *(flags or ["-O1"]), "-o", out, src, "-lm", "-lpthread"], "--rm"), timeout=120)
    return f"compile failed:\n{clip(text, 4000)}" if code else f"built {out}\n{text}".strip()


INIT = """#!/bin/sh
export PATH=/bin:/sbin:/usr/bin:/usr/sbin HOME=/root
mount -t proc proc /proc
mount -t sysfs sysfs /sys
[ -e /dev/mem ] || mount -t devtmpfs dev /dev
[ -e /dev/mem ] || mknod /dev/mem c 1 1
echo GEM5MCP_USERSPACE_READY
m5 checkpoint 2>/dev/null  # saved only if the run was started with checkpoint=True
sh /root/run.sh
echo GEM5MCP_RUN_DONE status=$?
"""
# Address-mode m5 calls work on every CPU model including KVM.
M5_WRAPPER = '#!/bin/sh\nexec /sbin/m5.bin --addr "$@"\n'


@tool
def make_disk(name: str, run: str = "", files: dict[str, str] | None = None, shell: bool = True, size_mb: int = 32,
              overwrite: bool = False, arch: str = "x86", system: str = "") -> str:
    """Make a small bootable Linux disk at disks/<name>.img. Needs no root and no big download.

    run: shell commands started after boot. Files are in /root, for example 'm5 workbegin 0 0; /root/hello'.
    files: {guest path: file in the workspace}, for example {'/root/hello': 'programs/hello'}.
    system: 'busybox' (x86 only, the default there), 'alpine' (Alpine Linux, the default on arm and riscv), or the path of a root
        filesystem .tar.gz in the workspace, such as another distribution's container image. Raise size_mb for a big one.
    shell: True leaves a shell on the console after run; False ends the simulation with `m5 exit`.
    """
    img = ROOT / "disks" / f"{safe_name(name)}.img"
    if img.exists() and not overwrite:
        raise ValueError(f"{img} exists; pass overwrite=True to replace it")
    if not 8 <= size_mb <= 8192:
        raise ValueError("size_mb must be 8 to 8192")
    arch_info(arch)
    system = system or ("busybox" if arch == "x86" else "alpine")
    if system == "busybox" and arch != "x86":
        raise ValueError("the busybox disk is for x86; use system='alpine'")
    base = None if system == "busybox" else alpine(arch) if system == "alpine" else inside(system)
    if not m5_tool(arch).exists() or base and not base.exists():
        raise ValueError(f"the {arch} guest files are missing; call setup_build(isa='{ARCHES[arch][0]}')")
    img.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=img.parent) as tmp:
        fs = Path(tmp)
        if base:
            q = shlex.quote
            code, text = sh(docker_run(["sh", "-c", f"tar -xf {q(str(base))} -C {q(str(fs))} --no-same-owner --exclude='dev/*' --exclude='./dev/*' "
                                        f"&& chmod -R u+rwX {q(str(fs))}"], "--rm"), timeout=300)
            if code:
                return f"could not unpack {base}:\n{clip(text, 2000)}"
        for d in ("bin", "sbin", "dev", "proc", "sys", "root", "tmp", "etc"):
            (fs / d).mkdir(exist_ok=True)

        def put(guest, content, mode=0o755):
            # resolve() stops a guest path such as ../../x, or a link in the root filesystem, from leaving the staging folder
            p = fs / guest.lstrip("/")
            p = p.parent.resolve() / p.name
            if p.name == ".." or not p.is_relative_to(fs.resolve()):
                raise ValueError(f"bad guest path {guest!r}")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.unlink(missing_ok=True)  # replace a link itself, not the file it names
            p.write_bytes(content)
            p.chmod(mode)

        tail = "command -v cttyhack >/dev/null && command -v setsid >/dev/null && exec setsid cttyhack sh\nexec sh\n" if shell else "m5 exit\n"
        put("sbin/init", (INIT + tail).encode())
        put("root/run.sh", (run + "\n").encode())
        if arch == "x86":
            put("bin/m5", M5_WRAPPER.encode())
        put("sbin/m5.bin" if arch == "x86" else "bin/m5", m5_tool(arch).read_bytes())
        for guest, host in (files or {}).items():
            put(guest, inside(host).read_bytes())
        script = (f"set -e; cd {shlex.quote(str(fs))}; " + ("" if base else "cp /usr/bin/busybox bin/busybox; "
                  "for a in $(bin/busybox --list); do case $a in init|busybox) ;; *) [ -e bin/$a ] || ln -s busybox bin/$a;; esac; done; ") +
                  f"rm -f {shlex.quote(str(img))}; "
                  # fakeroot: the guest must see files that belong to root, not to the user who made the disk
                  f"fakeroot sh -c 'chown -R 0:0 . && mke2fs -q -t ext4 -O ^metadata_csum,^64bit -d . \"$0\" {size_mb}M' {shlex.quote(str(img))}")
        code, text = sh(docker_run(["sh", "-c", script], "--rm"), timeout=300)
    return f"failed:\n{text}" if code else f"built {img} ({size_mb} MB)"


# ---------------------------------------------------------------- runs


def kvm_opts():
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        return []
    return ["--device", "/dev/kvm", "--group-add", str(os.stat("/dev/kvm").st_gid)]


def checkpoints(d):
    return sorted((p.parent for p in d.glob("checkpoint-*/m5.cpt")), key=lambda p: p.stat().st_mtime)


def machine(cfg):
    """What a checkpoint fixes. gem5 would restore it onto a different machine and then crash or misbehave."""
    parts = list(objects(cfg))
    return {
        "kernel": {o["object_file"].removesuffix("-symbols") for _, o in parts if o.get("object_file")},
        "disk": {o["image_file"] for _, o in parts if o.get("image_file")},
        "memory": sorted(str(r) for path, o in parts if path == "board" for r in o.get("mem_ranges", [])),
        "CPU names (one board has switch_to, or another number of cores)":
            {path for path, o in parts if "cpu_id" in o and ".switch" not in path},
    }


def find_checkpoint(run_id, board):
    """The latest checkpoint of a run, after checking that `board` is able to continue it."""
    found = checkpoints(run_dir(run_id))
    if not found:
        raise ValueError(f"run '{run_id}' has no checkpoint; make one with control_run('{run_id}', 'checkpoint')")
    if not (ROOT / "boards" / f"{board}.check" / "config.json").exists():
        check_board(board)
    old, new = machine(config_json(run_dir(run_id))), machine(config_json(ROOT / "boards" / f"{board}.check"))
    if wrong := [f"{k}: {old[k]} in the checkpoint, {new[k]} on this board" for k in old if old[k] != new[k]]:
        raise ValueError("the board does not match the checkpoint:\n" + "\n".join(wrong))
    for disk in old["disk"]:
        if Path(disk).stat().st_mtime > found[-1].stat().st_mtime:
            raise ValueError(f"{disk} was changed after the checkpoint, so the guest would see a corrupt disk; boot again")
    return found[-1]


@tool
def start_run(board: str, run_id: str = "", wait_for_gdb: bool = False, debug_flags: list[str] | None = None,
              debug_start: int = 0, debug_end: int = 0, isa: str = "", args: list[str] | None = None,
              restore: str = "", until: str = "", timeout: int = 120, checkpoint: bool = False) -> str:
    """Start boards/<board>.py in the background and return its run id.

    until: also wait for this console text, like wait_for with `timeout`. '/ # ' is the shell prompt of make_disk images.
    checkpoint: save the machine by itself once the OS is up, just before the disk's `run` commands (make_disk images). Restoring it
    on another board then runs those commands there, from their start.
    restore: a run id; continue from its latest checkpoint instead of booting. The board must have the same kernel, disk,
    memory and number of cores, but may have another CPU model and other caches.
    wait_for_gdb: stop before the very first guest instruction; then use gdb().
    debug_flags: gem5 trace flags, e.g. ['Exec'] (see debug_flags_list). Traces grow fast, so give a tick window
    (debug_start, debug_end), or switch tracing on later with trace().
    """
    script = inside(f"boards/{safe_name(board)}.py")
    isa = script_isa(script, isa)
    binary = gem5_binary(isa)
    ckpt = find_checkpoint(restore, board) if restore else ""
    run_id = safe_name(run_id or f"{board[:24]}-{time.strftime('%m%d-%H%M%S')}")
    d = RUNS / run_id
    d.mkdir(parents=True, exist_ok=False)
    if len(str(d / "console.sock")) > 100:
        raise ValueError("the workspace path is too long for Unix sockets; move the project to a shorter path")
    gem5 = [binary, "--listener-mode=on", "-r", "-e", "-d", d, "--debug-file=trace.log"]
    if debug_flags:
        gem5.append("--debug-flags=" + ",".join(debug_flags))
    if debug_start:
        gem5.append(f"--debug-start={debug_start}")
    if debug_end:
        gem5.append(f"--debug-end={debug_end}")
    shutil.copy(script, d / "board.py")  # keeps the result reproducible after the board is edited
    (d / "meta.json").write_text(json.dumps({"board": board, "isa": isa, "started": time.strftime("%F %T"), "restored": str(ckpt)}))
    code, out = sh(docker_run([*gem5, CODE / "launch.py", d / "board.py", *(args or [])], "-d", "--name", container(run_id),
                              "--ulimit", f"fsize={FILE_LIMIT}", "-e", f"GEM5MCP_RUN={d}",
                              "-e", f"GEM5MCP_WAIT_GDB={int(wait_for_gdb)}", "-e", f"GEM5MCP_RESTORE={ckpt}", "-e", f"GEM5MCP_CHECKPOINT={int(checkpoint)}", *kvm_opts()))
    if code:
        sh(["docker", "rm", container(run_id)])  # a failed start can leave a dead container behind
        shutil.rmtree(d)
        raise RuntimeError(f"docker could not start it: {out}")
    started = f"started run_id={run_id}\nfiles: {d}" + (f"\nrestored from {ckpt}" if ckpt else "")
    return started + (f"\n{wait_for(run_id, until, timeout)}" if until else "")


@tool
def list_runs() -> str:
    """List all runs with their state."""
    rows = []
    for meta in sorted(RUNS.glob("*/meta.json"), key=lambda p: p.stat().st_mtime):
        s = state(meta.parent.name)
        rows.append(f"{meta.parent.name}  board={s['board']}  " + ("RUNNING" if s.get("running") else f"ended, exit {s['exit_code']}")
                    + ("  has a checkpoint" if checkpoints(meta.parent) else ""))
    return "\n".join(rows) or "no runs yet"


@tool
def stop_run(run_id: str) -> str:
    """Stop a simulation cleanly so it writes its statistics. The run's files are kept."""
    run_dir(run_id)
    close_gdb(run_id)
    leave_gdb(run_id, gem5_gdbs)  # a stopped gem5 could not write its statistics
    if state(run_id).get("running"):
        sh(["docker", "stop", "-s", "INT", "-t", "20", container(run_id)], timeout=60)
    return f"stopped, exit {state(run_id).get('exit_code')}"


@tool
def wait_for(run_id: str, pattern: str = "", timeout: int = 120, from_offset: int = 0) -> str:
    """Wait until the serial console matches a regular expression, the kernel panics, the run ends, or the timeout passes (max 600 s)."""
    d = run_dir(run_id)
    rx = re.compile(pattern) if pattern else None
    end = time.time() + min(timeout, 600)
    size, changed = -1, time.time()
    while True:
        running = state(run_id).get("running")  # read before the console, so the last output is not missed
        text = console_text(d)
        if rx and (m := rx.search(text, from_offset)):
            return f"matched {m[0]!r} at offset {m.start()}\n{clip(text[:m.end() + 400], 1500)}"
        if not running:
            return "\n".join(["the run ended before a match", outcome(d), *problems(text, PROBLEMS), f"console tail:\n{text[-1500:]}"])
        if len(text) != size:
            size, changed = len(text), time.time()
        elif time.time() - changed > 3 and "Kernel panic - not syncing" in text[from_offset:]:  # it has printed its last line
            return "\n".join(["KERNEL PANIC before a match", *problems(text, PROBLEMS), f"console tail:\n{text[-1500:]}"])
        if time.time() > end:
            return f"timeout, still running; console is {len(text)} characters long. Tail:\n{text[-1500:]}"
        time.sleep(0.5)


@tool
def console_read(run_id: str, offset: int = -4000, limit: int = 8000) -> str:
    """Read the guest's serial console. A negative offset counts from the end."""
    text = console_text(run_dir(run_id))
    start = max(0, len(text) + offset) if offset < 0 else offset
    part = text[start:start + limit]
    return f"[characters {start}-{start + len(part)} of {len(text)}]\n{part}"


def shell_is_starting(text):
    """True between the end of a disk's `run` commands and the first prompt. That prompt must not pass for a command's end."""
    return text.rstrip().rsplit("\n", 1)[-1].startswith("GEM5MCP_RUN_DONE")


@tool
def console_send(run_id: str, text: str, wait: float = 20, enter: bool = True) -> str:
    """Type into the guest's serial console and return what it prints. Needs a guest that reached a shell.
    Also names crashes and kernel errors that appear while the command runs.

    wait: give up after this many seconds (max 120); it returns earlier, as soon as the shell prompt is back.
    """
    d = run_dir(run_id)
    if not state(run_id).get("running"):
        raise ValueError("the run has ended")
    end = time.time() + 60
    while not (d / "console.sock").exists():  # gem5 is still starting
        if time.time() > end or not state(run_id).get("running"):
            raise ValueError("gem5 never opened its console\n" + outcome(d))
        time.sleep(0.2)
    while shell_is_starting(console_text(d)) and time.time() < end and state(run_id).get("running"):
        time.sleep(0.2)
    before = len(console_text(d))
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        s.connect(str(d / "console.sock"))
        s.sendall((text + ("\n" if enter else "")).encode())
        end = time.time() + min(wait, 120)
        while time.time() < end:
            time.sleep(0.2)
            if re.search(r"\n[^\n]*[#$] (\x1b\[6n)?$", console_text(d)[before + len(text):]):
                break  # the shell prompt is back, so the command has finished
    text = console_text(d)[before:]
    if found := problems(text, PROBLEMS):  # kernel messages arrive on the same console
        text += "\n\nproblems found:\n" + "\n".join(found)
    if not text and gem5_is_stopped(run_id):
        return "gem5 itself has stopped at a breakpoint, so the guest stands still: look with gdb(target='gem5', commands=['bt 8']), then ['continue'] or ['detach']"
    return text or "(no output yet; the simulated CPU may be slow, use console_read or wait_for)"


# ---------------------------------------------------------------- GDB


class Gdb:
    """One GDB process, kept open between calls so breakpoints survive."""

    def __init__(self, run_id, kernel, program="gdb-multiarch"):
        self.run_id = run_id
        self.pid_file = RUNS / run_id / f"{program}.pid"
        self.proc = subprocess.Popen(
            ["docker", "exec", "-i", container(run_id), "sh", "-c", f'echo $$ > "$0"; exec {program} -q -nx --interpreter=mi2 "$@"',
             str(self.pid_file), *([kernel] if kernel else [])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        self.lines = queue.Queue()
        self.lock = threading.Lock()
        self.running = False
        self.count = 0
        threading.Thread(target=self._pump, daemon=True).start()
        for c in ("set pagination off", "set confirm off", "set width 0", "set remotetimeout 60", "set architecture i386:x86-64" if kernel and program == "gdb-multiarch" and is_x86(RUNS / run_id / "board.py") else "show version"):
            self.command(c)

    def _pump(self):
        for line in self.proc.stdout:
            self.lines.put(line.rstrip("\n"))
        self.lines.put(None)

    @staticmethod
    def _text(line):
        try:
            return json.loads(line[1:])  # MI C-strings are close enough to JSON strings
        except ValueError:
            return line[2:-1].encode().decode("unicode_escape", "replace")

    def _collect(self, timeout, token=None):
        """Read until the answer to `token` has arrived and the guest is stopped."""
        out, end = [], time.time() + timeout
        while token or self.running:
            try:
                line = self.lines.get(timeout=max(0.01, end - time.time()))
            except queue.Empty:
                return "".join(out) + ("[the guest is still running; use interrupt to stop it]" if self.running else "[GDB gave no answer in time]")
            if line is None:
                raise RuntimeError("GDB ended (the simulation probably finished)\n" + "".join(out))
            if line[:1] in "~@":
                out.append(self._text(line))
            elif line.startswith("*running"):
                self.running = True
            elif line.startswith("*stopped"):
                self.running = False
            elif token and line.startswith(token + "^"):
                result = line[len(token) + 1:]
                token = None
                if result.startswith("running"):
                    self.running = True
                elif result.startswith("error"):
                    m = re.search(r'msg="(.*?)"(,code|$)', result)
                    out.append("error: " + (m[1].replace('\\"', '"').replace("\\n", "\n") if m else result) + "\n")
        return "".join(out)

    def catch_up(self):
        """Take in the events that arrived since the last call, such as a breakpoint."""
        while not self.lines.empty():
            line = self.lines.get_nowait()
            if line and line.startswith("*stopped"):
                self.running = False

    def command(self, text, timeout=30):
        with self.lock:
            self.catch_up()
            if text == "interrupt":
                if not self.running:
                    return "already stopped"
                # GDB does not read commands while the guest runs, and docker exec does not pass signals on.
                sh(["docker", "exec", container(self.run_id), "kill", "-INT", read(self.pid_file).strip()])
                return self._collect(timeout)
            if self.running:
                return "the guest is running; send 'interrupt' first"
            self.count += 1
            # The number comes back with the answer, so a late line can never be taken for another command's.
            self.proc.stdin.write(f"{self.count}-interpreter-exec console {json.dumps(text)}\n")
            self.proc.stdin.flush()
            return self._collect(timeout, str(self.count))

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()


gdbs: dict[str, Gdb] = {}
gem5_gdbs: dict[str, Gdb] = {}  # sessions on the gem5 program itself


def close_gdb(run_id, sessions=gdbs):
    if g := sessions.pop(run_id, None):
        g.close()


def gem5_is_stopped(run_id):
    g = gem5_gdbs.get(run_id)
    if not g or g.proc.poll() is not None:
        return False
    with g.lock:
        g.catch_up()
    return not g.running


def open_gem5_gdb(run_id):
    """GDB on the gem5 program. launch.py allows the attach."""
    if run_id in gem5_gdbs and gem5_gdbs[run_id].proc.poll() is None:
        return gem5_gdbs[run_id]
    d = run_dir(run_id)
    if not state(run_id).get("running"):
        raise ValueError("the run has ended; GDB needs a live gem5. If gem5 crashed, its own backtrace is in search_log(file='stderr', tail=60)")
    isa = json.loads((d / "meta.json").read_text())["isa"]
    g = Gdb(run_id, str(gem5_binary(isa)), "gdb")
    # gem5 uses these signals all the time: for control_run, KVM and its consoles.
    g.command("handle SIGCONT SIGALRM SIGIO SIGUSR1 SIGRTMIN nostop noprint pass")
    out = g.command("attach 1", timeout=180)  # reading gem5's symbols takes a while
    if "error:" in out:
        g.close()
        raise RuntimeError(out)
    g.command("show version", timeout=180)  # "attach" answers before GDB has read every symbol
    gem5_gdbs[run_id] = g
    return g


def on_kvm(d):
    """True while the guest of this run or check folder uses the KVM CPU."""
    return "KvmCPU" in read(d / "config.json") and "switching CPU model" not in read(d / "simout.txt")


def open_gdb(run_id):
    if gem5_is_stopped(run_id):
        raise ValueError("gem5 itself is stopped in GDB, so the guest cannot answer; first gdb(target='gem5', commands=['continue']) or ['detach']")
    if run_id in gdbs and gdbs[run_id].proc.poll() is None:
        return gdbs[run_id]
    d = run_dir(run_id)
    if not state(run_id).get("running"):
        raise ValueError("the run has ended; GDB needs a live simulation")
    if config_json(d).get("sim_quantum"):  # launch.py clears this for boards with one KVM core
        raise ValueError("GDB would crash gem5 on a board with several KVM cores; use cores=1, or cpu='atomic'")
    end = time.time() + 60
    while not (d / "gdb.sock").exists():
        if time.time() > end or not state(run_id).get("running"):
            raise ValueError("gem5 never opened its GDB socket\n" + outcome(d))
        time.sleep(0.2)
    # A session that was closed while the guest ran leaves its GDB behind, and gem5 accepts only one.
    # Interrupt it so that it leaves properly: gem5 hangs forever if a GDB is killed (try_getbyte in remote_gdb.cc).
    sh(["docker", "exec", container(run_id), "sh", "-c",
        'for p in /proc/[0-9]*; do [ "$(cat $p/comm 2>/dev/null)" = gdb-multiarch ] && kill -INT ${p#/proc/} && '
        'timeout 10 sh -c "while [ -e $p ]; do sleep 0.1; done"; done; true'])
    g = Gdb(run_id, find_workload(d).get("object_file"))
    out = g.command(f"target remote {d}/gdb.sock", timeout=90)
    if "error:" in out:
        g.close()
        raise RuntimeError(out)
    gdbs[run_id] = g
    return g


def leave_gdb(run_id, sessions=gdbs):
    if g := sessions.get(run_id):
        if g.running:
            g.command("interrupt")
        g.command("delete")
        g.command("detach")
        close_gdb(run_id, sessions)


@tool
def gdb(run_id: str, commands: list[str], timeout: int = 60, target: str = "guest") -> str:
    """Run GDB commands on the simulated CPU. The session, breakpoints included, stays open between calls.

    Attaching pauses the guest. Examples: ['info registers'], ['hbreak start_kernel', 'continue', 'bt'],
    ['x/8i $rip']. Send ['interrupt'] if a continue timed out, and ['detach'] to let the guest run on.
    In a kernel, a breakpoint on a function name stops at its very first instruction.
    Before an x86 kernel turns on its own page tables it runs at physical addresses: symbol address - 0xffffffff80000000.
    target: 'guest' is the simulated machine; 'gem5' is the gem5 program itself, with its C++ source lines (see guide 'debug/gem5').
    """
    if target not in ("guest", "gem5"):
        raise ValueError("target is 'guest' or 'gem5'")
    if target == "gem5":
        return gem5_gdb(run_id, commands, timeout)
    g = open_gdb(run_id)
    out = []
    if on_kvm(run_dir(run_id)) and any(re.match(r"\s*(t?h?b(r|re|rea|reak)?|thbreak|r?watch|awatch|until|advance|si|stepi|ni|nexti)\b", c) for c in commands):
        out.append("WARNING: the guest is on the KVM CPU, where breakpoints never hit and stepping does not work. "
                   "Use control_run(checkpoint) and start_run(restore=...) on a cpu='atomic' board, or switch_cpu.")
    for c in commands:
        if find_workload(run_dir(run_id)).get("object_file"):
            # GDB steps over a function's first instructions by reading them, but early in boot the kernel's
            # addresses are not mapped yet, so it would place the breakpoint wrongly. "*name" is exact.
            c = re.sub(r"^\s*(t?h?b(?:r|re|rea|reak)?)\s+([A-Za-z_]\w*)\s*$", r"\1 *\2", c)
        if c.strip() in ("detach", "quit"):
            leave_gdb(run_id)
            out.append(f"(gdb) {c}\ndetached, the guest is running")
            break
        try:
            out.append(f"(gdb) {c}\n{g.command(c.strip(), min(timeout, 600))}")
            if g.running:
                break  # nothing after this can run until the guest stops
        except (RuntimeError, OSError) as e:
            close_gdb(run_id)
            out.append(f"(gdb) {c}\n{e}\n{outcome(run_dir(run_id))}")
            break
    return clip("\n".join(out))


def gem5_gdb(run_id, commands, timeout):
    g, out = open_gem5_gdb(run_id), []
    for c in commands:
        if c.strip() in ("detach", "quit"):
            leave_gdb(run_id, gem5_gdbs)
            out.append(f"(gdb) {c}\ndetached, gem5 is running")
            break
        if re.match(r"\s*(k|kill|r|run|start)\b", c):
            raise ValueError("that would end the simulation; use stop_run and start_run")
        try:
            out.append(f"(gdb) {c}\n{g.command(c.strip(), min(timeout, 600))}")
            if g.running:
                break
        except (RuntimeError, OSError) as e:
            close_gdb(run_id, gem5_gdbs)
            out.append(f"(gdb) {c}\n{e}\n{outcome(run_dir(run_id))}")
            break
    return clip("\n".join(out))


TASK_STATES = {0: "running", 1: "sleeping", 2: "waiting for a device or lock", 4: "stopped", 8: "traced", 0x402: "idle"}
TASK_SPAN = 12288  # enough to hold the name; the saved stack pointer is behind it


def task_list(memory, init_task):
    """The kernel's processes, from its memory. The places of the fields differ between kernels, so they are found by what
    is known about the first tasks: swapper is 0, the first program is 1 and kthreadd is 2, in a ring."""
    def u64(raw, at):
        return struct.unpack_from("<Q", raw, at)[0]

    def name(raw):
        return raw[comm:comm + 16].split(b"\0")[0].decode(errors="replace")

    fail = ValueError("could not find the kernel's process list: the kernel has not started its first program yet, or its layout is unknown")
    first = memory(init_task, TASK_SPAN)
    comm = first.find(b"swapper")
    if comm < 0:
        raise fail
    span = comm + 16
    for ring in range(0, comm, 8):
        second = u64(first, ring) - ring
        if second >> 63 == 0 or second == init_task or u64(first, ring + 8) >> 63 == 0:
            continue
        try:
            one = memory(second, span)
            third = u64(one, ring) - ring
            two = memory(third, span) if third >> 63 else b""
        except (ValueError, struct.error):
            continue  # not a pointer to a task
        if len(two) == span and name(two) == "kthreadd" and u64(two, ring + 8) == second + ring:
            break
    else:
        raise fail
    known = (first, one, two)
    pid = next((o for o in range(0, comm, 4) if [struct.unpack_from("<II", t, o) for t in known] == [(0, 0), (1, 1), (2, 2)]), None)  # pid and tgid
    stack = next((o for o in range(8, 256, 8) if all(u64(t, o) >> 63 and not u64(t, o) & 0xFFF for t in known)), None)
    if pid is None or stack is None:
        raise fail
    tasks, at = [], init_task
    while len(tasks) < 2000:
        raw = memory(at, span)
        code, flags = struct.unpack_from("<I", raw, stack - 8)[0], struct.unpack_from("<I", raw, stack + 12)[0]
        tasks.append({"at": at, "pid": struct.unpack_from("<I", raw, pid)[0], "name": name(raw), "stack": u64(raw, stack),
                      "state": TASK_STATES.get(code, f"state {code:#x}"), "kernel": bool(flags & 0x200000)})
        at = u64(raw, ring) - ring
        if at == init_task:
            break
    return tasks


SCHEDULER = r"(__)?(schedule|switch_to|io_schedule|cond_resched|preempt_|ret_from_fork|kthread$)"  # these never say what a task waits for


def called(address, before):
    """What the x86 call instruction in front of a return address calls: an address, 0 for a call through a pointer, None if it is no call."""
    if before[3] == 0xE8:
        return address + struct.unpack_from("<i", before, 4)[0]
    # call *%reg (ff d0), with a prefix (41 ff d0), call *disp8(%reg) and call *disp32(%reg or %rip)
    return 0 if any(before[i] == 0xFF and before[i + 1] >> 3 & 7 == 2 for i in (1, 2, 5, 6)) else None


def unsigned(address, kernel_address):
    """An ARM return address without its signature (pointer authentication), which fills the upper bits. Bit 55 still tells kernel from user."""
    low = (1 << 39) - 1
    return kernel_address & ~low | address & low if address >> 55 & 1 else address


def real_calls(stack):
    """Indexes of the entries that form one chain of calls. A stack also holds return addresses left over from earlier calls. Each real
    entry calls the function of the entry before it, so the best linked chain wins. Jumps between functions can break one link."""
    best = []
    for j, (_, target) in enumerate(stack):
        options = [(0 if j == 0 else -99, [j])]
        for i in range(j):
            score, chain = best[i]
            options.append((score + (4 if target == stack[i][0] else -1 if target is None else -6), [*chain, j]))
        best.append(max(options, key=lambda o: o[0]))
    return max(best, key=lambda o: o[0])[1] if best else []


@tool
def os_tasks(run_id: str, pid: int = -1) -> str:
    """List the processes of a simulated Linux, their state, and the kernel function each one waits in. Reads the kernel's memory, so it
    works when the console hangs. The guest pauses for a moment and then goes on.

    pid: show one process with its kernel call stack, newest call first. On x86 it is worked out without debug information, so a wrong entry is possible.
    """
    had = run_id in gdbs
    g = open_gdb(run_id)
    dump, names, x86 = run_dir(run_id) / "tasks.bin", {}, is_x86(run_dir(run_id) / "board.py")

    def memory(address, size):
        out = g.command(f"dump binary memory {dump} {address:#x} {address + size:#x}")
        if "error" in out:
            raise ValueError(out.strip())
        return dump.read_bytes()

    def function(address):
        if address not in names:
            m = re.match(r"(\S+)( \+ \d+)? in section (\.\S*text|\.text\S*)", g.command(f"info symbol {address:#x}"))
            names[address] = (m[1], bool(m[2])) if m else ("", False)
        return names[address]

    def calls(task):
        """Functions on a sleeping task's kernel stack, newest first."""
        raw = memory(task["at"] + saved, 8)
        sp = struct.unpack("<Q", raw)[0]
        if not task["stack"] <= sp < task["stack"] + 0x4000:
            return []
        if not x86:  # ARM kernels keep a chain of (next, return address) records, so nothing has to be worked out
            names = []
            while task["stack"] <= sp < task["stack"] + 0x4000 and len(names) < 60:
                following, back = struct.unpack("<2Q", memory(sp, 16))
                names.append(function(unsigned(back, init_task))[0])
                if following <= sp:
                    break
                sp = following
            return [n for n in names if n]
        words = struct.unpack(f"<{(task['stack'] + 0x4000 - sp) // 8}Q", memory(sp, (task["stack"] + 0x4000 - sp) // 8 * 8))
        stack = []
        for w in words:
            if abs(w - init_task) < 1 << 26 and function(w)[1]:  # inside a function, and not at its first byte
                target = called(w, memory(w - 8, 8))
                if target is not None:
                    name = function(target)[0] if target else ""
                    stack.append((function(w)[0], None if not name or "indirect_thunk" in name else name))
        names = [stack[i][0] for i in real_calls(stack[:80])]
        first = next((i for i, n in enumerate(names) if re.match(r"entry_|ret_from_fork", n)), len(names))
        return names[:first + 1]  # what is behind the way into the kernel is older

    try:
        if g.running:
            raise ValueError("the guest is running under GDB; send gdb(['interrupt']) first")
        m = re.search(r"0x([0-9a-f]+)", g.command("info address init_task"))
        if not m:
            raise ValueError("this kernel has no name for its first process (the default RISC-V kernel names functions only), so its processes cannot be listed")
        init_task = int(m[1], 16)
        enter_kernel(run_id, g, had)
        tasks = task_list(memory, init_task)
        # Where the scheduler saves the stack pointer of a task: the first place that points into the task's own stack in all of these.
        asleep = [(t["stack"], memory(t["at"], TASK_SPAN)) for t in tasks[1:] if t["state"] != "running"][:8]
        saved = next((o for o in range(0, TASK_SPAN, 8) if asleep and all(
            stack < struct.unpack_from("<Q", raw, o)[0] < stack + 0x4000 for stack, raw in asleep)), None)
        if pid >= 0:
            tasks = [t for t in tasks if t["pid"] == pid]
            if not tasks:
                raise ValueError(f"no process {pid}")
        rows = []
        for t in tasks:
            stack = calls(t) if saved and t["state"] != "running" else []
            waits = next((f for f in stack if not re.match(SCHEDULER, f)), "")
            rows.append(f"{t['pid']:>5}  {'[' + t['name'] + ']' if t['kernel'] else t['name']:<20} {t['state']}" + (f", in {waits}" if waits else ""))
            if pid >= 0:
                rows += [f"         {f}" for f in stack] or ["         (it is running, so its stack is in the CPU: see boot_report or gdb(['bt']))"]
    finally:
        if not had:
            leave_gdb(run_id)
    stuck = [r.split()[0] for r in rows if "waiting for a device" in r]
    note = f"\nwaiting for a device or lock: {', '.join(stuck)}. Call this again: the same process in the same function means it is stuck." if stuck and pid < 0 else ""
    return clip("  pid  name ([kernel thread])  state\n" + "\n".join(rows) + note)


HIGH = 0xFFFFFFFF80000000  # Linux x86-64 __START_KERNEL_map


def where(run_id):
    """Each CPU's current function. Attaches GDB briefly unless a session is already open."""
    had = run_id in gdbs
    g = open_gdb(run_id)
    try:
        if g.running:
            return "the guest is running under GDB; interrupt it first"
        rows = []
        x86 = is_x86(run_dir(run_id) / "board.py")
        for t in re.findall(r"^\*?\s+(\d+)\s+", g.command("info threads"), re.M) or ["1"]:
            g.command(f"thread {t}")
            m = re.search(r"= 0x([0-9a-f]+)", g.command("p/x (long)$pc"))
            if not m:
                rows.append(f"cpu {int(t) - 1}: could not read the program counter")
                continue
            rip = int(m[1], 16)
            if not x86:
                sym = g.command(f"info symbol {rip:#x}").strip().removesuffix(" in section .text")
                rows.append(f"cpu {int(t) - 1}: pc={rip:#x} {sym}" + ("" if rip >> 63 else " [a user program, or code that runs before the kernel's page tables]"))
                if rip >> 63 and not sym.startswith("No symbol"):
                    rows += itertools.takewhile(lambda ln: "?? ()" not in ln, g.command("bt 8").rstrip().splitlines())
                continue
            ring = re.search(r"= 0x([0-9a-f]+)", g.command("p/x $cs"))
            if ring and int(ring[1], 16) & 3 == 3:
                rows.append(f"cpu {int(t) - 1}: rip={rip:#x} [a user program is running]")
                continue
            early = rip < 0x40000000
            sym = g.command(f"info symbol {rip + HIGH if early else rip:#x}").strip()
            rows.append(f"cpu {int(t) - 1}: rip={rip:#x} {sym.removesuffix(' in section .text')}" + (" [physical address: before the kernel's own page tables]" if early else ""))
            if rip >= HIGH and not sym.startswith("No symbol"):
                rows += itertools.takewhile(lambda ln: "?? ()" not in ln, g.command("bt 8").rstrip().splitlines())  # the rest are guesses
        return "\n".join(rows)
    finally:
        if not had:
            leave_gdb(run_id)


def enter_kernel(run_id, g, had):
    """While a user program runs, the kernel's memory can be hidden (always on ARM). Then go on to the next timer tick, which is in the kernel."""
    if g.running or "Cannot access" not in g.command("x/1gx &init_task"):
        return
    m = re.search(r"= 0x([0-9a-f]+)", g.command("p/x $cs" if is_x86(run_dir(run_id) / "board.py") else "p/x $cpsr"))
    user = m and (int(m[1], 16) & 3 == 3 if is_x86(run_dir(run_id) / "board.py") else int(m[1], 16) & 0xF == 0)
    if not user:
        return
    if had or on_kvm(run_dir(run_id)):
        raise ValueError("a user program is running at this moment, and the kernel's memory is hidden from it. Let the guest go on a little and call this again")
    g.command("thbreak *update_process_times")
    g.command("continue", timeout=30)
    if g.running:
        g.command("interrupt")
        g.command("delete")
        raise ValueError("a user program is running and the kernel's memory is hidden from it; no timer tick came in 30 seconds. Call this again")


@tool
def kernel_log(run_id: str) -> str:
    """Read the kernel's message buffer straight from guest memory. Works even when the serial console shows nothing."""
    had = run_id in gdbs
    g = open_gdb(run_id)
    dump = run_dir(run_id) / "log_buf.bin"

    def number(expression):
        m = re.search(r"= (?:\(.*?\) )?(\d+)", g.command(f"p/u {expression}"))
        if not m:
            raise ValueError("could not read the kernel log: the kernel may have no symbols, or only those of functions (the default RISC-V kernel), or its page tables are not up yet "
                             "(see where in boot_report)")
        return int(m[1])

    def memory(address, size):
        if not 0 < size <= 1 << 27:
            raise ValueError(f"the log size looks wrong ({size}); the kernel has not set itself up yet")
        out = g.command(f"dump binary memory {dump} {address:#x} {address + size:#x}", timeout=60)
        if "error" in out:
            raise ValueError(out)
        return dump.read_bytes()

    try:
        enter_kernel(run_id, g, had)
        if "No symbol" in g.command("info address prb"):  # before Linux 5.10
            text = printable(memory(number("*(unsigned long*)&log_buf"), number("*(unsigned int*)&log_buf_len")))
        else:
            count_bits, descs, infos, _, _, size_bits, data = struct.unpack("<I4xQQQQI4xQ", memory(number("*(unsigned long*)&prb"), 56))
            text = ring_text(memory(descs, 24 << count_bits), memory(infos, 88 << count_bits), memory(data, 1 << size_bits))
    finally:
        if not had:
            leave_gdb(run_id)
    if not text:
        return "the kernel message buffer is still empty"
    (run_dir(run_id) / "kernel.log").write_text(text)
    note = "[the start is cut here; the whole log: search_log(file='kernel')]\n" if len(text) > MAX_TEXT else ""
    return note + clip(text)


def ring_text(descs, infos, data):
    """The printk ring buffer of Linux 5.10 and later, as dmesg shows it."""
    lines = []
    for i in range(len(descs) // 24):
        state_var, begin, following = struct.unpack_from("<3Q", descs, 24 * i)
        seq, ns, size = struct.unpack_from("<QQH", infos, 88 * i)
        if state_var >> 62 in (1, 2) and not begin & 1:  # committed or finalized, and it has text
            at = begin % len(data)
            if begin // len(data) != following // len(data) and following % len(data):
                at = 0  # a message that does not fit at the end is stored at the start
            text = data[at + 8:at + 8 + size].decode(errors="replace")
            stamp = f"[{ns // 10**9:5}.{ns // 1000 % 10**6:06}] "
            lines.append((seq, "\n".join(stamp + line for line in text.split("\n"))))
    return "\n".join(text for _, text in sorted(lines))


def printable(raw):
    """Text from a printk buffer. Old kernels keep binary record headers between messages."""
    return "\n".join(m.decode() for m in re.findall(rb"[\x20-\x7e\t]{6,}", raw))


# ---------------------------------------------------------------- boot diagnosis

# In boot order; the last one seen is how far the boot got.
STAGES = [
    (r"Linux version", "kernel started, early console works"),
    (r"Command line:", "kernel read its command line"),
    (r"e820: BIOS-provided|BIOS-provided physical RAM map", "memory map received"),
    (r"Memory: \d+K/", "memory allocator ready"),
    (r"Calibrating delay|tsc: ", "timer calibration"),
    (r"smp: Brought up|Brought up \d+ node", "all CPUs online"),
    (r"Serial: 8250|ttyS0 at I/O", "serial driver loaded"),
    (r"hda: |sd \d|\[sda\]|\[vda\]|ata\d|ide\d at", "disk controller found"),
    (r"VFS: Mounted root|EXT4-fs \(.*mounted", "root filesystem mounted"),
    (r"Run /\S+ as init|Freeing unused kernel", "starting init"),
    (r"GEM5MCP_USERSPACE_READY|login:|systemd\[1\]|Welcome to", "user space running"),
    (r"GEM5MCP_RUN_DONE", "startup script finished"),
]
PROBLEMS = [
    (r"Unable to mount root fs|Cannot open root device|unknown-block", "The kernel cannot find or read its root disk. Check root= (make_disk images: /dev/hda, partitioned images: /dev/hda1; kernels from about 5.10 on name it /dev/sda; arm and riscv: /dev/vda). The kernel often lists the disks it found just above this line. Also check that the kernel has the disk and filesystem drivers built in."),
    (r"No working init found|Requested init .* failed|not syncing: Attempted to kill init", "The disk mounted, but init is missing or crashed. Check /sbin/init and that programs are static files for this architecture."),
    (r"Out of memory|not syncing: .*memory", "The guest ran out of memory. Give the board more memory."),
    (r"BUG: unable to handle|general protection fault|Oops:|divide error|invalid opcode", "Kernel crash (oops). The RIP and Call Trace lines name the function; set a breakpoint on it with gdb()."),
    (r"soft lockup|hard LOCKUP|rcu.*stall", "A CPU stopped making progress. boot_report shows where each CPU is; compare two reports."),
    (r"Kernel panic", "Kernel panic. The message after 'not syncing' is the reason."),
    (r"Segmentation fault|segfault at|unhandled signal", "A program in the guest crashed on a bad memory access. Run it alone with compile_guest and create_board(program=...), or debug it with gdb()."),
    (r"Illegal instruction|SIGILL|trap invalid opcode", "A program used an instruction this CPU model lacks. Rebuild it without -march=native or AVX."),
]
GEM5_PROBLEMS = [
    (r"unconnected|is not connected", "A port has nothing attached. Use board_map(ports=True)."),
    (r"Can't find a proper KVM|/dev/kvm|KVM: ", "KVM problem. Check /dev/kvm access or use cpu='atomic'."),
    (r"Unrecognized/invalid instruction|unimplemented|Unknown instruction", "gem5 does not implement an instruction the guest used."),
    (r"[Tt]riple fault|Tried to .* unmapped address|page table fault", "The guest touched memory that is not there. Check the memory size and the kernel's load address."),
]


def boot_steps(console):
    """Each step the boot reached, with the kernel's time stamp."""
    out = []
    for rx, label in STAGES:
        if m := re.search(rf"^(?:\[ *([\d.]+)\])?.*(?:{rx})", console, re.M):
            out.append((m.start(), f"  ok {m[1] + ' s' if m[1] else '':>12}  {label}"))
    return [line for _, line in sorted(out)]


def odd_lines(console):
    """Kernel messages that mention trouble. Many are harmless, so they are shown and not judged."""
    lines = re.findall(r"^\[ *[\d.]+\] .*\b(?:error|fail(?:ed|ure)?|warning|cannot|unable|timed out|BUG)\b.*$", console, re.M | re.I)
    return [ln.strip()[:200] for ln in lines]


def boot_stage(console):
    reached = [label for rx, label in STAGES if re.search(rx, console)]
    return reached[-1] if reached else None


def problems(text, table):
    out = []
    for rx, advice in table:
        if m := re.search(rf"^.*(?:{rx}).*$", text, re.M):
            out.append(f"- {m[0].strip()[:300]}\n  -> {advice}")
    return out


def gem5_errors(d):
    """gem5's error output without its warnings, which are normal in a healthy boot."""
    lines = (read(d / "simerr.txt") + read(d / "docker.log")).splitlines()
    return "\n".join(ln for ln in lines if not re.search(r"\b(warn|info|hack):", ln))


def outcome(d):
    err, out = read(d / "simerr.txt"), read(d / "simout.txt")
    lines = [ln for ln in out.splitlines() if ln.startswith("GEM5MCP: exit event")][-1:]
    bad = [i for i, ln in enumerate(err.splitlines()) if re.search(r"(panic|fatal)(:| condition)|Error|Traceback|fault!", ln)]
    if bad:
        lines += err.splitlines()[bad[0]:bad[0] + 15]
    lines += read(d / "docker.log").splitlines()[-5:]
    return "gem5: " + ("\n".join(lines) or "no exit message")


@tool
def boot_report(run_id: str, sample_cpu: bool = True) -> str:
    """Check a boot, and the first tool to use when one fails, hangs or crashes.

    Says if the boot was correct, how far the boot got, what went wrong, why gem5 stopped, and (for a live run) which function each CPU is in.
    """
    d = run_dir(run_id)
    s = state(run_id)
    text = console_text(d)
    dmesg = "\n".join(read(p) for p in d.glob("*.dmesg"))
    out = [f"state: {'RUNNING' if s.get('running') else 'ended, exit ' + str(s['exit_code'])}",
           f"restored from {s['restored']}: the console below starts there" if s.get("restored") else
           f"boot reached: {boot_stage(text + dmesg) or 'nothing printed yet'}"]
    if not s.get("running"):
        out.append(outcome(d))
    found = problems(text + "\n" + dmesg, PROBLEMS) + problems(gem5_errors(d), GEM5_PROBLEMS)
    booted = re.search(r"GEM5MCP_USERSPACE_READY|login:|systemd\[1\]|Welcome to", text)
    if booted and not s.get("restored"):
        out.append("verdict: " + ("the OS is up, but see the problems below" if found else "the boot is correct: every step to user space was reached and no known problem was found"))
        out += boot_steps(text + dmesg)
    if found:
        out.append("problems found:\n" + "\n".join(found))
    if odd := odd_lines(text + "\n" + dmesg):
        out.append(f"kernel messages worth a look ({len(odd)}, often harmless):\n" + "\n".join("  " + ln for ln in odd[:8]))
    if saved := checkpoints(d):
        out.append(f"checkpoint: {saved[-1].name}; continue from it with start_run(restore='{run_id}')")
    w = find_workload(d)
    if w:
        out.append(f"kernel: {w['object_file']}\ncommand line: {w.get('command_line')}")
        if not text and not s.get("restored"):
            out += ["note: " + n for n in lint_boot(w.get("command_line", ""), w["object_file"], True)]
    if s.get("running") and sample_cpu:
        try:
            if run_id not in gdbs:
                out.append(f"simulated time: {control(run_id, 'status')['tick'] / 1e12:.6f} s")
            out.append("CPUs are at:\n" + where(run_id))
        except (ValueError, RuntimeError, TimeoutError) as e:
            out.append(f"could not sample the CPU: {e}")
    if not text and s.get("running") and not s.get("restored"):
        out.append("next: the console is empty; try kernel_log, or start again with wait_for_gdb=True and step from the first instruction")
    out.append("console tail:\n" + (text[-1800:] or dmesg[-1800:] or "(empty)"))
    return clip("\n".join(out))


# ---------------------------------------------------------------- tracing and statistics


@tool
def debug_flags_list(search: str = "") -> str:
    """List gem5 trace flags whose name or description matches. Useful: Exec, Faults, PageTableWalker, LocalApic, Fetch, Cache."""
    code, out = sh(docker_run([gem5_binary(), "--debug-help"], "--rm"), timeout=60)
    return clip("\n".join(ln for ln in out.splitlines() if search.lower() in ln.lower()), 6000) or "nothing matched"


@tool
def trace(run_id: str, flags: list[str], seconds: float = 0) -> str:
    """Switch gem5 tracing on or off in a running simulation, with no restart. Output goes to trace.log.

    flags: e.g. ['Exec', 'Faults']; a leading '-' switches one off. seconds: switch them off again after this long
    (recommended; Exec writes many MB per second). The KVM CPU does not produce instruction traces.
    """
    r = control(run_id, "trace", flags=flags)
    if seconds:
        time.sleep(min(seconds, 60))
        r = control(run_id, "trace", flags=["-" + f for f in flags if not f.startswith("-")])
    size = (run_dir(run_id) / "trace.log").stat().st_size
    return f"flags {flags} applied, tick {r['tick']}, trace.log is {size / 1e6:.1f} MB; read it with search_log"


@tool
def search_log(run_id: str, pattern: str = "", file: str = "trace", tail: int = 0, limit: int = 60, context: int = 0) -> str:
    """Search or tail one of a run's files with a regular expression.

    file: trace, console, kernel (saved by kernel_log), stdout, stderr, dmesg, stats, config, or board.
    tail: show the last N lines instead (then only matching ones, if a pattern is given).
    """
    d = run_dir(run_id)
    names = {"trace": "trace.log", "stdout": "simout.txt", "stderr": "simerr.txt", "stats": "stats.txt", "config": "config.ini", "board": "board.py", "kernel": "kernel.log"}
    if file == "console":
        path = console_file(d)
    elif file == "dmesg":
        path = next(d.glob("*.dmesg"), None)
    elif file in names:
        path = d / names[file]
    else:
        raise ValueError(f"file must be one of {[*names, 'console', 'dmesg']}")
    if not path or not path.exists():
        return f"this run has no {file} file yet"
    limit = max(1, min(limit, 500))
    if tail:
        cmd = ["tail", "-n", str(min(tail, 1_000_000)), str(path)]
        out = subprocess.run(cmd, capture_output=True, timeout=60).stdout.decode(errors="replace").splitlines()
        if pattern:
            out = [ln for ln in out if re.search(pattern, ln)]
        return clip("\n".join(out[-limit:]) or "no matches")
    if not pattern:
        raise ValueError("give a pattern, or tail=N")
    p = subprocess.run(["grep", "-anE", "-m", str(limit), "-C", str(max(0, min(context, 20))), "-e", pattern, str(path)],
                       capture_output=True, timeout=120)
    if p.returncode > 1:
        raise ValueError(p.stderr.decode(errors="replace"))
    return clip(p.stdout.decode(errors="replace") or "no matches")


PIPE_STAGES = ("fetch", "decode", "rename", "dispatch", "issue", "complete", "retire")


def pipeline_rows(lines):
    """(address, disassembly, tick of each stage; 0 if it never got there) from O3PipeView lines."""
    rows, now = [], None
    for line in lines:  # printed when an instruction leaves the pipeline
        part = line.rstrip("\n").split(":")
        if part[1] == "fetch":
            now = [part[3], ":".join(part[6:]).strip(), {"fetch": int(part[2])}, int(part[5])]
        elif now:
            now[2][part[1]] = int(part[2])
            if part[1] == "retire":
                rows.append(now)
                now = None
    return sorted(rows, key=lambda row: row[3])  # in fetch order


@tool
def pipeline(run_id: str, pattern: str = "", limit: int = 40) -> str:
    """Show how instructions moved through an out-of-order CPU, and save the trace for the Konata viewer.

    Needs cpu='o3' and the O3PipeView flag: start_run(debug_flags=['O3PipeView'], debug_start=..., debug_end=...), or on a
    live run trace(['O3PipeView'], seconds=0.2). pattern: only instructions whose address or text matches.
    Each number is the cycles since the instruction was fetched. '-' means it never got there: it was squashed.
    """
    d = run_dir(run_id)
    if not (d / "trace.log").exists():
        return "this run has no trace yet"
    out = d / "konata.log"
    with open(d / "trace.log", errors="replace") as src, open(out, "w") as dst:
        dst.writelines(ln for ln in src if ln.startswith("O3PipeView:"))
    with open(out) as f:
        rows = pipeline_rows(f)
    if not rows:
        return "the trace has no O3PipeView lines; use an o3 CPU and the O3PipeView flag"
    clocks = [o["clk_domain"] for p, o in objects(config_json(d)) if "O3CPU" in o["type"]]
    period = next((o["clock"][0] for p, o in objects(config_json(d)) if clocks and p == clocks[0]), 1000)
    squashed = sum(not r[2]["retire"] for r in rows)
    text = [f"{len(rows)} instructions, {squashed} of them squashed. One cycle is {period} ticks.",
            f"Konata: open https://shioyadan.github.io/Konata/ and drop this file on it (it stays on your PC): {out}",
            "address | " + " | ".join(PIPE_STAGES[1:]) + " | instruction"]
    hits = [r for r in rows if re.search(pattern, f"{r[0]} {r[1]}")]
    for address, asm, at, _ in hits[:max(1, min(limit, 300))]:
        text.append(f"{address} | " + " | ".join(str((at[s] - at["fetch"]) // period) if at.get(s) else "-" for s in PIPE_STAGES[1:]) + f" | {asm}")
    return clip("\n".join(text + ([f"... {len(hits) - limit} more; narrow the pattern"] if len(hits) > limit else [])))


def parse_stats(text):
    """Values from the last block of a stats.txt that holds any."""
    for block in reversed(text.split("Begin Simulation Statistics")):
        values = {}
        for line in block.splitlines():
            parts = line.split()
            if len(parts) >= 2 and not parts[0].startswith("-"):
                try:
                    values[parts[0]] = float(parts[1])
                except ValueError:
                    pass
        if values:
            return values
    return {}


KEY_STATS = r"^simSeconds$|^simInsts$|^hostInstRate$|core\.ipc$|core\.numCycles$|demandMissRate::total$|condIncorrect$|branchPred\.mispredicted_0::total$|squashedInsts$|commitSquashedInsts$"


@tool
def stats(run_ids: list[str], pattern: str = "", limit: int = 60) -> str:
    """Show gem5 statistics, side by side for several runs. Works on running simulations too.

    pattern: regular expression on the statistic's name; empty shows IPC, miss rates and mispredictions.
    """
    cols = {}
    for r in run_ids:
        d = run_dir(r)
        if state(r).get("running"):
            control(r, "dump_stats")
        cols[r] = parse_stats(read(d / "stats.txt"))
    names = [n for n in dict.fromkeys(n for c in cols.values() for n in c) if re.search(pattern or KEY_STATS, n)]
    rows = ["statistic | " + " | ".join(run_ids)]
    rows += [f"{n} | " + " | ".join(f"{cols[r][n]:g}" if n in cols[r] else "-" for r in run_ids) for n in names[:limit]]
    if len(names) > limit:
        rows.append(f"... {len(names) - limit} more; narrow the pattern")
    return "\n".join(rows) if names else "no statistics matched (they are written when a run ends or is asked for them)"


@tool
def control_run(run_id: str, action: str) -> str:
    """Act on a running simulation: status, reset_stats, dump_stats, switch_cpu (board needs switch_to), or checkpoint.

    checkpoint: saves the whole machine; continue from it any number of times with start_run(restore=run_id).
    """
    if action not in ("status", "reset_stats", "dump_stats", "switch_cpu", "checkpoint"):
        raise ValueError("unknown action")
    if action == "checkpoint" and "switching CPU model" in read(run_dir(run_id) / "simout.txt"):
        raise ValueError("take the checkpoint before the CPU switch: gem5 restores the CPU the board starts with")
    path = str(run_dir(run_id) / f"checkpoint-{time.strftime('%H%M%S')}")
    kw = {"path": path, "timeout": 300} if action == "checkpoint" else {}
    r = control(run_id, action, **kw)
    return f"done at tick {r['tick']}" + (f", saved {path}" if action == "checkpoint" else "")


def board_name(text):
    """A board's name, from the name itself or from the path of a file in boards/."""
    path = Path(text)
    if path.is_absolute() and path.parent.resolve() != (ROOT / "boards").resolve():
        raise ValueError(f"{text} is not in {ROOT / 'boards'}")
    return path.stem if path.is_absolute() else text


def main(argv):
    """`check <board>` and `run <board>` for a terminal or an editor. They share everything with the tools above."""
    try:
        match argv:
            case ["check", board]:
                text = check_board(board_name(board))
                print(text)
                return int(text.startswith("FAILED"))
            case ["run", board]:
                started = start_run(board_name(board))
                print(started, flush=True)
                run_id = re.search(r"run_id=(\S+)", started)[1]
                follow(run_id)
                return int(state(run_id).get("exit_code", 0) != 0)
        raise ValueError("use: check <board> or run <board>")
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        print(f"gem5-mcp: {e}", file=sys.stderr)
        return 1


def follow(run_id):
    """Print what a run writes until it ends. Ctrl+C stops only the printing."""
    d, shown = run_dir(run_id), [0, 0]
    try:
        while True:
            running = state(run_id).get("running")  # read before the output, so the last of it is not missed
            for i, text in enumerate((read(d / "simout.txt"), console_text(d))):
                print(text[shown[i]:], end="", flush=True)
                shown[i] = len(text)
            if not running:
                print(f"\n{outcome(d)}")
                return
            time.sleep(1)
    except KeyboardInterrupt:
        print(f"\n{run_id} is still running; stop it with the stop_run tool")


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit(main(sys.argv[1:]))
    mcp.run()
