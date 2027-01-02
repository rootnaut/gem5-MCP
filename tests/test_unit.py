"""Fast tests: no Docker, no gem5."""
import asyncio
import json
import re
import shutil
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server as s


def test_tools_are_documented_and_fit_other_ai_tools():
    guide = (s.CODE / "docs/tools.md").read_text()
    for tool in asyncio.run(s.mcp.list_tools()):
        section = guide.split(f"#### `{tool.name}(", 1)[1].split("\n###")[0]
        params = tool.model_dump(by_alias=True)["inputSchema"]["properties"]
        assert not [p for p in params if p not in section], tool.name
        assert len(tool.description) <= 1024, tool.name  # some model APIs refuse longer ones


SKILLS = sorted((s.CODE / "skills").glob("*/SKILL.md"))


def test_guide_serves_every_skill_and_topic_file():
    assert set(s.guides()) >= {"gem5", "board", "debug", "debug/boot", "extend", "extend/external", "memory/ruby"}
    assert s.guide() == s.guide("gem5") == (s.CODE / "skills/gem5/SKILL.md").read_text()
    with pytest.raises(ValueError, match="debug/boot"):
        s.guide("../../README")


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_skills_point_only_to_things_that_exist(path):
    tools = {t.name for t in asyncio.run(s.mcp.list_tools())}
    names = {p.parent.name for p in SKILLS}
    name, text = path.parent.name, path.read_text()
    head = text.split("---")[1]
    assert f"name: {name}\n" in head and "description: Use when" in head
    for f in [path, *path.parent.glob("references/*.md")]:
        t = f.read_text()
        assert set(re.findall(r"`([a-z_]+)\(", t)) <= tools, f
        assert set(re.findall(r"`(gem5-[a-z]+)`", t)) <= names, f
        assert all((f.parent / link).exists() for link in re.findall(r"\]\((?!http)([^)#]+)", t)), f
    assert "\\|" not in text, "an escaped | in a pattern finds nothing when it is copied"
    if name != "gem5":
        assert f"`{name}`" in (s.CODE / "skills/gem5/SKILL.md").read_text()
        assert "\n## Next\n" in text
    if name not in ("gem5", "gem5-debug"):  # every topic says how to prove a change, and where to go when it fails
        assert "\n## Check that it works\n" in text and "`gem5-debug`" in text


def test_plugins_are_the_folders_in_the_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "ROOT", tmp_path)
    assert s.plugins() == []
    for name in ("b", "a", ".git"):
        (tmp_path / "plugins" / name).mkdir(parents=True)
    (tmp_path / "plugins/notes.txt").touch()
    assert [p.name for p in s.plugins()] == ["a", "b"]
    (tmp_path / "plugins/my plugin").mkdir()
    with pytest.raises(ValueError, match="my plugin"):
        s.plugins()


def test_a_failed_build_is_reported():
    assert s.build_result("") == s.build_result("x\nBUILD FINISHED\n") == ""
    assert "error: no such thing" in s.build_result("scons\nerror: no such thing\n")


def test_one_build_at_a_time_and_one_bad_plugin_name_hides_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "ROOT", tmp_path)
    assert not s.building()
    with s.build_lock():
        assert s.building()
        assert "already running" in s.setup_build()
    assert not s.building()
    (tmp_path / "plugins/my plugin").mkdir(parents=True)
    assert "my plugin" in s.setup_status() and "docker daemon" in s.setup_status()


def test_the_editor_runs_only_files_in_boards(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "ROOT", tmp_path)
    assert s.board_name(str(tmp_path / "boards/x.py")) == s.board_name("x") == "x"
    with pytest.raises(ValueError, match="boards"):
        s.board_name(str(tmp_path / "programs/x.c"))


def test_the_exit_code_is_saved_before_the_container_goes(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "RUNS", tmp_path)
    (tmp_path / "r").mkdir()
    (tmp_path / "r/meta.json").write_text("{}")
    seen = []

    def docker(cmd, **kw):
        if cmd[1] == "rm":
            seen.append(json.loads((tmp_path / "r/meta.json").read_text())["exit_code"])
        return 0, "false 3 false" if cmd[1] == "inspect" else ""

    monkeypatch.setattr(s, "sh", docker)
    assert s.state("r")["exit_code"] == 3 and seen == [3]


