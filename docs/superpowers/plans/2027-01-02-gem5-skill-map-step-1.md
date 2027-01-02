# gem5 Skill Map, Step 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One map skill that sends each gem5 request to the right place, with working board, debug, editor and plugin-build support.

**Architecture:** Skills are Markdown folders in `skills/`; the `guide` tool serves the same files to clients without skills. Plugins are
folders in the workspace that `setup_build` passes to gem5 as `EXTRAS`. The editor calls the server's own functions from the command line.

**Tech Stack:** Python 3.11+, `mcp>=2.4,<3`, pytest, POSIX sh, Docker, gem5 v26.0, VS Code / VSCodium.

**Spec:** `docs/superpowers/specs/2027-01-02-gem5-skill-map-design.md` (this is step 1 of its "Order of work")

## Global Constraints

- No new MCP tools, no new tool parameters, no new dependencies. Still 24 tools.
- No hardware-attack skill. `examples/spectre_v1.c` and its test stay.
- No custom subagents.
- Every tool description is at most 1024 characters, and every tool and parameter is documented in `docs/tools.md` (existing test).
- Skills list only skills that exist. Subjects that come in later steps get a pointer to the tools and to gem5's own `AGENTS.md`.
- A command that was not run on real gem5 is marked "not tested" in its skill.
- Simple English, lines up to about 130 characters, as in the existing docs.

## Review Focus

1. A plugin does not compile: `setup_status` must say the last build failed and show the log, although an older gem5 exists. (Task 2)
2. A plugin folder name with a space or colon would break `EXTRAS`: refused with a clear message before the build starts. (Task 2)
3. The user already has `~/gem5-mcp/.vscode`: no file in it is changed. (Task 3)
4. A plugin update moves the server to another folder: the editor commands must still work. (Task 3)
5. "Run this board" on a file outside `boards/`, or a board that does not exist: a one-line error and exit code 1, no traceback. (Task 3)

---

### Task 1: The map, the debug skill and the guide tool

**Files:**
- Create: `skills/gem5/SKILL.md`, `skills/gem5-debug/SKILL.md`
- Move: `skills/gem5-boot-debug/SKILL.md` to `skills/gem5-debug/references/boot.md` (with `git mv`; drop its frontmatter)
- Delete: `skills/gem5-spectre/`
- Modify: `skills/gem5-board/SKILL.md`, `server.py` (`GUIDES`, `guide`, the `MCPServer` instructions), `docs/tools.md`
- Test: `tests/test_unit.py`

**Interfaces:**
- Produces: `guides() -> dict[str, Path]` and `guide(topic: str = "") -> str` in `server.py`. Topics: `""` and `gem5` (the map), `board`,
  `debug`, `debug/boot`. Later steps only add folders.

- [ ] **Step 1: Write the failing tests**

