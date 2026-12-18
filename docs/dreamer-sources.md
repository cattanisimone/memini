# Check a document while processing Raw

A capture mentions a handbook page. The Dreamer can check whether the procedure changed, cite what it found and keep the original account. If the page cannot be opened, its status stays unknown. A search result can help locate the page. Only reading the page supplies evidence.

This feature is optional and disabled by default. It runs during ingestion in the existing worker. The worker discovers tools on the trusted servers configured for that installation. Codex and the Claude fallback keep direct tools, native web search and personal MCP configurations disabled. The public Memini gateway gains no new tools or scopes.

## Connect a source

1. Choose a trusted read-only MCP endpoint for a document collection. Limit its account to material that every Wiki reader and the model provider may see. Keep personal and work configurations separate. Tool annotations alone cannot enforce permissions.
2. Save a private JSON file outside Git, owned by the worker account with mode `0600`. Set `BRAIN_DREAM_SOURCES_FILE` in the Dreamer job to its absolute path. Provide each named token through the private worker environment. Never put secrets in links, fixed arguments or aliases.
3. Start with one fictional capture in a test instance. Run `python -m secondbrain.dreamer --dry-run` with that worker environment. A dry run still performs eligible external reads and model calls. Check the service audit log for the approved operation. A run can legitimately need no lookup. Remove the setting to disable checks.

The following example uses fictional endpoints. Each alias can identify any compatible service, including a bridge to Google Docs, Confluence or Notion. The optional public search server has a separate credential and scope.

```json
{
  "handbook": {
    "kind": "documents",
    "url": "https://bridge.example.test/mcp",
    "token_env": "HANDBOOK_READER",
    "hosts": ["manual.example.test"],
    "read": {"tool": "read_manual", "argument": "ref"},
    "search": {"tool": "find_manual", "argument": "term"},
    "terms": ["Release guide"]
  },
  "standards": {
    "kind": "web",
    "url": "https://public-reader.example.test/mcp",
    "token_env": "PUBLIC_READER",
    "hosts": ["standards.example.test"],
    "terms": ["Aurora format", "https://standards.example.test/aurora"]
  }
}
```

## What can leave the worker

- **Document reads** require an HTTPS URL on an exact allowed host in the current Raw span. Use canonical links without credentials, ports, percent escapes, query strings or fragments. The default binding is `fetch(id)` with the full URL. Set `id_after` in `read` to a literal path segment to send only the next segment. For example, `"id_after": "d"` selects `ronin` from `/d/ronin/edit`.
- **Document searches** default to `search(query)` for a configured literal term present in the span. To also accept short titles between «…» or “…” in that collection, enable `"quoted_titles": true`. Those titles may be private. Leave this off when several collections have different audiences.
- **Public checks** require both an operator-approved literal in `terms` and a matching Raw span. The worker sends the configured term or exact approved URL. It never uses quoted titles for web search. A search can supply up to three candidate HTTPS links on allowed hosts. Links inside fetched content cannot trigger additional reads. Restrict redirects and destination networks on the remote reader as well.
- **Model input** contains only eligible choices, the Raw key and bounded results. The model picks a candidate ID and a reason. The worker fixes the endpoint, tool, credentials and arguments. Only the worker sends the request. Text from external systems remains untrusted.

## Adapter contract

Configure up to six servers. The worker uses [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) over HTTPS with a bearer token. A local bridge on HTTP loopback at `127.0.0.1` or `[::1]` can omit authentication. The worker starts no local commands. For a stdio-only connector, expose a separately managed read-only bridge.

For each matching server the worker initializes a session, sends the initialized notification and inspects up to three pages of `tools/list`. It accepts protocol dates `2025-11-25`, `2025-06-18` and `2025-03-26`, with JSON or SSE responses. A tool must match the configured name, declare a string input for the selected argument, have all required fields bound and advertise `readOnlyHint: true` without a destructive hint. A usable read is required even for search. Override either binding with `tool`, `argument` and optional `fixed` arguments, for example a space ID. Use `"search": null` for direct links only.

The worker accepts structured content or text blocks containing text or JSON. A read returns text or an object with `text` and optionally a matching `url`. A search returns a list of objects with `url` or an object with `results`. For nested responses, set `field` on the binding to a path such as `["data", "body"]`. Incompatible schemas, missing credentials, errors and timeouts provide no evidence. Check the adapter with `python -m pytest -q tests/test_dreamer_documents.py` using synthetic data.

## Publication and cost

Each pass offers at most 12 initial choices per server. Document reads, searches and Git lookups share three rounds, two requests per round and six calls in total, plus discovery. This permits up to four model turns per attempt before provider fallback. A validation retry can repeat discovery and reads. Each response is limited to 256 KiB and each excerpt to 4,000 characters. Expect additional tokens, latency and external API usage only when configured. Idle review, classification backfill, forgetting and Ideator do not initiate these checks.

The Wiki publisher requires the original Raw key alongside the external citation. It retains the URL, observation time, excerpt fingerprint and origin identifiers. A mutable document may change after the observation. Git revision checks still apply to [project sources](project-sources.md). The worker rejects substantial copied passages and applies typed withdrawal rules to the resource. It creates no Raw copy, new index or job. The existing Indexer sees the cited synthesis on its next run.

In **Architecture → Memory** or **Deployment**, open **Dreamer → Document checks** to see the outbound request and returned excerpt. This describes the optional flow. Verify actual usage in the approved service and the resulting citations.