def test_editor_files_never_replace_the_users_own(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "ROOT", tmp_path)
    s.write_editor_files()
    tasks = json.loads((tmp_path / ".vscode/tasks.json").read_text())["tasks"]
    assert [t["label"] for t in tasks] == ["Check this board", "Run this board"]
    assert all(t["command"] == "${workspaceFolder}/.server/scripts/gem5-mcp" for t in tasks)
    shutil.rmtree(tmp_path / ".vscode")
    (tmp_path / ".vscode").mkdir()
    (tmp_path / ".vscode/settings.json").write_text("mine")
    s.write_editor_files()
    assert [p.name for p in (tmp_path / ".vscode").iterdir()] == ["settings.json"]


def test_command_line_errors_are_one_line(capsys):
    assert s.main(["run", "no-such-board"]) == 1
    assert s.main(["fly", "x"]) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err and "check" in err and len(err.splitlines()) == 2


def test_boot_steps_and_odd_lines():
    log = "[    0.000000] Linux version 5\n[    0.5] smp: Brought up 1 node\n[    0.7] vio: probe failed with error -2\nGEM5MCP_USERSPACE_READY\n"
    steps = s.boot_steps(log)
    assert len(steps) == 3 and "0.5 s" in steps[1] and "user space" in steps[2]
    assert s.odd_lines(log) == ["[    0.7] vio: probe failed with error -2"]
    assert "crashed" in s.problems("Segmentation fault", s.PROBLEMS)[0]


def test_typing_waits_for_the_first_shell_prompt():
    assert s.shell_is_starting("x\nGEM5MCP_RUN_DONE status=0\n")
    assert not s.shell_is_starting("x\nGEM5MCP_RUN_DONE status=0\n/ # \x1b[6n")
    assert not s.shell_is_starting("") and not s.shell_is_starting("login: ")


def test_boot_stage_reports_the_furthest_point():
    assert s.boot_stage("") is None
    log = "Linux version 5.4\nMemory: 100K/200K\nVFS: Mounted root (ext4)\n"
    assert s.boot_stage(log) == "root filesystem mounted"


def test_missing_root_disk_is_explained():
    log = "x\nKernel panic - not syncing: VFS: Unable to mount root fs on unknown-block(0,0)\ny"
    found = s.problems(log, s.PROBLEMS)
    assert "root=" in found[0] and "Unable to mount root fs" in found[0]
    assert s.problems("Linux version 5.4\nall fine", s.PROBLEMS) == []


def test_lint_boot():
    assert s.lint_boot("console=ttyS0 earlyprintk=ttyS0 root=/dev/hda", "k", True) == []
    assert len(s.lint_boot("quiet", "k", False)) == 4


def test_stats_use_the_last_filled_block():
    text = ("---------- Begin Simulation Statistics ----------\nsimInsts 5 # x\n---------- End\n"
            "---------- Begin Simulation Statistics ----------\nsimInsts 9 # x\nipc nan # y\n---------- End\n"
            "---------- Begin Simulation Statistics ----------\n")
    assert s.parse_stats(text)["simInsts"] == 9
    assert s.parse_stats("") == {}


@pytest.mark.parametrize("name", ["../x", "", "a b", "-rf", "a/b", "x" * 60])
def test_bad_names_are_refused(name):
    with pytest.raises(ValueError):
        s.safe_name(name)


def test_files_outside_the_workspace_are_refused():
    with pytest.raises(ValueError):
        s.inside("/etc/passwd")
    with pytest.raises(ValueError):
        s.inside("boards/../../../../../etc/passwd")


@pytest.mark.parametrize("kw", [
    dict(cpu="z80", disk="x"), dict(), dict(disk="x", program="y"),
    dict(cache="ruby", cpu="atomic", disk="x"), dict(disk="x", memory='1GiB"); evil('),
])
def test_bad_board_options_are_refused(kw):
    with pytest.raises(ValueError):
        s.create_board("t", **kw)


