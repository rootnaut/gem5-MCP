# Use gem5-MCP with your AI tool

gem5-MCP is a standard [MCP](https://modelcontextprotocol.io) server, so it is not tied to one company's model. The **model** is the AI
that thinks. The **client** is the program that connects it to tools. gem5-MCP connects to the client, and the client can use any
model that is able to call tools.

| You want to use | Client | Setup |
|---|---|---|
| Claude | Claude Code | [Plugin](#claude-code) |
| OpenAI models | Codex | [Codex](#openai-codex) |
| Kimi | Kimi Code | [Kimi Code](#kimi-code) |
| DeepSeek | OpenCode, or Claude Code with a DeepSeek key | [DeepSeek](#deepseek) |
| Another or a local model | OpenCode, or any client that starts stdio MCP servers | [OpenCode](#opencode), [other clients](#other-clients) |

**What was tested.** Codex 0.180.0, Kimi Code 2.9.1 and OpenCode 1.19.6 each connected to this server, found its tools and called one,
with a stand-in for the model. How well a certain OpenAI, Kimi or DeepSeek model debugs a boot has not been measured.

## First, for every client except Claude Code

Clone the repository and start the server once. This makes its private Python environment, so the client does not have to wait for it:

```bash
git clone https://github.com/rootnaut/gem5-MCP ~/gem5-MCP
~/gem5-MCP/scripts/gem5-mcp < /dev/null
```

No output is good. In the examples below, replace `/home/you` with your home folder.

Two things matter in every client:

- **Time limits.** Waiting for a boot can take minutes, and `wait_for` can wait up to 10. Allow 660 seconds for each tool call.
- **Skills.** The step-by-step skills are part of the Claude Code plugin. Elsewhere, the `guide` tool gives the same text: say
  "read the gem5 guide first". It returns a map, which names the guide for each kind of work.

## Claude Code

```
/plugin install gem5-mcp --marketplace rootnaut/gem5-MCP
```

## OpenAI Codex

Add this to `~/.codex/config.toml`:

```toml
[mcp_servers.gem5]
command = "/home/you/gem5-MCP/scripts/gem5-mcp"
required = true             # wait for the server; without it Codex may start before the gem5 tools are there
startup_timeout_sec = 120   # default: 10
tool_timeout_sec = 660      # default: 60, too short for a boot
```

Codex does not show all tools to the model at once. If it says that it has no gem5 tools, tell it to search its tools for "gem5".

## Kimi Code

Add this to `~/.kimi-code/mcp.json`:

```json
{
  "mcpServers": {
    "gem5": {
      "command": "/home/you/gem5-MCP/scripts/gem5-mcp",
      "startupTimeoutMs": 120000,
      "toolTimeoutMs": 660000
    }
  }
}
```

Type `/mcp` in Kimi Code to see that `gem5` is connected.

## OpenCode

Add this to `opencode.json` in your project, or to `~/.config/opencode/opencode.json`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "gem5": {
        "type": "local",
        "command": ["/home/you/gem5-MCP/scripts/gem5-mcp"]
      }
    }
  }
}
```

`opencode mcp list` shows if it is connected.

## DeepSeek

DeepSeek is a model, so choose a client for it:

- **OpenCode:** set up gem5 as [above](#opencode), then type `/connect` in OpenCode and choose DeepSeek.
- **Claude Code:** install the plugin, then follow
  [DeepSeek's own guide](https://api-docs.deepseek.com/quick_start/agent_integrations/claude_code/), which points Claude Code to DeepSeek's API.

## Other clients

Most use this form:

```json
{
  "mcpServers": {
    "gem5": { "command": "/home/you/gem5-MCP/scripts/gem5-mcp" }
  }
}
```

The client must run on the Linux PC that has Docker and gem5. A chat website cannot start a program on your PC, so it cannot use this
server directly.
