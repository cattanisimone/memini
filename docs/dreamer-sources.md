# Check a document while processing Raw

A capture mentions a handbook page. Dreamer can check whether the procedure changed and cite the page alongside the original account. A search result only helps locate a page. An inaccessible page leaves its status unknown.

## Can Dreamer use my existing connector?

Yes, if the scheduled Claude Code account exposes a compatible Claude.ai connector. Select the [Claude-only route and exact read tools](#use-a-native-claude-code-connector) in the private job settings. Existing [direct MCP endpoints](#connect-a-source) keep working. Checks are off by default.

## Instance policy

Your organization and the instance owner decide which providers, fallback accounts, connectors, collections and operations may handle each kind of evidence. Apply those choices to the scheduled job. For document checks, we recommend a dedicated account, read access to selected collections, and only the search and fetch operations you need. Notion, Google Docs and Confluence are examples. No particular service is required.

Keep each lookup tied to a link or term in the current Raw passage. A result can clarify that passage. A search hit alone cannot establish a fact. When using a document, preserve the original Raw key, the document reference and the observation time together.

| What the installed job supports | Setup |
| --- | --- |
| Standard Dreamer with an eligible Claude.ai connector | [Use the native connector](#use-a-native-claude-code-connector). Pin the existing connector to limit startup to one server. Claude Code keeps the login. |
| A custom launcher that supports native connectors | Use its instance settings and the provider’s permission controls. [Check what the scheduled process loads](#check-native-access) before enabling reads. |
| The standard Memini worker and an existing read-only MCP endpoint | Follow the [endpoint setup](#connect-a-source). The worker handles discovery and reads separately from model inference. |
| Only an interactive chat connection or an older CLI | Continue without that source until the scheduled account can verify permissions and run a test read. |

## Check native access

1. Identify the executable, provider, working directory, account and arguments the scheduler actually uses. An installation can supply its own launcher. Reading the upstream source alone cannot establish which path the job calls.
2. Check which settings apply in that context. For example, Claude Code’s [`.claude/settings.local.json`](https://code.claude.com/docs/en/settings) applies to a project. A job started elsewhere may never load it. If the launcher already accepts a settings path, check which file it passes to the CLI. Keep settings private to the instance and respect managed permissions.
3. Inspect the actual tool names and effective permissions. For a Notion example, look for the connector’s equivalents of `notion-search` and `notion-fetch`. In [Claude Code](https://code.claude.com/docs/en/cli-reference), `--allowedTools` grants approval for named calls. It does not exclude other tools. The `--tools` flag limits built-in tools only. Verify that write operations are unavailable using policy inspection or a synthetic test. Never test a write on a live page.
4. [Verify a read](#verify-a-read) with the same launcher and account the scheduler uses. Confirm that the publisher can validate both citations. If any step is unsupported, record which one failed. A native-only installation needs no new bridge, prefetch process or copied OAuth token.

### What the standard launcher supports today

The [model launcher](../src/secondbrain/dreamer_model.py) still runs without tools in a temporary directory. A project settings file alone cannot enable native MCP. The model can select an opaque candidate ID and a reason. The [worker](../src/secondbrain/dreamer_documents.py) validates the request against the current Raw episode before it sends anything to a reader.

One private source file can describe multiple services. Keep existing entries when adding a source. Each entry uses either direct HTTP or a native connector. A failed lookup never switches transport.

## Connect a source

For a direct endpoint, follow these steps. For a Claude.ai connection, skip to [native setup](#use-a-native-claude-code-connector). Neither option changes the tools exposed by the Memini gateway.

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

## Use a native Claude Code connector

1. Confirm the organization permits scheduled reads. Sign in as the job account with Claude Code and check that its Claude.ai connector is available to that user. Use a trusted account with only the intended collections. Review its hooks and managed settings. For a profile that also has other services, [pin each connector](#pin-one-connector) before testing.
2. Set the following strings in the private job configuration used by the supervisor. When an installation generates that file, persist these options in its configuration source. Choose an allowed model and an absolute path outside the checkout. The [Claude-only route](workers.md#instance-and-provider-settings) requires **both** provider and model. This job never falls back to Codex. Apply the same provider choice to any other job that processes these excerpts.

```json
{
  "BRAIN_DREAM_PROVIDER": "claude",
  "BRAIN_DREAM_MODEL": "opus",
  "BRAIN_DREAM_SOURCES_FILE": "/absolute/private/dream-sources.json",
  "BRAIN_DREAM_RUN_RECEIPTS": "1"
}
```

3. Save the source file under the worker's ownership with mode `0600`. The following example permits a Notion read and a search for the fictional term only when it occurs in Raw. Replace the fictional connector ID and verify the URL against the job account. Check the actual server name, argument names, tool permissions and hostnames. Remove `search` and `terms` for link-only access.

```json
{
  "handbook": {
    "transport": "claude",
    "kind": "documents",
    "server": "claude.ai Notion",
    "connector": {
      "id": "44444444-4444-4444-8444-444444444444",
      "url": "https://mcp.notion.com/mcp"
    },
    "hosts": ["www.notion.so", "app.notion.com", "www.notion.com"],
    "read": {"tool": "notion-fetch", "argument": "id"},
    "search": {"tool": "notion-search", "argument": "query"},
    "terms": ["Aurora manual"]
  }
}
```

4. [Test a read](#verify-a-read) with disposable data. Keep the company account, OAuth credentials and managed policies in Claude Code. Leave global settings, the installed checkout and the scheduler unchanged.

### Pin one connector

For an existing installation, add only the `connector` object above to the private source entry. The ID identifies the connector. It differs from a page ID and from a tool name.

1. In an **already authorized** Claude Code session, locate the exact server in the existing `mcp_status` result. Confirm `source` is `claudeai`, `config.type` is `claudeai-proxy`, and the selected tools are read-only. Use the same account as the job. Avoid starting a new unrestricted session to discover this information.
2. Copy only `config.id` and `config.url` into `connector.id` and `connector.url`. Use the exact reported values. The [Notion MCP URL](https://developers.notion.com/guides/mcp/get-started-with-mcp) is an example. The URL identifies the existing cloud integration. The worker never connects to it directly. Keep the status output private. Never copy tokens, credentials or headers.
3. If the metadata is missing, untrusted or blocked by policy, leave this entry disabled until it can be verified. To disable a source, remove the whole source entry. **Removing just `connector` enables profile discovery.**

| Source settings | Startup and verification |
| --- | --- |
| `server` and `connector` | Claude Code receives `--strict-mcp-config` and a temporary mode-`0600` file with one native `claudeai-proxy` entry. The CLI reports this explicit configuration as `source: dynamic`. The worker requires exactly one server with the configured name, type, ID and URL before sending any argument. A mismatch or failed connection never triggers profile discovery. |
| `server` alone | Older configurations keep profile discovery. Claude Code can start other user servers and cloud connectors, even if the worker never calls them. Only a matching `source: claudeai` may supply a tool. Use this mode only on a profile where startup of every configured service is acceptable. |

Pin every native source when isolation is required. Each selected source gets its own session. The [native reader](../src/secondbrain/dreamer_native.py) sends control requests only, without a model prompt. Both modes retain account and managed settings, require subscription login and `mcp_call_check_permissions_v1`, check read-only annotations and send `mcp_call` with `check_permissions: true` in `dontAsk` mode. It never approves a permission prompt. If an administrator blocks explicit MCP configuration, leave the reference unverified.

The [Claude Agent SDK control protocol](https://www.npmjs.com/package/@anthropic-ai/claude-agent-sdk/v/0.3.353) describes the native cloud transport. Synthetic startup tests on Claude Code 2.1.345 and 2.1.353 checked that unrelated user servers stayed stopped. Verify a real read after upgrades. No new proxy process, SDK package, prefetch job or separate OAuth flow is needed. Other compatible Claude.ai document connectors may use their own exact tool names and single string arguments.

### Notion page links

Use a canonical URL without a query or fragment in Raw. Notion may return the same page at another approved Notion host or append one numeric `?pvs=42` parameter. Dreamer accepts this only on a returned Notion link with a 32-digit hexadecimal page ID. For reads, the ID must match the requested page. The citation keeps the original URL. Search hits lose this parameter before the regular candidate checks. Other queries and fragments remain ineligible.

## Verify a read

1. In a disposable instance, create a fictional capture with a link to a test page on an approved host. For example, “Does the handbook still require two reviewers? https://manual.example.test/release”. Replace the example URL with your test page. Confirm the capture is pending.
2. Use the scheduled launcher’s preview mode with test data and the same permissions. For the standard worker, run `python -m secondbrain.dreamer --dry-run` with the test settings already in the environment. The module does not load a job file on its own. Its dry run skips Git writes but can contact the provider and document service and consume quota.
3. For strict sessions, verify that only the selected server appears and unrelated services show no startup. Check the service log for a read of that page. Tool discovery, a search hit or a successful exit alone cannot confirm a read. If the model needed no lookup, record the result as unverified. A separate capture without an eligible reference should trigger no document call.
4. To check publication, run a normal pass in the disposable instance and inspect the resulting Wiki page for both the Raw key and the dated document citation. Also try an inaccessible page. Its status must stay unknown. Verify denied writes with a synthetic service. Never attempt a live write.
5. For rollback, remove only that entry or unset `BRAIN_DREAM_SOURCES_FILE` for all document checks. Preserve the authorized provider settings.

## What can leave the worker

Both transports use the same Raw and citation rules. Verify the provider’s data handling before using real evidence.

- **Document reads** require an HTTPS URL on an exact allowed host in the current Raw span. Use canonical links without credentials, ports, percent escapes, query strings or fragments. For direct endpoints the default binding is `fetch(id)` with the full URL. Set `id_after` in `read` to a literal path segment to send only the next segment. For example, `"id_after": "d"` selects `ronin` from `/d/ronin/edit`.
- **Document searches** use the configured tool. Direct endpoints default to `search(query)` for a configured literal term present in the span. To also accept short titles between «…» or “…” in that collection, enable `"quoted_titles": true`. Those titles may be private. Leave this off when several collections have different audiences.
- **Public checks** require both an operator-approved literal in `terms` and a matching Raw span. The worker sends the configured term or exact approved URL. It never uses quoted titles for web search. A search can supply up to three candidate HTTPS links on allowed hosts. Links inside fetched content cannot trigger additional reads. Restrict redirects and destination networks on the remote reader as well.
- **Model input** contains only eligible choices, the Raw key and bounded results. The model picks a candidate ID and a reason. The worker fixes the endpoint, tool, credentials and arguments. Only the worker sends the request. Text from external systems remains untrusted.

## Adapter contract

Configure up to six sources in total. For direct endpoints the worker uses [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) over HTTPS with a bearer token. The worker passes the value of the environment variable named in `token_env` to its [MCP client](../src/secondbrain/dreamer_mcp.py). This client cannot perform an interactive OAuth login or refresh a session. Only HTTP on loopback at `127.0.0.1` or `[::1]` can omit the token. HTTP source entries cannot launch commands.

For each matching HTTP server the worker initializes a session, sends the initialized notification and inspects up to three pages of `tools/list`. It accepts protocol dates `2025-11-25`, `2025-06-18` and `2025-03-26`, with JSON or SSE responses. A tool must match the configured name, declare a string input for the selected argument, have all required fields bound and advertise `readOnlyHint: true` without a destructive hint. A usable read is required even for search. Override either binding with `tool`, `argument` and optional `fixed` arguments, for example a space ID.

The worker accepts structured content or text blocks containing text or JSON. A read returns text or an object with `text` and optionally a matching `url`. A search returns a list of objects with `url` or an object with `results`. For nested HTTP responses, set `field` on the binding to a path such as `["data", "body"]`. Incompatible schemas, missing credentials, errors and timeouts provide no evidence. Check the adapter with `python -m pytest -q tests/test_dreamer_documents.py tests/test_dreamer_native.py` using synthetic data.

## Publication and cost

Each pass offers at most 12 initial choices per server. Document reads, searches and Git lookups share three rounds, two requests per round and six calls in total, plus discovery. This permits up to four model turns per attempt before provider fallback. A validation retry can repeat discovery and reads. Each response is limited to 256 KiB and each excerpt to 4,000 characters. Expect additional tokens, latency and external API usage only when configured. Idle review, classification backfill, forgetting and Ideator do not initiate these checks.

The Wiki publisher requires the original Raw key alongside the external citation. It retains the URL, observation time, excerpt fingerprint and origin identifiers. A mutable document may change after the observation. Git revision checks still apply to [project sources](project-sources.md). The worker rejects substantial copied passages and applies typed withdrawal rules to the resource. It creates no Raw copy, new index or job. The existing Indexer sees the cited synthesis on its next run.

With local run receipts enabled, open **Architecture → Memory** or **Deployment**, then **Dreamer → Document checks**. The latest scheduled receipt shows configured transports, strict or profile discovery settings, successful reads, searches with candidates and unavailable checks. The scope describes the configuration. It cannot prove a connection was made. Older receipts lack scope information. Dry runs and backfills do not replace this observation. Use **Monitoring** for an individual run. No receipt or an older receipt gives no evidence of use. Counters include retries and exclude names, terms, document links, credentials and content. Confirm publication from the Wiki citations.
