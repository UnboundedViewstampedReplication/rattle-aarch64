# Local MCP tools

Start with an existing [live project](README.md). Stage a trusted executable
with `python3 macos/live.py --db /absolute/path/state.sqlite --editor alice load ./program`.
The local owner runs this command. For a stdio client, use `python3` as the
executable with the following arguments, replacing both absolute paths.

```json
[
  "-B",
  "/absolute/path/to/checkout/macos/live/mcp.py",
  "--db", "/absolute/path/state.sqlite",
  "--session", "main",
  "--editor", "alice"
]
```

The service reads newline-delimited JSON-RPC on standard input and writes
replies on standard output. It opens no listener. Send `initialize`, then
`notifications/initialized`, then `tools/list` or `tools/call`. Each message is
limited to 64 KiB. Results are JSON in a text content block.

| Tool | Arguments | Result |
| --- | --- | --- |
| `live_status` | None | Active version and source digest |
| `live_pending` | None | This editor's staged proposals in the chosen session |
| `live_trace` | Optional integer `after` | Up to 100 visible committed events |
| `live_trial` | `ticket`, `action`, optional string array `words` and boolean `migrated` | Whether the two outputs match and both inputs were identical |

For example, after initialization and staging, send one line with the exact
ticket from `live_pending`.

```json
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"live_trial","arguments":{"ticket":"0123456789abcdef01234567","action":"win"}}}
```

Only the owner CLI can accept or reject a proposal through this interface.
The client cannot change its database, session or editor, supply executable
paths, send live actions, or request private state. A trial does run both
trusted programs with client-supplied arguments and records a trace event.
Use deterministic programs that cannot perform external actions. Even a match
or refusal can reveal information about state. This is a local development
tool with no sandbox or authentication. Give each editor a separate process.

Run `python3 -B macos/live/test_mcp.py -v` for stdio tests covering startup,
tool discovery, real trial calls, invalid requests, identity checks and private
output suppression.
