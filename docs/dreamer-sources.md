# Check a document while processing Raw

A capture mentions a handbook page. Dreamer can check whether the procedure changed and cite the page alongside the original account. A search result only helps locate a page. An inaccessible page leaves its status unknown.

## Can Dreamer use my existing connector?

It depends on how your instance starts Dreamer. For example, a successful Notion read in Claude Code proves that the connector works in that session. Check the scheduled job before deciding whether it needs any configuration.

## Instance policy

Your organization and the instance owner decide which providers, fallback accounts, connectors, collections and operations may handle each kind of evidence. Apply those choices to the scheduled job. For document checks, we recommend a dedicated account, read access to selected collections, and only the search and fetch operations you need. Notion, Google Docs and Confluence are examples. No particular service is required.

Keep each lookup tied to a link or term in the current Raw passage. A result can clarify that passage. A search hit alone cannot establish a fact. When using a document, preserve the original Raw key, the document reference and the observation time together.

| What the installed job supports | Setup |
| --- | --- |
| An existing launcher that explicitly supports the provider’s native connectors | Use its instance settings and the provider’s permission controls. [Check what the scheduled process loads](#check-native-access) before enabling reads. |
| The standard Memini worker and an existing read-only MCP endpoint | Follow the [endpoint setup](#connect-a-source). The worker handles discovery and reads separately from model inference. |
| Only a chat client connection with the standard launcher | The current launcher cannot use that connection. If native access is required, report the limitation and continue ingestion without that source. |

## Check native access

1. Identify the executable, provider, working directory, account and arguments the scheduler actually uses. An installation can supply its own launcher. Reading the upstream source alone cannot establish which path the job calls.
2. Check which settings apply in that context. For example, Claude Code’s [`.claude/settings.local.json`](https://code.claude.com/docs/en/settings) applies to a project. A job started elsewhere may never load it. If the launcher already accepts a settings path, check which file it passes to the CLI. Keep settings private to the instance and respect managed permissions.
3. Inspect the actual tool names and effective permissions. For a Notion example, look for the connector’s equivalents of `notion-search` and `notion-fetch`. In [Claude Code](https://code.claude.com/docs/en/cli-reference), `--allowedTools` grants approval for named calls. It does not exclude other tools. The `--tools` flag limits built-in tools only. Verify that write operations are unavailable using policy inspection or a synthetic test. Never test a write on a live page.
4. [Verify a read](#verify-a-read) with the same launcher and account the scheduler uses. Confirm that the publisher can validate both citations. If any step is unsupported, record which one failed. A native-only installation needs no new bridge, prefetch process or copied OAuth token.

### What the standard launcher supports today

The [model launcher](../src/secondbrain/dreamer_model.py) uses a temporary working directory. Codex ignores user configuration and disables native web search. The Claude fallback uses [safe mode](../src/secondbrain/dreamer_subscriptions.py), an empty strict MCP configuration and an explicit `--disallowedTools "mcp__*"` rule. A project settings file alone cannot enable native MCP in this launcher. These are implementation limits of the shipped launcher. [Check the provider and fallback](workers.md#instance-and-provider-settings) for your installation.

The optional [worker client](../src/secondbrain/dreamer_documents.py) discovers tools only on the servers listed in `BRAIN_DREAM_SOURCES_FILE`. That file configures direct endpoint access. It cannot enable a connector inside Claude Code. Checks are off by default. Keep existing sources intact when assessing a new one.

## Connect a source

These steps apply only to the standard worker’s MCP endpoint client. Skip this section when assessing a native connector. This client checks references during ingestion without importing the workspace or changing the tools exposed by the Memini gateway.

1. Confirm that the scheduled worker has read-only access to the intended collection. Limit it to material that all Wiki readers and the configured model providers may see. Keep personal and work accounts separate. Tool annotations alone cannot enforce permissions.
2. Save a private JSON file outside Git, owned by the worker account with mode `0600`. Set `BRAIN_DREAM_SOURCES_FILE` in the Dreamer job to its absolute path. Provide each named token through the private worker environment. Never put secrets in links, fixed arguments or aliases.
3. Match the names and arguments to the tools advertised by the server. Set `"search": null` for direct links only. [Test the configuration](#verify-a-read) before scheduling.

These are fictional services. The `url` points to the MCP server. The `hosts` list names the websites that hold the documents. Keep just `handbook` for document checks alone. The optional `standards` entry enables a separate public source with its own credential and approved terms.

```json
{
  "handbook": {
    "kind": "documents",
    "url": "https://reader.example.test/mcp",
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

## Verify a read

1. In a disposable instance, create a fictional capture with a link to a test page on an approved host. For example, “Does the handbook still require two reviewers? https://manual.example.test/release”. Replace the example URL with your test page. Confirm the capture is pending.
2. Use the scheduled launcher’s preview mode with test data and the same permissions. For the standard worker, run `python -m secondbrain.dreamer --dry-run` with the test settings already in the environment. The module does not load a job file on its own. Its dry run skips Git writes but can contact the provider and document service and consume quota.
3. Check the service log for a read of that page. Tool discovery, a search hit or a successful exit alone cannot confirm a read. If the model needed no lookup, record the result as unverified. A separate capture without an eligible reference should trigger no document call.
4. To check publication, run a normal pass in the disposable instance and inspect the resulting Wiki page for both the Raw key and the dated document citation. To disable a native connector, use the instance’s permission controls. To disable one direct endpoint, remove its entry from the worker file. Unsetting the file variable disables all direct endpoint checks.

## What can leave the worker

The rules and limits below describe the standard worker client. For a native connector, verify what the provider actually sends and enforces before using real evidence.

- **Document reads** require an HTTPS URL on an exact allowed host in the current Raw span. Use canonical links without credentials, ports, percent escapes, query strings or fragments. The default binding is `fetch(id)` with the full URL. Set `id_after` in `read` to a literal path segment to send only the next segment. For example, `"id_after": "d"` selects `ronin` from `/d/ronin/edit`.
- **Document searches** default to `search(query)` for a configured literal term present in the span. To also accept short titles between «…» or “…” in that collection, enable `"quoted_titles": true`. Those titles may be private. Leave this off when several collections have different audiences.
- **Public checks** require both an operator-approved literal in `terms` and a matching Raw span. The worker sends the configured term or exact approved URL. It never uses quoted titles for web search. A search can supply up to three candidate HTTPS links on allowed hosts. Links inside fetched content cannot trigger additional reads. Restrict redirects and destination networks on the remote reader as well.
- **Model input** contains only eligible choices, the Raw key and bounded results. The model picks a candidate ID and a reason. The worker fixes the endpoint, tool, credentials and arguments. Only the worker sends the request. Text from external systems remains untrusted.

## Adapter contract

Configure up to six servers. The worker uses [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) over HTTPS with a bearer token. The worker passes the value of the environment variable named in `token_env` to its [MCP client](../src/secondbrain/dreamer_mcp.py). This client cannot perform an interactive OAuth login or refresh a session. Only HTTP on loopback at `127.0.0.1` or `[::1]` can omit the token. The worker starts no local commands.

For each matching server the worker initializes a session, sends the initialized notification and inspects up to three pages of `tools/list`. It accepts protocol dates `2025-11-25`, `2025-06-18` and `2025-03-26`, with JSON or SSE responses. A tool must match the configured name, declare a string input for the selected argument, have all required fields bound and advertise `readOnlyHint: true` without a destructive hint. A usable read is required even for search. Override either binding with `tool`, `argument` and optional `fixed` arguments, for example a space ID.

The worker accepts structured content or text blocks containing text or JSON. A read returns text or an object with `text` and optionally a matching `url`. A search returns a list of objects with `url` or an object with `results`. For nested responses, set `field` on the binding to a path such as `["data", "body"]`. Incompatible schemas, missing credentials, errors and timeouts provide no evidence. Check the adapter with `python -m pytest -q tests/test_dreamer_documents.py` using synthetic data.

## Publication and cost

Each pass offers at most 12 initial choices per server. Document reads, searches and Git lookups share three rounds, two requests per round and six calls in total, plus discovery. This permits up to four model turns per attempt before provider fallback. A validation retry can repeat discovery and reads. Each response is limited to 256 KiB and each excerpt to 4,000 characters. Expect additional tokens, latency and external API usage only when configured. Idle review, classification backfill, forgetting and Ideator do not initiate these checks.

The Wiki publisher requires the original Raw key alongside the external citation. It retains the URL, observation time, excerpt fingerprint and origin identifiers. A mutable document may change after the observation. Git revision checks still apply to [project sources](project-sources.md). The worker rejects substantial copied passages and applies typed withdrawal rules to the resource. It creates no Raw copy, new index or job. The existing Indexer sees the cited synthesis on its next run.

In **Architecture → Memory** or **Deployment**, open **Dreamer → Document checks** to see the outbound request and returned excerpt. This describes the optional flow. Verify actual usage in the approved service and the resulting citations.
