# VietSub Studio Local MCP Server

VietSub Studio includes a standard-library Model Context Protocol (MCP) server (JSON-RPC 2.0, MCP `2025-03-26` / `2024-11-05`) so external AI agents can inspect status, filter the SQLite job queue, enqueue videos, check live progress, inspect ASR/TTS providers, and trigger workflows.

## Transports & Token Security Model

To preserve the Phase 2 desktop security guarantee (the desktop WebView2 HTML page never embeds `API_TOKEN`), the MCP server never scrapes tokens from HTML and never weakens the desktop token bridge:

1. **Stdio transport (`--transport stdio`, recommended for desktop AI agents)**
   - The AI client spawns the server directly over private `stdin`/`stdout` pipes — no socket is opened and no network token is needed.
   - Example:
     ```powershell
     python -m vietsub.mcp --transport stdio
     # or via automate.py
     python automate.py mcp --transport stdio
     ```
2. **Loopback Streamable HTTP transport (`--transport http`)**
   - Binds **strictly to loopback** (`127.0.0.1`, `localhost`, or `::1`; non-loopback hosts are refused).
   - Uses a **separate, dedicated per-launch bearer token** (`Authorization: Bearer <token>` or `X-VietSub-MCP-Token: <token>`) — completely independent of the desktop window's `API_TOKEN` and never embedded in any HTML page.
   - Operators supply a token via `VIETSUB_MCP_TOKEN` or `--token`, or let the server generate a fresh token and save it atomically to an explicit owner-only file via `--token-file` (or display it opt-in with `--print-token`).
   - Enforces loopback `Host` validation, rejects unexpected `Origin` headers, caps request bodies at 1 MiB, and sends `X-Content-Type-Options: nosniff` + `Cache-Control: no-store`.
   - Example:
     ```powershell
     python -m vietsub.mcp --transport http --port 8765 --token-file "$env:TEMP\vietsub-mcp.token"
     ```

## Backends

- `--backend direct` (default): reads SQLite `jobs.sqlite3` (WAL-safe across processes) and invokes VietSub Studio host services locally.
- `--backend api`: proxies over loopback (`http://127.0.0.1:<port>`) to an already-running VietSub Studio `--server` instance using an explicit `VIETSUB_API_TOKEN` / `--api-token` / `--api-token-file` (`X-VietSub-Token` header). Non-loopback URLs and missing tokens are refused.

## Tools

| Tool | Read-only | Purpose |
|---|---|---|
| `vietsub_get_status` | Yes | System readiness checks, active run state, SQLite queue counts, loaded plugins |
| `vietsub_get_progress` | Yes | Live workflow progress, step, percent/ETA, incremental logs (`after`) |
| `vietsub_list_queue` | Yes | List and filter jobs in `vietsub`, `editor`, or `upload` queues (`q`, `status`, `source`, `offset`, `limit`) |
| `vietsub_get_job` | Yes | Inspect one job and its recorded SQLite steps by `job_id` |
| `vietsub_add_job` | No | Enqueue a video URL into the VietSub queue (optional `lang`, `name`, `channel_preset_id`, `autostart`) |
| `vietsub_start_queue` | No | Start processing queued VietSub jobs |
| `vietsub_run_workflow` | No | Run a single URL workflow (`mode="single"`), enqueue+start (`mode="enqueue"`), or drain queue (`mode="queue"`) |
| `vietsub_retry_job` | No | Re-queue a failed or cancelled VietSub job |
| `vietsub_cancel_workflow` | No | Request cancellation of the running VietSub workflow |
| `vietsub_list_providers` | Yes | List built-in and plugin providers (`ocr`, `asr`, `translation`, `tts`, `source`, `publish`) |
| `vietsub_asr_status` | Yes | Check `faster-whisper` ASR availability and non-sensitive ASR/TTS settings |

## Resources

- `vietsub://status` — System status & queue counts (JSON)
- `vietsub://queue` — VietSub queue snapshot (JSON)
- `vietsub://progress` — Live progress snapshot (JSON)
- `vietsub://providers` — Registered providers & plugins (JSON)

## Example Client Configuration (Stdio)

```json
{
  "mcpServers": {
    "vietsub-studio": {
      "command": "python",
      "args": ["-m", "vietsub.mcp", "--transport", "stdio"],
      "cwd": "C:/path/to/VietSub-Studio"
    }
  }
}
```
