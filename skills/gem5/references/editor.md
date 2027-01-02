# Use gem5-MCP from VS Code or VSCodium

gem5's own source is set up for VS Code, so that is the editor supported here. Other editors work for editing, because boards are
normal Python files; the two commands below then run in a terminal.

1. Open the workspace folder (usually `~/gem5-mcp`), not a single file. `setup_build` puts a `.vscode` folder there if there is none. It
   never changes one that exists.
2. Open a board in `boards/`. Terminal > Run Task has:
   - **Check this board**: the same check as `check_board`.
   - **Run this board**: starts it and shows its output. Ctrl+C stops watching, and the run goes on.
3. The run also appears in `list_runs`, so the assistant can look into it: "debug the run I just started".

In a terminal, from the workspace folder: `GEM5MCP_HOME=$PWD .server/scripts/gem5-mcp check my-board`, or `run` in place of `check`.

## Good to know

- To type into a booted OS, use `console_send`. The editor only shows the output.
- VSCodium's extension shop does not have the SLICC extension, so cache protocol files (`.sm`) have no colours there.
- Names from `m5.objects` can be underlined although they are correct: gem5 makes that module when it is compiled. `check_board` decides.
