# OpenClaw

The sample launch agent uses `/Users/example-user`. Replace it and all absolute path placeholders with paths on your machine. Keep the resulting file outside this checkout.

OpenClaw uses the remote `brain` MCP server for recall. A separate local bridge copies visible conversation text into the shared capture queue. Capture runs outside the agent turn and makes zero model calls.

## Recall

Merge [openclaw.example.json](openclaw.example.json) into the Gateway configuration. Replace the example MCP URL. Use a read credential with `brain:read`. The client filter exposes wiki search and fetch plus any available project read tools.

```sh
openclaw mcp login brain
openclaw mcp doctor brain --probe
```

Discovery, Streamable HTTP and OAuth use the native MCP client. [OpenClaw MCP](https://docs.openclaw.ai/tools/mcp) · [Workspace skills](https://docs.openclaw.ai/tools/skills)

## Passive capture

1. Install the project in a local Python environment as described in the [shared integration guide](../README.md). Use the same interpreter for the bridge and capture worker.
2. Choose `--discover-direct AGENT` for ongoing capture of directly routed DMs and direct Control UI conversations. Use repeatable `--session KEY` for exact durable sessions. The first run imports available history for each selected conversation. Following runs collect new turns automatically.
3. Put the bridge state directory in `roots.openclaw` in the shared worker's private config. Set `BRAIN_CAPTURE_STATE_DIR` to the same worker queue directory for both processes. Only the worker needs the `brain:capture` credential.
4. Run the bridge under the local account with access to the selected Gateway sessions. Both selection modes can be combined. The example uses the OpenClaw CLI from that account's `PATH`.

```sh
/absolute/venv/bin/python -I integrations/openclaw/bridge.py \
  --discover-direct main \
  --state-dir "$HOME/.local/state/memini/openclaw-visible"
```

[The LaunchAgent template](io.memini.openclaw-bridge.plist.example) runs one pass every two minutes. Replace its absolute paths, agent ID and CLI search path before loading it. Keep the shared drain worker running separately. A reset of an enrolled key follows its new physical session automatically.

Discovery pages through `sessions.list` for a named agent. Each pass considers at most 12 roster rows and saves the next offset. New DMs and direct UI conversations enter on a later pass. Group/channel routes, delegated work, automation, incognito and mixed main/global routes are skipped. The bridge checks route metadata again before importing. A shared routing key such as `agent:main:main` requires explicit enrollment. List order follows recent updates, so busy rosters can take several passes. [Gateway roster filters](https://docs.openclaw.ai/gateway/protocol/rpc-session-control) · [Upstream direct-message classifier](https://github.com/openclaw/openclaw/blob/fc658b68aa7eb29a73cf587a423fcbc8e0ce4fe3/extensions/memory-core/src/session-search-visibility.ts)

## Data path

| Step | Behavior |
| --- | --- |
| Read | `openclaw gateway call chat.history` reads the Gateway's display projection. The bridge checks an opaque delta cursor once per enrolled key. It never prompts the agent. |
| Recover history | First run and cursor reset walk the current retained branch backwards by page, then emit rows in chronological order. Oversize message references use `chat.message.get`. |
| Select text | Only user and assistant display text survives. Tool bodies, structured thinking, pending input, in-flight drafts, media and session metadata do not enter the mirror. Incognito keys are rejected. |
| Persist | Each logical key has a private cursor database. Each physical session has a mode-0600 JSONL mirror. Stable message IDs and content digests deduplicate replay and preserve changed visible text. |
| Deliver | Pending bytes and their cursor commit together. The same bytes can be rewritten at the same offset after a crash. A successful local enqueue registers the mirror with the shared worker. The worker sends raw conversation batches over MCP. |

An exact quiet session costs one local Gateway CLI call per polling interval. Discovery adds a roster read and can request session details when history omits routing facts. Initial import and catch-up can read several pages. History already purged from OpenClaw cannot be recovered. An unavailable full message or an incompatible Gateway response leaves a retryable pass. Gateway stores can differ by version. This bridge relies on the documented cursor-enabled RPC, with no dependency on OpenClaw's internal SQLite tables or JSONL archive layout. [Gateway history contract](https://docs.openclaw.ai/gateway/protocol/rpc-session-control) · [Pinned upstream message projection](https://github.com/openclaw/openclaw/blob/fc658b68aa7eb29a73cf587a423fcbc8e0ce4fe3/src/gateway/session-transcript-message.ts) · [OpenClaw session storage](https://docs.openclaw.ai/concepts/session)

The mirror holds conversation text on disk. Keep its root private and outside any Git checkout. Stopping the bridge stops new imports. The shared worker can still drain registered bytes. Preserve local state until outstanding captures are acknowledged.

## Offline verification

```sh
PYTHONPATH=src python -m unittest discover -s tests -p test_openclaw_capture.py -v
```

The [fixture](fixtures/gateway-history.json) contains invented display rows in the upstream tail, older-page and delta shapes. Tests cover discovery of new DMs, rejection of shared routes, replay, physical-session rollover, retries, filtering and oversize messages. A CLI smoke test uses a fixture Gateway executable. A separate integration test sends real HTTP requests to a loopback MCP stub through the production capture worker. Neither smoke test needs a live account.
