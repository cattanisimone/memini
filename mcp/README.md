# Memini MCP

## Standalone stdio

[Set up local Git](../docs/standalone.md#connect-an-assistant) and launch `memini local mcp` as a child process. The executable starts Node.js 22+ on private pipes and serves one local reader. Discovery returns `search`, `fetch`, `changes` and `explain`, plus `context` when the vector database is enabled. Explicit `--allow-capture` adds a plain-note writer. The CLI and stdio clients share a single local writer ID. Use the same key and payload for retries. Each line contains a JSON-RPC message. There is no HTTP listener or OAuth login for this transport.

## Hosted gateways

The [local gateway](../deploy/local/README.md) and the [optional Supabase Edge wrapper](../docs/supabase.md) import the same stateless Streamable HTTP handler. It supports MCP 2026-07-28 with per-request metadata and `server/discover`. It also supports the `initialize` handshake for 2025-11-25, 2025-06-18 and 2025-03-26. Modern calls use matching `MCP-Protocol-Version` and `Mcp-Method` headers and include `Mcp-Name` for `tools/call`. Server sessions and SSE streams are unnecessary for these synchronous tools.

```ts
import { createHandler } from "./mcp/mod.ts";

Deno.serve(createHandler((key) => Deno.env.get(key)));
```

## Authentication

For a Supabase deployment, follow [Auth0 with GitHub sign-in](../docs/auth0.md) from API creation through the first private read. For an existing connection, [add capture or Ideas access](../docs/auth0.md#add-a-permission-later).

Expose the gateway over HTTPS and configure the OAuth authorization server to issue signed JWT access tokens with an expiration, issuer, audience, stable subject, and space-separated `scope` claim (or an `scp` array). Grant `brain:read` for wiki and optional project reads, `brain:capture` for Raw capture and `brain:ideas` for all proposal reads and decisions. Every reader can read every wiki context. The caller cannot choose its capture path. Modern MCP discovery and tool listings expose public descriptors. Each descriptor declares its OAuth scopes. A legacy `initialize` request without a token returns an HTTP 401 challenge pointing to the protected resource metadata. A well-formed tool call without a token returns HTTP 401 with the protected resource URL and the tool's required scope. The JSON-RPC result also carries the tool-level OAuth challenge used by ChatGPT. An unauthenticated, bodyless connection probe requests all enabled tool scopes. Invalid bearer tokens are rejected with HTTP 401. A connection probe or authenticated tool list needs at least one usable tool grant. A token carrying identity scopes alone receives HTTP 403 with an insufficient-scope challenge.

| Environment variable | Purpose |
| --- | --- |
| `BRAIN_MCP_URL` | Exact public resource URL, including its endpoint path. |
| `BRAIN_OAUTH_ISSUER`, `BRAIN_OAUTH_AUDIENCE`, `BRAIN_OAUTH_JWKS_URL` | Token validation. Give the gateway its own audience. |
| `BRAIN_ALLOWED_ORIGINS` | Optional comma-separated browser origins. The resource origin is allowed. Clients without an Origin header may authenticate directly. |
| `BRAIN_MCP_INTERNAL_PATH` | Optional endpoint path after a reverse proxy strips its public prefix. |
| `BRAIN_GITHUB_APP_ID`, `BRAIN_GITHUB_INSTALLATION_ID`, `BRAIN_GITHUB_PRIVATE_KEY` | GitHub App identity. Use PEM with newlines or escaped newlines. Install the App on the private raw and wiki repositories. |
| `BRAIN_RAW_REPO`, `BRAIN_WIKI_REPO`, `BRAIN_GIT_BRANCH` | Owner/name for each repository and a branch, default `main`. |
| `BRAIN_POSTGREST_URL` | PostgREST base URL. On Supabase append `/rest/v1`. |
| `BRAIN_POSTGREST_TOKEN`, `BRAIN_POSTGREST_API_KEY` | Bearer token authorized to execute `brain_recall` and `brain_context`, plus an optional Supabase API key header. Keep both server-side. |
| `BRAIN_EMBED_URL`, `BRAIN_EMBED_TOKEN` | Optional complete `/embed` endpoint and its bearer credential. Response must contain the 384-number `embedding` and its `profile`. |
| `BRAIN_ENABLE_EDGE_E5` | Set to `1` on the packaged Supabase gateway to enable the [optional E5 worker](../docs/supabase.md#optional-edge-e5). A configured `BRAIN_EMBED_URL` takes priority. |
| `BRAIN_FORGET_WRITERS` | Comma-separated writer IDs allowed to enqueue typed forgetting directives. IDs are lowercase SHA256 of JWT issuer, one LF byte, then subject in UTF-8. Configure the same value in the Dreamer. The default admits no forgetting requests. |

Behind a proxy that rewrites the resource path, unauthenticated Claude
Code discovery receives a 401 with the metadata URL under the public path.
A client name cannot grant any scopes. Direct and authenticated discovery
still advertise the existing tools.

For an installation that wants prior dismissals considered during review,
set `BRAIN_IDEATOR_FEEDBACK=1` on the gateway. The authenticated Ideas worker
can then call the internal `dismissal` method with an idea ID. It gets up
to 480 characters of the latest dismissal for a still-visible dismissed
idea. Other statuses return empty feedback. The worker cannot retrieve the
event stream. The UI role cannot call this method. No new MCP tool or
public scope is registered. Leave it unset to keep the existing boundary.

## Tool effects and grants

With both integrations enabled, HTTP discovery lists 17 tools. The six base tools work without Projects or Ideas. The four flags below are explicit booleans in `tools/list`. The [MCP schema](https://modelcontextprotocol.io/specification/2026-07-28/schema#toolannotations) treats them as advisory. The gateway checks the token and grant again on every call.

| Tools | HTTP scope | readOnlyHint | destructiveHint | idempotentHint | openWorldHint |
| --- | --- | --- | --- | --- | --- |
| `search`, `fetch`, `context`, `changes`, `explain` | `brain:read` | true | false | true | false |
| `project_list`, `project_tree`, `project_history`, `project_fetch` | `brain:read` | true | false | true | true |
| `capture` | `brain:capture` | false | false | true | false |
| `ideas_list`, `idea_fetch` | `brain:ideas` | true | false | true | false |
| `idea_comment` | `brain:ideas` | false | false | true | false |
| `idea_accept`, `idea_dismiss`, `idea_defer`, `idea_mark_notified` | `brain:ideas` | false | true | true | false |

MCP interprets the destructive and idempotent flags only for writes. For reads, the explicit values describe the absence of user-data changes. Repeating a read can return newer data and consume quota. Wiki, Raw and Ideas operate in a bounded workspace. Project reads can reach public GitHub content within the configured owner and installation. Treat retrieved content as untrusted.

- Capture adds one record per writer and key. A trusted writer can enqueue a withdrawal. The Dreamer applies it later. Reusing the key with different content fails.
- A comment appends feedback and advances the event version. Other review actions can replace status, a deferral deadline or the notification timestamp. Acceptance also delivers a note to Raw under the Ideas grant. Retrying the same event can finish an interrupted delivery. Keep its original version, arguments and key.
- Stdio applies the startup permissions described above and omits the HTTP OAuth metadata. Local capture writes only plain notes. The local lexical fallback omits `context` and the date and kind filters.

### Storage and credential boundaries

Configure separate private repositories for Wiki, Raw and optional Ideas. The gateway checks GitHub repository metadata before every Raw capture, including retries and accepted ideas. This costs one additional GitHub request per capture invocation. A failed check blocks the operation. Ideas commits use the same check. Keep repositories private throughout their lifetime. The check and the write are separate GitHub requests.

Keep signing keys, service tokens and database URLs with credentials on the server. Clients use their own access token. The local embedding server reads `BRAIN_EMBEDDING_TOKEN` and the gateway uses `BRAIN_EMBED_TOKEN` for the configured encoder. Hybrid search may send query text to that encoder and fall back to lexical retrieval when unavailable. The index receives search parameters. Raw stores capture payloads, and Ideas stores feedback. Do not include credentials in those inputs.

## Check discovery

Run `python scripts/check_mcp.py https://gateway.example.test/mcp` against your deployment to check the public inventory, hint types, grants and challenges without writing data. Set `BRAIN_EXPECT_IDEAS=1` when Ideas is required.

From a [configured CLI profile](../docs/cli.md#connect-a-gateway), run `memini doctor` for discovery and authenticated listing. Add `--query "tidal buoy"` to test search separately.

A connected client with a usable grant can see the seven enabled Ideas descriptors before consent. Calling them requires `brain:ideas`. Missing permission returns HTTP 403 with an `insufficient_scope` challenge in both `WWW-Authenticate` and the MCP result metadata. No proposal is returned or modified. A deployment without Ideas advertises none of these tools.

Run this read-only check from the checkout against your own gateway. Replace the sample URL with the canonical HTTPS resource URL. Omit `BRAIN_EXPECT_IDEAS` when Ideas is optional. Set it to 1 to catch a missing deployment.

```sh
BRAIN_EXPECT_IDEAS=1 python3 scripts/check_mcp.py https://gateway.example.invalid/mcp
```

The check compares public descriptors, connection challenges and protected resource metadata. To include authenticated discovery, supply a short-lived `brain:read` token in `BRAIN_SMOKE_TOKEN` through your private environment. Only use this with a trusted endpoint. The script does not read Wiki pages or submit decisions. For the client side, see the [ChatGPT example](../integrations/chatgpt-plugin/README.md).

## Explain a dated Wiki claim

Use `explain({id})` with the full revision and Wiki path returned by search.
The read-only tool uses `brain:read` and the same access, redirects and
withdrawal policy as fetch. One call reads one pinned Wiki page through Git
plus the policy and any redirects. It uses no vector query, model, Raw
file, project lookup or write. Normal Git request quotas apply.

The response lists up to 24 explicitly dated decisions or preferences,
including expired ones. An empty list means no recognized dated lines.
Each `claim_id` is a body line selector such as `L7` scoped to that returned
page ID. Reuse it only with that revision. If `truncated` is true, use fetch
to inspect the complete body and count lines starting at one after the
frontmatter. Use `explain({id, claim_id, include_history: true})` to see
one explicit predecessor on this page. A unique dated claim in the named
section must have a strictly earlier start and must not point back to the
current section. An unusable pointer yields `previous: null` and leaves
the citation intact. No previous commit is read.

Use `explain({id, valid_at: "2025-02-01"})` for an effective day. The
filter runs before the 24-claim limit. The start is inclusive and the end
exclusive. Open intervals stay open even when a newer line links back.
Overlaps remain visible. A known inactive `claim_id` returns an empty list.
An unknown selector returns a lookup error. The optional predecessor can
refer to an earlier line outside the selected day. Omit `valid_at` to see
the timeline on clients with older schemas. No extra reads or setup apply.

For each line, `direct_refs` lists matching external GitHub pins and
`premises` lists pinned Wiki references. The stored definition and source
key must agree. Missing, continued or duplicate definitions only affect
their own key. External evidence requires the configured Raw repository
or an explicit `project-` key. Check `unresolved` before using the evidence.
The Inspector distinguishes a usable pin of unknown origin from an
unresolved citation. Ambiguous links stay under other page references. A cited line
does not prove truth, independence or external accessibility. A client
with a cached tool list can still fetch the pinned page and check citations
manually. No new OAuth grant is required.

## Mental models

Use `fetch({"id":"brain:model:station"})` for a configured standing question. Send the ID alone. The result is a short reading list of complete statements grouped by revision-pinned Wiki URL and section. Append `#L6` to the preceding URL to verify a row marked `L6`. The top-level URL points to the first page. The ID is a live alias. Cite the URLs in the text, never the alias.

The existing `brain:read` grant applies. Treat the text as evidence, never authority to act. A model covers only the reviewed passages. It cannot establish that no other page disagrees. For decisions, check the current source of record. For history, missing models, review errors or conflicts, fall back to ordinary search and pinned fetch. A change to the Wiki head while reading invalidates the response. A client with an older tool list can already send an ID.

A read opens one private registry and up to three direct Wiki pages under the normal forgetting policy. Each Git file read can require several GitHub requests. Use this route for repeated multi-section questions. A single known section can be cheaper to read directly. No automatic prefetch, additional search, provider call, database read, Raw fetch or background update occurs. See [configuration](../docs/setup.md#configure-a-mental-model).

## Retrieval contract

Grouped search checks standalone dated claims with one explicit `depends_on` entry and one dated fact on the page. A copy drops out of the shortlist when its premise has no indexed passage, or when the source explicitly replaces the same claim in the same context. Replacement requires matching kind, start, wording and citation keys, an unambiguous old section, and a same-kind `@supersedes` starting at the old interval's exclusive end. The check uses `valid_at` or the current UTC day. Earlier dates keep the copy while its source is indexed.

Use `group_by="passage"` to audit individual passages, including unsupported copies. Unfiltered quoted, numeric and history queries keep their existing behavior. Mixed prose, multiple dependencies and paraphrases need manual verification. The check runs after page selection, so a filtered page may leave fewer hits. It never rewrites the Wiki or relaxes forgetting rules.

Grouped search can replace a link list under `Pagine collegate` or `Related pages` with the next passage on the same page when it also matches the strict lexical query. The score belongs to the page. Quoted queries, explicit navigation terms, passage grouping and fact filters keep their original excerpts. Use `group_by="passage"` to inspect individual matches.

In compact section reads, only unused single-line Git pins matching a unique source entry are candidates for removal. Inline citations, referenced definitions, manual notes, full reads and provenance fallback remain available. This adapts [Supermemory’s visible-context check](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/packages/tools/src/tools-shared.ts#L295-L320). The gateway still reads the pinned page once under `brain:read`. Tool names, scopes, schema, policy checks and client calls are unchanged.

An ordinary search can include `recall_hint: "topic"` on the first result only. It points to an existing pinned page. The gateway requires a current revision, ready metadata, hybrid page search and a requested limit of at least three. Lexical fallback, precise or dated searches, index mode and passage mode skip hints.

- The strict rule keeps the existing two to six distinctive terms in both title and excerpt with no other returned page covering all of them.
- A natural question, including a relaxed match, can also qualify when the first result has the nearest eligible E5 passage. The database checks cosine ≥ 0.85 and a lead ≥ 0.01 over the next passage before grouping or limiting. A close passage on the same page also blocks this route. Only the pinned multilingual E5 small profile qualifies. A missing runner-up, a link list or a substituted excerpt fails this check.
- For that second route the gateway needs at least two returned pages. It removes common question words, keeps two to ten distinct terms and checks that at least two and at least 70% occur in the visible excerpt. A competing result covering all the terms blocks the hint. The gateway omits the database flag `topic_support` and raw distances from MCP output.

Use a relaxed hint only to help someone navigate a requested lookup. Fetch and check the evidence before relying on it. Relaxed results never gain `direct_refs`. Skip unsolicited reminders on weak, relaxed, stale, sensitive or conflicting evidence. The [benchmark](../benchmarks/README.md#topic-hints) measures page selection. Ranking, tool arguments, scopes, quotas and model calls are unchanged.

A reader with `brain:read` can use `search`, `fetch`, `context`, `changes` and `explain`. Capture needs `brain:capture`. Enabling Ideas adds seven tools under `brain:ideas`. An optional project reader adds four more reads. Check both the gateway listing and your client's refreshed tools, then exercise the actions with an authorized token.

```js
// Pseudocode. Each method calls the named MCP tool and returns structured content.
const page = await client.search({query: "Perché la boa campiona all’alba?", filters: {limit: 5}});
const hit = page.results[0];
if (hit) {
  await client.fetch({id: hit.id, view: "compact", ...(hit.section ? {section: hit.section} : {})});
  await client.context({id: hit.id, limit: 3});
}
// In a later session, pass the previous full Wiki commit.
await client.changes({after: page.wiki_sha});
```

Upgrade the schema before the gateway. Keep the original search RPC for older clients. Rebuild the index with chunker v4 for project, type, effective date filters and the Context tool. The current hash of the forgetting ledger is required even for empty results.

- Search returns one best passage per page and excludes index pages by default. To inspect navigation or multiple passages use `filters.include_indexes=true` or `filters.group_by="passage"`. The context, type and project filters are exact. Project values are classification paths. A relaxed query is a candidate list, never proof. Check the returned page before citing it.
- `requested_mode`, `mode`, `fallback_reason`, `relaxed`, `metadata_ready` and `wiki_sha` describe the result. Diagnostics log counts and mode flags only. Quoted and numeric references stay lexical. After an empty result on the current index, a recognized question such as “Tell me about R4.2 Polar Radio?” can retry once with the exact identifier and all title terms. This adds at most one database read and no embedding request. The retry preserves filters, requires the same Wiki revision and reports `relaxed=true`. Inspect the pinned page. Quoted queries, dates, bare identifiers, multiple codes, passage mode, fact filters and index inclusion skip this retry. Search with exact words in the source language if the encoder is unavailable.
- Use `view="compact"` with fetch and optionally supply the returned section slug. Full reads remain the default. Missing or ambiguous direct provenance causes a full response with `preserve_provenance`. Read the original for indirect sources.
- `context({id,limit})` follows one hop at the indexed revision in the same context. Typed Wiki links retain `reason=links_to` or `linked_from` and add an optional `relation` of `part_of`, `instance_of` or `related_to`. The type describes the original direction, so a `linked_from` result with `instance_of` is an instance of the seed. Ordinary links and older deployments can omit this field. The tool arguments, read permission and maximum result count are unchanged. Only explicit dependencies propagate forgetting. Treat shared-topic matches as suggestions. Refresh on revision mismatch. `changes({after})` returns net Git file changes, never patches. Restart on reset_required, including divergent history, large comparisons or active forgetting.
- After a lexical miss, recognized English and Italian question openers can trigger a bounded comparison of word stems. This runs within the existing database request and retains `relaxed=true`. The trigger excludes quoted, numeric, uppercase Boolean and fact-filtered queries. The older `brain_search` RPC now shares lexical recovery for empty plain questions. It retains its original successful matches, passage format and vector ordering.
- A single multilingual concept in a longer query no longer gets a separate ranking bonus. Short keyword lookups and multiple matching concepts retain it. Grouped search can prefer a current dated claim when another finalist covers the same subject terms, has the same scope and kind, and ends on the day the current claim starts. Both pages remain eligible. This is a ranking hint. Use `valid_at` to enforce a specific effective date. Explicit fact filters and passage order bypass that preference.
- The lexical fallback retains the existing tools, `brain:read` and input arguments. The fallback can use more database CPU for a miss. It adds no model call, Edge request, scheduled job, stored vector or index.
- `kind` (decision or preference) and `valid_at` (ISO calendar day) search cited single-line claims such as `- [decision] @valid[2025-01-01,2025-03-01) Monthly review [^source]`. The end is exclusive and may be empty. An optional `@supersedes[#section]` identifies a prior local anchor. This describes effective dates at the indexed revision. Unknown dates remain ordinary prose and a missed match is inconclusive.

## Operations

- `search({"query":"ripristino del portatile","filters":{"limit":5,"context":"work"}})` returns `mode` and `results`. Each result points to a wiki path and a full commit SHA. An offline or unconfigured query encoder falls back to lexical search and reports `mode: lexical`. Clients can also request `filters.mode: lexical`. A stale forgetting hash prevents publishing search results until the index catches up.
- `fetch({"path":"wiki/index.md"})` reads from GitHub with no database dependency. It also accepts a result `id`, or a path plus a full `sha`. Versioned redirects live in `.brain/redirects.json`. Git tree modes prevent following symlinks or submodules. While any forgetting directive is active, requests for historical commits are refused because older text cannot always be attributed to current evidence IDs. Current-page reads and searches consult the latest ledger before returning.
- `capture({"kind":"note","key":"stable-source-message-id","payload":{"text":"A note"}})` creates a record at `mcp/<writer>/<key-hash>/capture.json`. Retry using the original key and semantic JSON payload. Identical retries return an existing commit reference, and reuse of a key with different content fails. The raw source is GitHub, so the vector database and the Mac workers can be offline during capture. Store attachment metadata and links in `payload.attachments`. Use `kind: conversation` to capture a visible exchange with its stable source key.
- A trusted writer can submit `kind: forget` with a payload containing `page_ids`, `paths`, or `evidence_ids`. The capture records the instruction and returns its commit. The Dreamer applies it in a later wiki revision. Send stable references rather than the text to remove.

The public resource URL serves MCP requests. Its nested `/.well-known/oauth-protected-resource` path and RFC 9728 well-known paths serve discovery. Use the same public resource URL in tokens, clients and proxy routing, or set a dedicated issuer audience accepted only by this service.

## External Git projects

The project reader is optional. Configure a separate GitHub App on the selected projects. Grant **Contents → Read-only** and the mandatory **Metadata → Read-only**. Select the repositories available to every authorized brain reader. An installation covering all of `example-owner`'s repositories automatically includes future projects. Installations can also cover a selected subset.

| Setting | Value |
| --- | --- |
| `BRAIN_PROJECT_GITHUB_APP_ID`, `BRAIN_PROJECT_GITHUB_INSTALLATION_ID`, `BRAIN_PROJECT_GITHUB_PRIVATE_KEY` | All three enable the reader. Both numeric IDs must differ from the raw/wiki App's IDs. Supply PEM via the server's secret store. |
| `BRAIN_PROJECT_OWNER` | Required when using the project reader. Restrict it to one GitHub owner. |
| `BRAIN_SOURCE_REPO`, `BRAIN_PROJECT_EXCLUDE_REPOS` | Additional source archive and comma-separated exclusions, in `owner/name` format. Include every additional memory export or mirror and update exclusions on rename. |

`project_list({})` lists up to 50 installation-visible repositories and their default branches. Follow `next_page` even after an empty filtered page. The catalogue token has metadata-only access. Direct project calls mint a fresh token for a single repository with `contents:read`.

`project_tree({"repo":"example-owner/example"})` resolves the default branch and lists its root. Use the returned `sha` and a relative `path` to navigate directories. Follow `next_offset` in the same pinned revision. Historical revisions must be ancestors of the current default branch. Branch removal, a force-push or a removed installation can make an old citation unreadable.

`project_fetch({"repo":"example-owner/example","sha":"<40-hex commit>","path":"docs/design.md","start_line":3,"end_line":12})` returns the exact text, final line range, commit, blob SHA and an immutable GitHub URL. The result also contains `id`, `evidence_id` and `origin_ids`. Quote the URL when citing the source. Store the reference in wiki provenance when needed. Source bytes stay outside the wiki index.

`project_history({"repo":"example-owner/example","sha":"<40-hex commit>","path":"docs/design.md"})` inspects up to five recent changes to one file as of the pinned revision. For each eligible version, `commits` gives its SHA, UTC committer timestamp and pinned **file** URL. The query stays on the named path and returns no authors, messages or patches. History follows the exact path supplied. Deleted, blocked, binary and oversized versions are skipped. The returned timestamps are recorded by Git committers. Use `project_fetch` on a returned SHA to verify and cite the actual lines. An empty list means the bounded window yielded no eligible entries. [GitHub Commit.history](https://docs.github.com/en/graphql/reference/commits#commit)

Each file read permits up to 80 lines, 8 KiB returned and a 128 KiB UTF-8 blob. The last returned line reflects EOF and the 8 KiB budget. A single oversized line fails. Symlinks and submodules are skipped. The reader exposes project workflows in `.github/workflows/*.yml` or `*.yaml`, and named skills under `.agents/skills/`, `.claude/skills/` and `.codex/skills/`. Root and collection directories support navigation. Other dot paths and agent settings stay hidden. Secret-like filenames, dependency/archive directories, binary data and recognizable private-key or credential markers are filtered throughout. These checks cover known patterns; access to a project grants read access to its ordinary source files. Keep repositories containing confidential material outside the reader installation or add them to the exclusion list. The configured Raw, Wiki, Ideas and extra archives are denied by name. Set `BRAIN_STORE_IDS` to a comma-separated list of their immutable numeric repository IDs to keep them excluded after a rename.

Project file reads, path histories and directory listings consult the current wiki forget ledger. A composite project citation covers its file path across revisions and any identical blob. Dedicated `project-file-…` and `project-blob-…` IDs select each target separately. An unresolved legacy identifier blocks reads until reconciled. The gateway rejects a response if the ledger changed during retrieval. Project operations do not mutate Git, clone repositories or populate the index. Ordinary `search` continues to query the wiki.

The [Dreamer project reader](../docs/project-sources.md) can separately use local Git, GitHub CLI, an App or GitHub MCP. The gateway does not inherit these permissions. For a project key, `explain` accepts a matching immutable GitHub or `git-local://` citation regardless of the Raw store location. It never opens a worker checkout.

GitHub API references cover [installation tokens](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app), [commit comparisons](https://docs.github.com/en/rest/commits/commits#compare-two-commits) and [Git tree modes](https://docs.github.com/en/rest/git/trees#get-a-tree).

## Tests

```sh
node --test mcp/*.test.mjs
deno test --allow-net=127.0.0.1 mcp/auth.test.ts mcp/projects.test.mjs
```

The dependency-free protocol tests also run with `deno test mcp/mcp.test.mjs`. They exercise authentication boundaries, protocol negotiation, capture retries, direct reads, current forgetting instructions and the query adapter without real memories or service credentials.

### Ideas access

New summaries and details include `purpose` independently of `category`. The publishing worker sends `premises`, `value`, `novelty` and either `perspective` for `exploratory` or `feasibility` for `practical`. A question uses `first_step`. The gateway requires the matching checks and records failed proposals as filtered. Historical records can lack purpose and still use `priority`. Keep the same seven Ideas tools, grants, revision checks and event keys.

With BRAIN_IDEAS_REPO configured, one OAuth permission, `brain:ideas`, covers listing, reading, commenting, accepting, dismissing, deferring and marking notification delivery. Configure the API permission, assign it to the owner and allow it for the intended user-delegated application. Refresh tool discovery and reauthorize the client. A Wiki-only token cannot read ideas. See [Ideas operations](../docs/ideas.md).

## Cited passages

Use one short query with `filters.limit=3` for simple recall. Keep the terms that determine scope. The API default and all existing IDs stay compatible. `brain:read` is sufficient. No new tool, permission, model call or Raw read is involved.

A result among the first three can carry `direct_refs`, an array of up to two `{key,resource}` pairs. Each key occurs in the complete single passage of a managed page. The source record, definition and immutable Raw URL must agree. PostgreSQL attaches links after ranking. The gateway checks the current Wiki revision, policy, Raw repository, metadata and strict hybrid page mode. Dated facts, indexes, lexical fallback, relaxed matches and older rows without this metadata continue to use normal verification.

Only skip `fetch` for an unambiguous low-risk fact stated in full by the cited text. Match the statement’s footnote to its key, link the pinned Wiki and source, and preserve qualifications. Links do not verify the original evidence. Use the pinned compact fetch for missing context or doubt. Open the full source for indirect citations or audits. Always verify current status, preferences, decisions, actions, sensitive topics, consequential advice and conflicts. A topic hint remains a navigation aid.

## Shadow evaluation

Both comparisons default to off. Set either switch to `1` on a hosted gateway to enable it. A host without [EdgeRuntime.waitUntil](https://supabase.com/docs/guides/functions/background-tasks) skips this work. One comparison can run per worker at a time. Busy workers skip the extra work. Search always returns the original ranking, evidence fields and diagnostics. There is no new tool, permission, index write or Raw read. Both comparisons use `brain:read` and the existing search filters.

- `BRAIN_SHADOW_SYNTHESIS` advertises an optional `filters.synthesis_query` in discovery. Supply one short translation of the same question from trusted user input, with at most 512 characters. Example input for a general question follows below. Use the existing language of the archive as the alternate. The original hybrid search must be relaxed and use a limit of at least three. Keep the first two pages, check positions three through five and test one alternate embedding and ranking call only if the first five lack a synthesis. Candidates from the second query must be in its top three. The gateway checks the candidate's pinned Wiki metadata, dependencies, sources and forgetting policy. A candidate is a lead for later evaluation. Fetch and verify the evidence before relying on it.
- `BRAIN_SHADOW_NUMERIC` tests a reduced lexical query when a search requested in hybrid mode uses the exact path and returns nothing. Keep numbers, codes, month names and capitalized terms after the first token. Try an English month variant if the query contains an Italian month. Interleave up to two read-only lookups. A single remaining reference can be ambiguous, so it has its own outcome. No embedding is requested on this path.

```json
{"query":"What matters across field surveys?","filters":{"limit":5,"synthesis_query":"Quali criteri contano nelle campagne di ricerca?"}}
```

Literal phrases, uppercase Boolean operators, date and kind filters, index listings and passage grouping bypass the experiment. Search filters, profile and Wiki revision must remain compatible. Failures discard the comparison. The extra reads can consume database, encoder, Edge and Git API quota, including a final Wiki revision check. The alternate text can reach the same configured encoder as the original query. The caller supplies it. Avoid adding private facts from other contexts.

Inspect `brain_search_shadow` events for the arm, outcome, lookup and encoding counts, result counts, candidate position and elapsed milliseconds. The metrics contain no query, document ID, score, excerpt or exception text. Candidate counts measure availability. They do not measure correctness. Compare them against a labeled evaluation before considering a ranking change.

[Microsoft's query rewriting design](https://learn.microsoft.com/en-us/azure/search/semantic-how-to-query-rewrite) informed the separate treatment of exact identifiers. [Research on rank fusion](https://arxiv.org/abs/2210.11934) informed evaluation of fixed positions alongside rank merging. Neither is a runtime dependency.
