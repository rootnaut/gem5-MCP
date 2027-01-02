"""End-to-end tests on real gem5. Skipped until setup_build has finished. Uses no fixed run names."""
import os
import re
import shutil
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server as s

pytestmark = pytest.mark.skipif(not (s.GEM5 / "build/X86/gem5.opt").exists(), reason="gem5 is not built")
kvm = pytest.mark.skipif(not os.access("/dev/kvm", os.R_OK | os.W_OK), reason="no KVM")
TAG = f"t{int(time.time()) % 100000}"
SPECTRE = (s.CODE / "examples/spectre_v1.c").read_text()


@pytest.fixture
def run(monkeypatch):
    started, names, safe_name = [], set(), s.safe_name
    # Every tool that makes a file checks its name first. A test deletes only its own files, so parts of this suite can run side by side.
    monkeypatch.setattr(s, "safe_name", lambda name: names.add(name) or safe_name(name))

    def go(board, **kw):
        rid = f"{TAG}-{board}"[:40]
        s.start_run(board, rid, **kw)
        started.append(rid)
        return rid

    yield go
    for rid in started:
        s.stop_run(rid)
        shutil.rmtree(s.RUNS / rid)
    for folder in ("boards", "disks", "programs"):  # everything these tests create is named test-*
        for p in (s.ROOT / folder).glob("test-*"):
            if p.name.split(".")[0] in names:
                shutil.rmtree(p) if p.is_dir() else p.unlink()


def program(name, source, cpu, flags=None):
    assert "built" in s.compile_guest(f"test-{name}", source, flags)
    assert "OK: gem5 built" in s.create_board(f"test-{name}", cpu=cpu, program=f"programs/test-{name}", overwrite=True)
    return f"test-{name}"


def output(rid, timeout=120):
    s.wait_for(rid, timeout=timeout)
    assert not s.state(rid).get("running"), "timed out"
    return (s.RUNS / rid / "simout.txt").read_text()


def test_decoder_patch_is_in_this_build(run):
    board = program("xchg", (s.CODE / "examples/xchg_r8.c").read_text(), "atomic")
    assert "XCHG CORRECT" in output(run(board))


def test_spectre_leaks_and_the_fence_stops_it(run):
    # The program prints its own planted secret, so this checks the real effect and not just an exit code.
    with ThreadPoolExecutor() as pool:
        boards = [program("spectre", SPECTRE, "o3"), program("fenced", SPECTRE, "o3", ["-O1", "-DFENCE"])]
        leaked, fenced = pool.map(lambda b: output(run(b)), boards)
    assert "RESULT 16/16" in leaked
    assert "RESULT 0/16" in fenced


def test_debug_from_the_first_instruction(run):
    s.make_disk("test-shell", overwrite=True)
    s.create_board("test-early", disk="disks/test-shell.img", overwrite=True)
    rid = run("test-early", wait_for_gdb=True)
    out = s.gdb(rid, ["p/x $rip", "x/s 0x90000", "p 1+1", "p 2+2", "hbreak start_kernel", "continue", "bt 1"])
    assert "= 0x1000000" in out and "console=ttyS0" in out
    assert out.index("p 1+1\n$2 = 2") < out.index("p 2+2\n$3 = 4")  # answers belong to their own command
    assert "in start_kernel ()" in out
    s.gdb(rid, ["delete", "detach"])
    s.wait_for(rid, "Linux version", 60)
    assert "Linux version" in s.kernel_log(rid)
    s.gdb(rid, ["continue"], timeout=1)
    assert "still running" not in s.gdb(rid, ["interrupt"])
    s.gdb(rid, ["detach"])
    report = s.boot_report(rid)
    assert "cpu 0: rip=0x" in report and "RUNNING" in report
    s.trace(rid, ["Exec"], 0.2)
    assert "system." in s.search_log(rid, tail=5) or "board." in s.search_log(rid, tail=5)


@kvm
def test_boot_to_shell_then_switch_cpu(run):
    s.make_disk("test-shell2", overwrite=True)
    s.create_board("test-kvm", cpu="kvm", switch_to="atomic", disk="disks/test-shell2.img", overwrite=True)
    rid = run("test-kvm")
    assert "matched" in s.wait_for(rid, "/ # ", 90)
    assert "= 0x" in s.gdb(rid, ["p/x $rip", "detach"])  # aborted gem5 before launch.py used one event queue
    s.control_run(rid, "switch_cpu")
    s.console_send(rid, "echo $((6*7)); ls /", wait=40)
    assert "matched" in s.wait_for(rid, r"\n42\n[^#]*lost\+found", 60)  # BusyBox needs the decoder patch
    assert "= 0x" in s.gdb(rid, ["p/x $rip", "detach"])


