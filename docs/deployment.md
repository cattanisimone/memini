# Deploy Memini

[Installation](setup.md) · [Local workers](workers.md) · [Supabase](supabase.md) · [Local Mac](../deploy/local/README.md) · [Monitoring](monitoring.md)

For private Git on one machine, use [standalone setup](standalone.md). Its default search uses the current Wiki directly. E5 and a local PostgreSQL index are optional. The table below compares two alternatives that serve remote clients.

A **hybrid deployment** keeps search available when the worker sleeps. Run the jobs on a computer you already own. Host the MCP gateway and search index on Supabase if you want to use an assistant while that computer sleeps. Start with local receipts and add Grafana Cloud when you want remote monitoring.

| Decision | Hybrid | Mac-hosted |
| --- | --- | --- |
| Client entry point | Supabase Edge Function with an external OAuth issuer | Deno on the Mac behind HTTPS with Keycloak |
| Search | Supabase PostgreSQL, pgvector and Data API | PostgreSQL, pgvector and PostgREST in Compose |
| Query encoding | Lexical by default. Add [Edge E5](supabase.md#optional-edge-e5) or an authenticated encoder for hybrid search | Bundled local encoder |
| Background work | Local Dreamer and Indexer | Same workers |
| When the Mac sleeps | Hosted capture, fetch and the last usable index can still work. New material waits for processing | Remote MCP is offline |
| What you build | [Packaged Edge functions, role grants and credentials](supabase.md) following the recipe | [Included local bootstrap](../deploy/local/README.md), DNS, tunnel and client registration |

Both routes use separate **private** Git stores for original evidence (Raw) and cited pages (Wiki). Both can send selected content to model providers. Hosting the gateway yourself does not make inference offline. Each instance has one readership across its wiki. Use separate instances for different trust boundaries.

The [first-run guide](standalone.md) uses the existing local CLI, Raw, Dreamer and MCP. The local architecture map includes [file imports](collectors.md) on this computer when enabled. Each manual run writes one note to Raw. Setup and diagnostics add no scheduler or remote endpoint.

## Updating Ideas and search clients

Deploy the gateway and Ideator together before the next publishing run. Upgrade the gateway first when installing manually. The new worker and publisher agree on [purpose and four checks](ideas.md#review-by-purpose). Existing documents remain readable. Update the client instructions for [topic hints](../mcp/README.md#retrieval-contract). For the additional E5 check, reapply [schema.sql](../src/secondbrain/sql/schema.sql) in one transaction as the existing migration owner and update the gateway. Either order is compatible. An older database or gateway keeps the original strict hints only. This update needs no new index, backfill, schedule, credentials, permissions or model calls. Compare the same revision and query before and after the change. Verify relaxed links with a pinned fetch.

## Upgrading an existing index

Back up the database and keep the last working gateway. Apply [schema.sql](../src/secondbrain/sql/schema.sql) as the migration owner on the existing database. Compose initialization scripts only run on a new volume. Keep the existing volume. Verify the [RPC grants](supabase.md#1-prepare-postgresql), then run `python -m secondbrain.indexer --rebuild` with the worker environment to populate the new metadata. Deploy the updated gateway and refresh tool discovery. Check `metadata_ready`, `wiki_sha` and the effective search mode on a real query before relying on project, context or date filters.

For typed links, upgrade the schema, Indexer and MCP gateway before enabling the updated Dreamer. The rebuild reads any existing `semantic_links` into the index. Check one observation and its survey in both directions with `context` at the same revision. A typed link includes `relation` with `links_to` on the observation and `linked_from` on the survey. Older readers can omit the type. The same `brain:read` scope applies and there is no new RPC or secret.

For the question recovery update alone, use the same schema owner and a single transaction to reapply `src/secondbrain/sql/schema.sql`. Verify the existing grants and try the [same-language checks](../benchmarks/README.md#question-recovery) in a disposable database. An installation already using the current chunk format and typed links needs no re-embedding or new service for this update.

## Local Git citations

GitHub links are the default. If your installation serves immutable Git
blobs on the same loopback origin as the Control room, set
`BRAIN_SOURCE_URL_BASE=http://127.0.0.1:8765/git` for the Python workers
and UI, using the actual port. Pass the same value as `sourceBase` to
`brainTools` in the local gateway. Keep it stable for the lifetime of those
stores. The readers only accept the selected origin and path prefix. This
setting does not change repository credentials, provide a viewer or enable
a local identity on the hosted endpoint. Retest pinned paths, line ranges
and withdrawals before an upgrade.

## Reference topology

This example runs scheduled jobs on a Mac. GitHub stores the private repositories. Supabase serves MCP requests, the search index and the optional E5 query encoder. Queries can still use the last published generation while the Mac sleeps. New content waits for the workers. Additional collectors and their schedules illustrate a possible installation.

[![Deployment view from Memini showing client authentication, local workers, private GitHub repositories and Supabase](screenshots/deployment.png)](screenshots/deployment.png)

This view uses Auth0 as an example issuer. Replace it with a compatible OAuth provider if needed. The [Memory and Ideas diagrams](../README.md#architecture) follow the data through the same installation.

## Bring up one layer at a time

1. **Prepare the stores and host.** Follow [setup steps 1–4](setup.md). Use a dedicated test instance and one fictional note. Authenticate the [local model CLIs](workers.md#1-sign-in-on-the-worker).
2. **Choose a serving path.** Complete either the [Supabase recipe](supabase.md) with an OAuth issuer such as [Auth0](auth0.md) or the [Mac runbook](../deploy/local/README.md) with Keycloak. Provision the database before the Indexer. Verify a read first. Grant capture only to the client used for the next step.
3. **Prove the round trip.** Follow the exercise below, running jobs [in the foreground](workers.md#2-run-once). Enable the scheduler only after the manual run works.
4. **Inspect operations.** Open the [Control room](monitoring.md), check receipts and optionally add Grafana. Add [agent capture](../integrations/README.md), [project reading](project-sources.md) and [Ideas](ideas.md) separately. Each expands the data or permissions in scope. Start with an offline [extractor template](extractors.md). The reference mailbox, signed-in browser and portfolio jobs require operator adapters and separate authorization.
5. **Plan recovery.** Keep protected backups of both Git stores, private configuration, issuer identity and database. Restore to a separate test environment. Rebuild the index from Wiki, verify search and citations, then resume scheduling. Preserve the issuer and subject to keep the same capture identity. Track expirations for OAuth clients, database reader tokens and monitoring credentials.

## First end-to-end check

Call MCP `capture` with these arguments in a disposable instance.

```json
{
  "kind": "note",
  "key": "aurora-radio-001",
  "payload": {"text": "Aurora samples the tidal buoy at dawn because the weather station uses the sunset radio slot."}
}
```

- Repeat the exact call. Confirm that Raw has one record for this key and writer. A read-only client must be refused when calling capture.
- Run Dreamer. Inspect the Wiki change and its citation. If the note is deferred, inspect the receipt and backlog before troubleshooting search.
- Run Indexer. Call `search` with `{"query":"Aurora tidal buoy"}`. Pass a returned result ID to `fetch` as `{"id":"REPLACE_WITH_RESULT_ID"}`. Follow the citation back to the note. Run `context` with the same ID. Check `changes` against a saved earlier Wiki SHA. If Ideas is enabled, verify that a read-only token cannot open the review inbox.
- Check that an unauthenticated tool call is refused. Public metadata or a list of tool descriptions alone is expected. Review [MCP request and scope details](../mcp/README.md).

## Budget before enabling schedules

Supabase Free and Grafana Cloud Free are practical starting points for light personal use within their quotas. Check [Supabase pricing](https://supabase.com/pricing) and [Grafana pricing](https://grafana.com/pricing/) before deployment. Model subscriptions, optional extra usage, electricity, networking, DNS, authentication and backups have separate terms. The [Apache license](../LICENSE) covers the code. It does not include service accounts or inference.

For another host, keep the same [gateway contract](../mcp/README.md), provide a compatible Deno runtime, an OAuth issuer, PostgREST and pgvector, and replace the scheduling and secret-management steps. This is a porting plan. The supplied host automation targets macOS.

## Refreshing passage citations

The Indexer records pairs of offsets in the existing source list as pages change. Existing rows without pairs remain searchable. The optional writer command `python -m secondbrain.indexer --refresh-pins /path/to/local/wiki` reads an existing checkout and the configured database. It checks up to 2,000 single-part rows of at most 8 KiB each, reads files up to 64 KiB, and updates only matching Git blobs and identical source lists under the writer lock. No new service, table, vector build, Git download or Wiki write is needed. A busy writer or an outdated checkout can leave pages without pairs. Let normal refresh handle these. No full rebuild is required.

The search payload can grow by up to six short source links across the first three results. The recommended simple query asks for three results. Actual token usage depends on the client. A rollback to a client that always opens the pinned source is safe. The additive metadata can remain.