```python
SKILLS = sorted((s.CODE / "skills").glob("*/SKILL.md"))


def test_guide_serves_every_skill_and_topic_file():
    assert set(s.guides()) >= {"gem5", "board", "debug", "debug/boot"}
    assert s.guide() == s.guide("gem5") == (s.CODE / "skills/gem5/SKILL.md").read_text()
    with pytest.raises(ValueError, match="debug/boot"):
        s.guide("../../README")


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_skills_point_only_to_things_that_exist(path):
    tools = {t.name for t in asyncio.run(s.mcp.list_tools())}
    names = {p.parent.name for p in SKILLS}
    head = path.read_text().split("---")[1]
    assert f"name: {path.parent.name}\n" in head and "description: Use when" in head
    for f in [path, *path.parent.glob("references/*.md")]:
        text = f.read_text()
        assert set(re.findall(r"`([a-z_]+)\(", text)) <= tools, f
        assert set(re.findall(r"`(gem5-[a-z]+)`", text)) <= names, f
        assert all((f.parent / link).exists() for link in re.findall(r"\]\((?!http)([^)#]+)", text)), f
    if path.parent.name not in ("gem5", "gem5-debug"):  # every topic says how to prove a change, and where to go when it fails
        assert "\n## Check that it works\n" in path.read_text() and "`gem5-debug`" in path.read_text()
    assert path.parent.name == "gem5" or "\n## Next\n" in path.read_text()
    assert path.parent.name == "gem5" or f"`{path.parent.name}`" in (s.CODE / "skills/gem5/SKILL.md").read_text()
```

Add `import re` to the file.

- [ ] **Step 2: Run them.** `.venv/bin/pytest -q tests/test_unit.py` (make `.venv` as in the README if it is missing). Expected: FAIL, no `guides`.

- [ ] **Step 3: Implement `guides()` and `guide()`.** Build the dict from the `skills` folder: a skill's topic is its folder name without
  `gem5-`; a topic file is `<topic>/<file name without .md>`. Look topics up in the dict only, never build a path from the argument. The
  error lists the topics.

- [ ] **Step 4: Write `skills/gem5/SKILL.md`.** Description: "Use when starting any work with the gem5 simulator, or when a gem5 request is
  unclear or needs several steps. Finds the right gem5 skill, tools and files." Contents, in this order:
  1. First step: `setup_status`.
  2. Request table: what the user wants -> skill -> first tools. Rows for board and debug name their skill. Rows for plugins, workloads,
     CPU, memory, on-chip network, experiments, power and GPU say "no skill yet", and give the tools that help today and the gem5 folder
     from the spec's table, with its `AGENTS.md` where one exists (`src/cpu`, `src/mem`, `src/mem/ruby`, `src/python`, `configs`, `tests`).
  3. Place table: subject -> folder in the workspace -> opens with (the spec's list of subjects).
  4. Chains: compare two designs; boot once and experiment; debug and fix.
  5. The two meanings of "network": on-chip (Garnet, `src/mem/ruby/network`) and between machines (Ethernet, `src/dev/net`).

- [ ] **Step 5: Write `skills/gem5-debug/SKILL.md`.** Description: "Use when a gem5 run, a simulated OS or a guest program fails, hangs,
  crashes, prints nothing or gives a wrong result." Contents: where did it fail (gem5 itself, the OS, the guest program, or only the
  numbers), with the first tool for each; OS boots go to [boot](references/boot.md); the section "When the guest is right and gem5 is
  wrong" moves here from `boot.md`; the loop: cause with evidence, fix through `gem5-board`, run the same case again. End with "Next".

- [ ] **Step 6: Update `skills/gem5-board/SKILL.md`.** Remove "(Spectre, IPC studies)" in favour of "(IPC and speculation studies)". Add to
  "See the pipeline": `retire:0` means the instruction was squashed, so it ran only speculatively. Add Ethernet, PCI and disk
  controllers (`src/dev`) to the part about what `create_board` cannot express. Add "Check that it works" (`check_board`, then a short run; `gem5-debug` when it
  fails) and "Next".

- [ ] **Step 7: Update the server instructions** to say "Call guide() first for the map of gem5 topics", and the `guide` entry in
  `docs/tools.md` to the new topics.

- [ ] **Step 8: Run** `.venv/bin/pytest -q tests/test_unit.py`. Expected: all pass. Then `grep -rni spectre skills server.py`. Expected: only
  the `compile_guest` example name.

- [ ] **Step 9: Commit** "Replace the attack skill with a map of gem5, and widen debugging beyond the boot"

### Task 2: Plugins compiled by setup_build

**Files:**
- Modify: `server.py` (`setup_build`, `setup_status`), `docs/tools.md`, `skills/gem5/SKILL.md` (plugin row), `.gitignore` (`/plugins/`)
- Test: `tests/test_unit.py`

**Interfaces:**
- Produces: `plugins() -> list[Path]`: the folders in `ROOT / "plugins"`, sorted, hidden ones left out.
  `build_result(log: str) -> str`: `""` if the log's last line is `BUILD FINISHED` or the log is empty, otherwise its last 1500 characters.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run them.** Expected: FAIL, no `plugins`.
- [ ] **Step 3: Implement both functions**, checking names with the existing `safe_name`.
- [ ] **Step 4: Use them.** `setup_build` always adds a quoted `EXTRAS=<folders joined with ':'>` to the scons command, also when it is
  empty: gem5 remembers the last value. Its answer names the plugins. `setup_status` lists the plugins, and when no build is running and
  `build_result` is not empty, adds `LAST BUILD FAILED` with the text, whether or not an older gem5 exists. This replaces today's
  `elif not built` branch; "none" still shows when nothing was ever built.
- [ ] **Step 5: Document** the plugins folder under `setup_build` and `setup_status` in `docs/tools.md`, and in the map.
- [ ] **Step 6: Run** `.venv/bin/pytest -q tests/test_unit.py`. Expected: all pass.
- [ ] **Step 7: Commit** "Compile plugin folders into gem5, and report a failed build"

### Task 3: Check and run a board from the editor

**Files:**
- Create: `editor/tasks.json`, `editor/settings.json`, `editor/extensions.json`, `skills/gem5/references/editor.md`
- Modify: `server.py` (`setup_build`, the `__main__` part), `scripts/gem5-mcp`, `.gitignore` (`/.server`)
- Test: `tests/test_unit.py`

**Interfaces:**
- Consumes: `check_board(name)`, `start_run(board)`, `console_text(d)`, `state(run_id)`.
- Produces: `write_editor_files() -> None`; `main(argv: list[str]) -> int`; command line `scripts/gem5-mcp check <board>` and
  `scripts/gem5-mcp run <board>`. Without arguments the script still starts the MCP server.

- [ ] **Step 1: Write the failing tests**

```python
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
    assert "Traceback" not in err and "check" in err
```

Add `import shutil` to the file.

- [ ] **Step 2: Run them.** Expected: FAIL, no `write_editor_files`.
- [ ] **Step 3: Write the three JSON files.**
  - `tasks.json`: two `process` tasks with `args` `["check" | "run", "${fileBasenameNoExtension}"]`, `options.env.GEM5MCP_HOME` set to
    `${workspaceFolder}`, and an empty `problemMatcher`.
  - `settings.json`: `python.analysis.extraPaths` and `basedpyright.analysis.extraPaths`, both `["gem5/src/python"]`.
  - `extensions.json`: recommends `ms-python.python`, `detachhead.basedpyright` and `Tsinghua-Hexin-Joint-Institute.gem5-slicc`.
- [ ] **Step 4: Implement `write_editor_files()`**: copy `CODE / "editor"` to `ROOT / ".vscode"` only if that folder does not exist.
  `setup_build` calls it.
- [ ] **Step 5: Implement `main(argv)`.** `check` prints `check_board` and returns 1 if it starts with `FAILED`. `run` prints `start_run`,
  then prints new console text every second until the run ends. Ctrl+C stops watching and leaves the run going, and says so. Errors that
  `tool` already turns into `ToolError` are printed to stderr as one line.
- [ ] **Step 6: Update `scripts/gem5-mcp`**: pass `"$@"` to `server.py`, and on every start refresh the link
  `$GEM5MCP_HOME/.server` to `$code`, so the editor commands survive an update that moves the server.
- [ ] **Step 7: Write `references/editor.md`**: open `~/gem5-mcp` as the folder; the two commands are under Terminal > Run Task; runs appear
  in `list_runs`; VSCodium's extension shop does not have the SLICC extension, so there `.sm` files have no colours; names from `m5.objects`
  can be underlined although they are correct, because gem5 makes them when it is compiled. Link it from the map.
- [ ] **Step 8: Run** `.venv/bin/pytest -q tests/test_unit.py`. Expected: all pass.
- [ ] **Step 9: Commit** "Check and run a board from VS Code or VSCodium"

### Task 4: Documents and proof on real gem5

**Files:**
- Modify: `README.md`, `docs/clients.md`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`
- Modify if a proof fails: the file at fault

- [ ] **Step 1: Update the documents.** README: the tools section describes the map, board and debug skills and drops the Spectre skill;
  "3 guides" becomes "a map of guides"; add the plugins folder and the editor to "Your files"; describe the project as help with gem5 in
  general. `docs/clients.md`: "call `guide()` for the map". Plugin: version `0.4.0`, description for all of gem5, keyword `simulation`.
- [ ] **Step 2: Unit and real tests together.** Run `.venv/bin/pytest -q tests/test_unit.py` and, with `GEM5MCP_HOME=$HOME/gem5-mcp`,
  `.venv/bin/pytest -q tests/test_gem5.py`. Expected: all pass; list any skipped test in the report.
- [ ] **Step 3: Editor path.** With `GEM5MCP_HOME=$HOME/gem5-mcp`, run `scripts/gem5-mcp check` and `run` on a board made for this, named
  `test-editor`. Expected: `OK: gem5 built the board`, the program's output, and the run in `list_runs`. Remove only what this step made.
- [ ] **Step 4: Plugin path.** Put a minimal SimObject `HelloPlugin` (`SConscript`, `HelloPlugin.py`, `.hh`, `.cc`, modelled on gem5's
  `src/learning_gem5/part2/SimpleObject`) in `~/gem5-mcp/plugins/test_hello`, call `setup_build("X86")`, and write down the time.
  Expected: `BUILD FINISHED`, and a board script that uses `HelloPlugin` passes `check_board`.
- [ ] **Step 5: Broken plugin.** Add a syntax error to its `.cc` and build again. Expected: `setup_status` shows `LAST BUILD FAILED` with the
  compiler's error, and an existing board still passes `check_board`.
- [ ] **Step 6: Put the build back.** Remove `plugins/test_hello` and build again. Expected: `BUILD FINISHED` and no plugin in `setup_status`.
  Write the measured rebuild time in `docs/tools.md`.
- [ ] **Step 7: Skill routing.** Read the map as an LLM would, with these requests: "my boot hangs", "make a 4-core RISC-V machine", "is a
  bigger L2 worth it", "add my own prefetcher", "connect two machines". Expected: each leads to one clear first action.
- [ ] **Step 8: Commit** "Describe the gem5 map, and record the plugin build time"