@pytest.mark.parametrize("switch_to", ["", "o3"])
@pytest.mark.parametrize("cache", ["none", "classic", "ruby"])
@pytest.mark.parametrize("program", ["", "/p"])
@pytest.mark.parametrize("arch", s.ARCHES)
@pytest.mark.parametrize("l3", ["", "2MiB"])
def test_generated_boards_are_valid_python(switch_to, cache, program, arch, l3):
    code = s.board_script(arch, "t", "timing", 2, "1GiB", "3GHz", cache, "32KiB", "32KiB", "256KiB", l3, switch_to,
                          "/k", "/d", "/dev/hda", ["init='x'"], program, ["a'b"])
    compile(code, "board", "exec")
    assert f"isa=ISA.{s.ARCHES[arch][0]}" in code


def test_objects_walks_the_config_tree():
    cfg = {"type": "Root", "cxx_class": "Root", "path": "root",
           "board": {"type": "System", "cxx_class": "S", "path": "board",
                     "workload": {"type": "W", "cxx_class": "W", "path": "board.workload", "object_file": "/k"}}}
    assert [p for p, _ in s.objects(cfg)] == ["root", "board", "board.workload"]
    assert json.dumps(cfg)


def test_printk_buffer_text_survives_binary_headers():
    assert s.printable(b"\x00\x01\x80Linux version 5.4\x00\x00\x07ab\x00Memory: ok") == "Linux version 5.4\nMemory: ok"


@pytest.mark.skipif(not s.KERNEL.exists(), reason="no kernel")
def test_recovered_kernel_names_match_the_real_symbol_table():
    elf = s.KERNEL.read_bytes()
    heads, _ = s.symbols.sections(elf)
    table = next(h for h in heads if h[1] == s.symbols.SHT_SYMTAB)
    names, real = heads[table[6]][4], set()
    for at in range(table[4], table[4] + table[5], 24):
        name, _, _, _, address, _ = struct.unpack_from("<IBBHQQ", elf, at)
        real.add((address, elf[names + name:elf.index(b"\0", names + name)].decode()))
    found = s.symbols.kallsyms(elf)
    assert len(found) > 30000
    assert all((address, name) in real for address, _, name in found)


@pytest.mark.skipif(not s.RISCV_KERNEL.exists(), reason="the RISC-V kernel is not downloaded")
def test_names_of_a_riscv_kernel_inside_its_boot_loader(tmp_path):
    s.symbols.add_symbols(s.RISCV_KERNEL, tmp_path / "k")
    found = {name: address for address, _, name in s.symbols.kallsyms(s.RISCV_KERNEL.read_bytes())}
    assert found["start_kernel"] == 0xFFFFFFE000002638
    heads, _ = s.symbols.sections((tmp_path / "k").read_bytes())
    assert any(h[3] <= found["start_kernel"] < h[3] + h[5] for h in heads)  # GDB ignores names outside sections


def test_a_file_that_is_no_kernel_is_left_alone(tmp_path):
    f = tmp_path / "Image"
    f.write_bytes(b"not a kernel" * 100)
    assert s.named_kernel(f) == f


def test_ring_buffer_messages_are_ordered_and_cut_at_their_length():
    def desc(state, begin, end):
        return struct.pack("<3Q", state << 62, begin, end)

    def info(seq, ns, size):
        return struct.pack("<QQH", seq, ns, size).ljust(88, b"\0")

    data = bytearray(64)
    data[8:14] = b"wrapXX"  # stored at the start because it did not fit at the end
    data[24:34] = b"fi\nstSTALE"
    out = s.ring_text(desc(2, 48, 64 + 16) + desc(1, 16, 32) + desc(3, 0, 16), info(8, 2_000_001_999, 4) + info(7, 1_000, 5) + info(1, 0, 5), bytes(data))
    assert out == "[    0.000001] fi\n[    0.000001] st\n[    2.000001] wrap"


def test_the_isa_comes_from_the_board_script(tmp_path):
    f = tmp_path / "b.py"
    f.write_text("processor = SimpleProcessor(isa=ISA.RISCV)")
    assert s.script_isa(f) == "RISCV"
    assert s.script_isa(f, "ALL") == "ALL"
    f.write_text("old style script")
    assert s.script_isa(f) == "X86"


def test_the_build_can_be_named_without_hiding_the_guest(tmp_path):
    f = tmp_path / "b.py"
    f.write_text("# ISA.ALL: the gem5 build to use\nisa=ISA.X86")
    assert s.script_isa(f) == "ALL" and s.is_x86(f)
    f.write_text("# ISA.ALL: the gem5 build to use\nisa=ISA.ARM")
    assert not s.is_x86(f)
    f.write_text("old style script")
    assert s.is_x86(f)