@kvm
def test_restore_a_booted_linux_on_another_cpu(run):
    s.make_disk("test-shell4", overwrite=True)
    disk = "disks/test-shell4.img"
    s.create_board("test-fast", cpu="kvm", disk=disk, overwrite=True)
    s.create_board("test-slow", cpu="atomic", l1d="64KiB", kernel=str(s.KVM_KERNEL), disk=disk, overwrite=True)
    s.create_board("test-small", cpu="atomic", memory="512MiB", kernel=str(s.KVM_KERNEL), disk=disk, overwrite=True)
    fast = run("test-fast", until="/ # ", timeout=90)
    s.console_send(fast, "X=remembered; echo saved > /root/f")
    s.kernel_log(fast)
    log = (s.RUNS / fast / "kernel.log").read_text().splitlines()
    printed = [ln.rstrip() for ln in s.console_text(s.RUNS / fast).splitlines() if re.match(r"\[ +\d+\.\d{6}\] ", ln)]
    assert len(printed) > 100
    assert not set(printed) - {ln.rstrip() for ln in log}  # the console and the log in memory agree
    s.control_run(fast, "checkpoint")
    with pytest.raises(ValueError, match="memory"):
        s.start_run("test-small", "test-refused", restore=fast)
    assert not (s.RUNS / "test-refused").exists()
    slow = run("test-slow", restore=fast)
    assert "remembered 42\nsaved" in s.console_send(slow, "echo $X $((6*7)); cat /root/f", 60)
    assert "in vfs_read ()" not in s.gdb(slow, ["hbreak vfs_read", "continue"], timeout=1)
    with socket.socket(socket.AF_UNIX) as k:
        k.connect(str(s.RUNS / slow / "console.sock"))
        k.sendall(b"cat /root/f\n")
        assert "in vfs_read ()" in s.gdbs[slow]._collect(30)
    s.gdb(slow, ["detach"])


@kvm
def test_checkpoint_when_the_os_is_up_then_three_cache_levels(run):
    s.make_disk("test-auto", run="echo PROGRAM $((6*7))", overwrite=True)
    s.create_board("test-auto", cpu="kvm", disk="disks/test-auto.img", overwrite=True)
    s.create_board("test-l3", cpu="o3", l3="2MiB", kernel=str(s.KVM_KERNEL), disk="disks/test-auto.img", overwrite=True)
    fast = run("test-auto", checkpoint=True, until="/ # ", timeout=90)
    report = s.boot_report(fast)
    assert "the boot is correct" in report and "checkpoint-os-ready" in report
    assert "crashed on a bad memory access" in s.console_send(fast, "sh -c 'kill -SEGV $$'")
    slow = run("test-l3", restore=fast, until="PROGRAM 42", timeout=90)  # the program runs again, from its start
    assert "PROGRAM 42" in s.console_text(s.RUNS / slow)
    hits = re.search(r"l3\.overallHits::total \| ([\d.e+]+)", s.stats([slow], "l3.overallHits::total"))
    assert float(hits[1]) > 0


@kvm
def test_alpine_linux_boots(run):
    s.make_disk("test-alpine", system="alpine", overwrite=True)
    s.create_board("test-alpine", cpu="kvm", disk="disks/test-alpine.img", overwrite=True)
    rid = run("test-alpine", until="/ # ", timeout=90)
    out = s.console_send(rid, "grep ^ID= /etc/os-release; ls -ld /etc")
    assert "ID=alpine" in out and "root     root" in out


def test_pipeline_view(run):
    board = program("pipe", "int main(void){volatile int s=0; for(int i=0;i<300;i++) if(i%3) s+=i; return 0;}", "o3")
    rid = run(board, debug_flags=["O3PipeView"])
    output(rid)
    text = s.pipeline(rid, limit=5)
    assert re.search(r"\d{4,} instructions, \d+ of them squashed", text) and "One cycle is 333 ticks" in text
    lines = (s.RUNS / rid / "konata.log").read_text().splitlines()
    assert lines[0].startswith("O3PipeView:fetch:") and lines[-1].startswith("O3PipeView:retire:")