def test_the_process_list_is_found_in_a_kernel_without_debug_information():
    # A made-up kernel: three tasks in a ring. The layout is not the real one, because the code has to find it.
    base, size = 0xFFFFFFFF82000000, 0x4000
    ram = bytearray(3 * size)
    stacks = [base + 0x100000 + i * 0x4000 for i in range(3)]
    for i, (name, pid, state, flags) in enumerate([(b"swapper/0", 0, 0, 0x200002), (b"init", 1, 1, 0x100), (b"kthreadd", 2, 1, 0x208040)]):
        at = i * size
        struct.pack_into("<QIIQII", ram, at + 8, 0, state, 0, stacks[i], 2, flags)
        struct.pack_into("<QQ", ram, at + 0x200, base + (i + 1) % 3 * size + 0x200, base + (i - 1) % 3 * size + 0x200)
        struct.pack_into("<I", ram, at + 0x280, pid)  # a field that only looks like the process number
        struct.pack_into("<II", ram, at + 0x300, pid, pid)
        ram[at + 0x500:at + 0x500 + len(name)] = name
    tasks = s.task_list(lambda address, n: bytes(ram[address - base:address - base + n]), base)
    assert [(t["pid"], t["name"], t["state"], t["kernel"]) for t in tasks] == [
        (0, "swapper/0", "running", True), (1, "init", "sleeping", False), (2, "kthreadd", "sleeping", True)]
    assert tasks[1]["stack"] == stacks[1]
    with pytest.raises(ValueError, match="process list"):
        s.task_list(lambda address, n: bytes(n), base)


def test_stack_leftovers_are_dropped():
    # (function that the return address is in, function that its call instruction calls; None for a call through a pointer)
    stack = [("__schedule", "__switch_to"), ("schedule", "__schedule"), ("old_leftover", "printk"), ("do_poll", "schedule"),
             ("old_handler", None), ("sys_poll", "do_poll"), ("do_syscall_64", None), ("entry", "do_syscall_64")]
    assert [stack[i][0] for i in s.real_calls(stack)] == ["__schedule", "schedule", "do_poll", "sys_poll", "do_syscall_64", "entry"]
    tail_call = [("__schedule", "x"), ("schedule", "__schedule"), ("wait", "gone_by_tail_call"), ("caller", "wait"), ("entry", "caller")]
    assert s.real_calls(tail_call) == [0, 1, 2, 3, 4]
    assert s.real_calls([]) == []


def test_call_instructions_are_decoded():
    at = 0xFFFFFFFF81000100
    assert s.called(at, b"\0\0\0\xe8" + struct.pack("<i", -0x80)) == at - 0x80
    assert s.called(at, b"\0\0\0\0\0\0\xff\xd0") == 0 and s.called(at, bytes(8)) is None


def test_signed_return_addresses_on_arm_are_cleaned():
    image = 0xFFFFFFC008BEF700
    assert s.unsigned(0xC2BA7BC0087B48CC, image) == 0xFFFFFFC0087B48CC  # from a real ARM kernel
    assert s.unsigned(0xFFFFFFC008095F78, image) == 0xFFFFFFC008095F78
    assert s.unsigned(0x0000007FB7E01234, image) == 0x0000007FB7E01234  # a user address


def test_gdb_refuses_an_unknown_target():
    with pytest.raises(ValueError, match="guest"):
        s.gdb("x", ["bt"], target="kernel")


def test_pipeline_marks_squashed_instructions():
    lines = [f"O3PipeView:{x}" for x in (
        "fetch:1000:0x00401000:0:1:  mov rax, 1", "decode:2000", "rename:3000", "dispatch:4000", "issue:5000", "complete:6000", "retire:7000:store:0",
        "fetch:1000:0x00401004:0:2:  ld r8, DS:[rax]", "decode:2000", "rename:0", "dispatch:0", "issue:0", "complete:0", "retire:0:store:0")]
    kept, squashed = s.pipeline_rows(lines)
    assert kept[0] == "0x00401000" and kept[2]["retire"] == 7000
    assert squashed[1] == "ld r8, DS:[rax]" and not squashed[2]["retire"]