@kvm
def test_look_inside_the_os_and_gem5(run):
    s.make_disk("test-look", overwrite=True)
    s.create_board("test-look", cpu="kvm", disk="disks/test-look.img", overwrite=True)
    rid = run("test-look", until="/ # ")
    s.console_send(rid, "sleep 1000 &")
    for _ in range(20):  # the shell gives its prompt before the new process gets to its sleep
        tasks = s.os_tasks(rid)
        if sleeper := re.search(r"(\d+)  \S+ +sleeping, in \S*nanosleep", tasks):
            break
        time.sleep(0.2)
    assert sleeper and "[kthreadd]" in tasks, tasks
    assert "entry_SYSCALL_64" in s.os_tasks(rid, int(sleeper[1])).splitlines()[-1]
    out = s.gdb(rid, ["break gem5::Uart8250::write"], target="gem5")
    assert "uart8250.cc" in out
    s.gdb(rid, ["continue"], target="gem5", timeout=1)
    assert "stopped at a breakpoint" in s.console_send(rid, "echo ALIVE", wait=5)
    with pytest.raises(ValueError, match="gem5 itself is stopped"):
        s.boot_report(rid, sample_cpu=False) and s.control_run(rid, "status")
    assert "gem5::Uart8250::write" in s.gdb(rid, ["bt 2", "delete", "detach"], target="gem5")
    assert "ALIVE" in s.console_send(rid, "echo ALIVE")


def test_gdb_left_behind_by_a_closed_session(run):
    rid = run(program("loop", "int main(void){for(volatile int i=0;;i++); return 0;}", "atomic"))
    assert "still running" in s.gdb(rid, ["continue"], timeout=3)
    s.gdbs.pop(rid).proc.kill()  # what closing the editor does
    assert "= 0x" in s.gdb(rid, ["p/x $pc", "detach"])


@pytest.mark.parametrize("arch", ["arm", "riscv"])
def test_other_architectures(run, arch):
    if not {s.ARCHES[arch][0], "ALL"} & {p.parent.name for p in s.GEM5.glob("build/*/gem5.opt")}:
        pytest.skip(f"gem5 for {arch} is not built")
    name = f"test-{arch}"
    s.compile_guest(name, '#include <stdio.h>\nint main(void){printf("HELLO %zu\\n", sizeof(long)); return 0;}', arch=arch)
    assert "OK: gem5 built" in s.create_board(name, arch=arch, program=f"programs/{name}", overwrite=True)
    assert "HELLO 8" in output(run(name))
    s.make_disk(name, arch=arch, overwrite=True)
    assert "OK: gem5 built" in s.create_board(f"{name}-os", arch=arch, disk=f"disks/{name}.img", overwrite=True)
    rid = run(f"{name}-os", wait_for_gdb=True)
    out = s.gdb(rid, ["p/x $pc", "hbreak start_kernel", "continue", "info symbol $pc", "detach"])
    assert "= 0x" in out and "start_kernel in section" in out
    assert "matched" in s.wait_for(rid, "Linux version", 60)
    assert "matched" in s.wait_for(rid, "GEM5MCP_RUN_DONE", 400)
    assert {"arm": "aarch64", "riscv": "riscv64"}[arch] in s.console_send(rid, "uname -m", wait=60)
    if arch == "riscv":  # this kernel names its functions only, not its log buffer or its first process
        with pytest.raises(ValueError, match="cannot be listed"):
            s.os_tasks(rid)
        with pytest.raises(ValueError, match="only those of functions"):
            s.kernel_log(rid)
    else:
        tasks = s.os_tasks(rid)
        assert re.search(r"    1  \S+ +sleeping, in \w+", tasks) and "[kthreadd]" in tasks, tasks
        s.kernel_log(rid)
        assert "Linux version" in (s.RUNS / rid / "kernel.log").read_text()


@kvm
def test_missing_root_disk_is_reported(run):
    s.make_disk("test-shell3", overwrite=True)
    s.create_board("test-badroot", cpu="kvm", root="/dev/sdz", disk="disks/test-shell3.img", overwrite=True)
    rid = run("test-badroot")
    started = time.time()
    assert "KERNEL PANIC" in s.wait_for(rid, "/ # ", 90)
    assert time.time() - started < 60  # stops at the panic, not at the timeout
    assert "Check root=" in s.boot_report(rid)
