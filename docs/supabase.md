# Supabase gateway and index

[Deployment options](deployment.md) · [Worker setup](workers.md) · [MCP settings](../mcp/README.md)

Start with a dedicated, empty project. Memini supplies the [Edge packages](../deploy/supabase/), [MCP handler](../mcp/mod.ts) and [database schema](../src/secondbrain/sql/schema.sql). You provision the project, register OAuth, issue credentials and handle rotation. Existing installations should follow [the upgrade sequence](deployment.md#upgrading-an-existing-index).

A small personal deployment can fit [Supabase Free](https://supabase.com/pricing). Check the current database size, egress, [invocation allowance](https://supabase.com/docs/guides/platform/manage-your-usage/edge-function-invocations) and inactivity rules. Low activity may pause a project. Vectors, text and overlapping generations use space. Monitor size during reindexing and arrange independent backups.

## 1. Prepare PostgreSQL

Use a private administrative connection with verified TLS, for example a configured libpq service. From the repository root, apply the schema as the migration owner in one transaction.

```sh
psql "service=memini_admin" -v ON_ERROR_STOP=1 --single-transaction \
  -f src/secondbrain/sql/schema.sql
```

Check that pgvector is installed in `extensions`. Keep `brain_index` out of the Data API exposed schemas. Keep the reader RPCs in `public`. The legacy `brain_search` function remains available to older gateways. Review default grants including CREATE privileges on public schemas. For a fresh project the following is an example of the role split. If these roles already exist, inspect their memberships and privileges before adapting this SQL.

```sql
BEGIN;
CREATE ROLE brain_reader NOLOGIN NOINHERIT;
CREATE ROLE brain_indexer LOGIN NOINHERIT;
GRANT brain_reader TO authenticator;
GRANT USAGE ON SCHEMA public TO brain_reader, brain_indexer;
GRANT USAGE ON SCHEMA extensions, brain_index TO brain_indexer;
REVOKE ALL ON SCHEMA brain_index FROM PUBLIC, anon, authenticated, brain_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA brain_index FROM PUBLIC, anon, authenticated, brain_reader;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA brain_index TO brain_indexer;
ALTER DEFAULT PRIVILEGES IN SCHEMA brain_index
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO brain_indexer;
REVOKE ALL ON FUNCTION public.brain_search(text,text,integer,text,text,text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.brain_search(text,text,integer,text,text,text) TO brain_reader;
REVOKE ALL ON FUNCTION public.brain_recall(text,text,integer,text,text,text,jsonb),
  public.brain_context(text,text,text,integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.brain_recall(text,text,integer,text,text,text,jsonb),
  public.brain_context(text,text,text,integer) TO brain_reader;
REVOKE ALL ON FUNCTION brain_index.rank_passages(text,text,integer,text,text,text,jsonb,boolean)
  FROM PUBLIC, anon, authenticated, brain_reader;
GRANT EXECUTE ON FUNCTION brain_index.rank_passages(text,text,integer,text,text,text,jsonb,boolean)
  TO brain_indexer;
NOTIFY pgrst, 'reload schema';
COMMIT;
```

Set the writer password interactively with `\password brain_indexer` in psql. Put the writer DSN in the local Indexer's `BRAIN_DATABASE_URL`. Use a direct connection or session pooler with the host, CA and username from the project connection panel. Keep administrative credentials off the worker and out of the Edge Function.

## 2. Separate the three identities

For Auth0, follow [steps 1–4 of the GitHub sign-in guide](auth0.md), then continue below with the four gateway settings.

### Gateway credentials

| Connection | Configuration and verification |
| --- | --- |
| Assistant → MCP | Use automatic registration or register the exact redirect URI shown by your client. Use authorization code with PKCE S256, restricted sign-in and a dedicated API audience. Use the complete public function URL as the audience where supported. Issue signed JWTs with issuer, audience, subject, expiration and scopes. Start with `brain:read`. |
| MCP → PostgREST | Use a project publishable key as `BRAIN_POSTGREST_API_KEY` and an expiring JWT with role `brain_reader` as `BRAIN_POSTGREST_TOKEN`. Configure a [supported signing arrangement](https://supabase.com/docs/guides/auth/signing-keys) first. Use a trusted issuer or an operator-held active imported signing key. Keep private signing material out of Edge secrets. Schedule renewal before expiry. |
| MCP → GitHub | Use the App installed on the selected private repositories. Configure its PEM value on the gateway. The worker uses a local PEM file path. Do not copy model sessions, database passwords or the GitHub App key into client settings. |

If you cannot issue a restricted reader token, stop here and resolve database authentication or use the [local deployment](../deploy/local/README.md). A service-role key grants much broader privileges.

## 3. Stage the gateway

Install the [Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started). From the repository root, copy runtime modules to an empty staging directory outside the checkout. Use a fresh directory for each release. Keep it until the checks below pass.

```sh
umask 077
STAGE="$(mktemp -d)"
python3 deploy/supabase/stage.py "$STAGE"
```

Review [the function configuration](../deploy/supabase/config.toml). The two packaged functions validate their own callers and set `verify_jwt = false` individually. The [MCP entry point](../deploy/supabase/functions/memini-mcp/index.ts) enforces external OAuth through the shared handler. The optional encoder verifies signed requests. Deploy each function by name. SQL, model weights and credentials stay outside the staging script.

## 4. Set secrets and deploy

Use a private file outside both checkouts with mode 0600. These are placeholders. Replace the illustrative origin with the actual project origin everywhere, preserve the issuer's exact trailing slash and use the issuer's advertised JWKS URL.

```dotenv
BRAIN_MCP_URL=https://project.example.invalid/functions/v1/memini-mcp
BRAIN_OAUTH_ISSUER=https://login.example.invalid/
BRAIN_OAUTH_AUDIENCE=https://project.example.invalid/functions/v1/memini-mcp
BRAIN_OAUTH_JWKS_URL=https://login.example.invalid/.well-known/jwks.json
BRAIN_GITHUB_APP_ID=REPLACE_APP_ID
BRAIN_GITHUB_INSTALLATION_ID=REPLACE_INSTALLATION_ID
BRAIN_GITHUB_PRIVATE_KEY=REPLACE_WITH_ESCAPED_PEM
BRAIN_RAW_REPO=YOUR_GITHUB_LOGIN/memini-raw
BRAIN_WIKI_REPO=YOUR_GITHUB_LOGIN/memini-wiki
BRAIN_POSTGREST_URL=https://project.example.invalid/rest/v1
BRAIN_POSTGREST_API_KEY=REPLACE_PUBLISHABLE_KEY
BRAIN_POSTGREST_TOKEN=REPLACE_EXPIRING_READER_JWT
```

Sign in to the CLI. Set `PROJECT_REF` to the intended project reference in your shell. Verify the target before applying settings from the staging directory.

```sh
supabase projects list
supabase secrets set --project-ref "${PROJECT_REF:?set PROJECT_REF}" \
  --env-file "$HOME/.config/memini/edge.env"
supabase functions deploy memini-mcp --project-ref "$PROJECT_REF" --workdir "$STAGE"
```

## 5. Test the boundaries

For Auth0, [connect your assistant and read a private page](auth0.md#5-connect-your-assistant) before running the checks below.

### Access checks

- Check the function URL followed by `/.well-known/oauth-protected-resource`. Verify the resource and issuer. If the gateway returns 404, compare the function slug, public path and forwarded path.
- Use an MCP client. An unauthenticated tool call and a token for the wrong audience must fail. A reader can fetch `wiki/index.md` and must be denied capture. To test writes, [grant `brain:capture` to a test writer](auth0.md#add-a-permission-later) and run the [round trip](deployment.md#first-end-to-end-check) in a disposable instance.
- Confirm that anonymous and ordinary authenticated Data API clients cannot execute the reader RPCs and that the reader cannot read index tables. If fetch works but search fails, check writer publication, reader expiry, grants, schema cache and the current forget ledger.
- Start without `BRAIN_EMBED_URL` or `BRAIN_ENABLE_EDGE_E5`. Search will report lexical mode. To enable hybrid search provide a reachable HTTPS `/embed` endpoint and `BRAIN_EMBED_TOKEN`. Match the Indexer's embedding profile and 384 dimensions. A hosted function cannot reach the Mac through its own loopback address. Protect the endpoint and verify the returned search mode.
- Add [Ideas](ideas.md) only after the core flow works. Keep a last-known-good stage and a secure record of secret versions for rollback. Recheck access after every deployment.

## Optional Edge E5

Use this path to encode short queries on Supabase while the worker is asleep. The Indexer still embeds passages on the worker. Each query sent to E5 adds an Edge invocation and a bounded vocabulary lookup. The vocabulary matrix occupies about 97 MB before PostgreSQL overhead. Reserve capacity for the Wiki, vectors, backups and reindexing. Monitor [Cloud usage](monitoring.md#cloud-and-quality) and confirm usage in your project dashboard.

### Build and test locally

Use Python 3.11+, Deno, the CLI and an isolated build environment. The build downloads and verifies [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small/tree/fd1525a9fd15316a2d503bf26ab031a61d056e98) and packs quantized assets. Review the model terms before deploying. Keep model files and probe credentials outside the checkout.

```sh
python3 -m pip install 'numpy==2.3.5' 'safetensors==0.7.0' 'ziglang==0.13.0' 'psycopg[binary]>=3.2,<4'
WEIGHTS="$(mktemp -d)"
ASSETS="$STAGE/supabase/functions/memini-e5/assets"
bash deploy/supabase/e5/build.sh "$ASSETS" "$WEIGHTS"
deno test --allow-read deploy/supabase/e5/test.ts -- "$ASSETS" "$WEIGHTS"
```

The local test checks the request signature and compares the packed encoder with a 384-dimensional reference. The second test needs both paths. Keep the Indexer on the same model revision and profile.

### Install the vocabulary once

Inspect [the migration](../deploy/supabase/migrations/20261213221001_e5_words.sql) and apply it once after creating the roles above. Keep `brain_model` private. The reader can request at most 64 token rows at a time through the function. Use a private administrative connection with a trusted CA and permission to assume `brain_reader`.

```sh
psql "service=memini_admin" -v ON_ERROR_STOP=1 --single-transaction \
  -f deploy/supabase/migrations/20261213221001_e5_words.sql
MEMINI_MODEL_DATABASE_URL="service=memini_admin" \
  python3 deploy/supabase/e5/install.py "$WEIGHTS/words.bin"
```

The installer checks the file digest, loads an empty table in one transaction and tests the reader lookup. It refuses to overwrite a partial installation.

### Deploy and verify

Keep the gateway on its previous mode for the first probe. Use the same project and PostgREST secrets as above. Set `FUNCTION_ORIGIN` to the HTTPS project origin without a trailing slash. The gateway targets the default same-project Supabase hostname. The probe proof expires after 15 minutes. Regenerate it before uploading assets if needed.

```sh
python3 deploy/supabase/e5/check.py prepare "$ASSETS" "$WEIGHTS"
supabase functions deploy memini-e5 --use-api=false --project-ref "$PROJECT_REF" --workdir "$STAGE"
python3 deploy/supabase/e5/check.py probe \
  "${FUNCTION_ORIGIN:?set FUNCTION_ORIGIN}/functions/v1/memini-e5" "$WEIGHTS"
```

The fixed probe must return two normalized vectors with cosine similarity of at least 0.995. Check that the project reader token is current. The worker uses it for vocabulary access and to verify timestamped signatures on `/embed`. A health response alone only confirms reachability.

To enable this route, remove any existing `BRAIN_EMBED_URL` override, set `BRAIN_ENABLE_EDGE_E5=1` in project secrets and test a short natural-language query. Verify `mode`, `fallback_reason` and the cited page. Requests over the worker's text or token limits can fall back to lexical search. To disable the route, set `BRAIN_ENABLE_EDGE_E5=0` and retest. Disabling the route leaves the separate function and model storage in place.

## Verify search comparisons

Both comparisons default to off. Set either switch to `1` on a hosted gateway to enable it. Check the active deployment and inspect `tools/list` as a reader. Use a fictional reference that returns no result and a general question with a second-language formulation. Check [shadow events and their read limits](../mcp/README.md#shadow-evaluation). Verify the returned search and citations are unchanged. Compare service latency separately from the reported background duration. Disable an arm independently if its extra calls exhaust quotas.

### Observe fallback to lexical search

The separate E5 worker expands six-bit weights to signed bytes once and restores one
matrix row at a time for float32 SIMD. Rebuild the Wasm and deploy it with its matching
loader. The embedding profile, vocabulary, SQL, client tools and read permissions stay
unchanged. Roll back both files together.

Open Monitoring → Cloud → Query encoder or inspect that node in Architecture. The
existing usage collector reads hourly aggregates from Supabase logs. The ratio counts
lexical fallbacks among completed eligible hybrid searches over observed hours in the last
30 days. A dash means no eligible events. A zero rate requires observed successes.
Inspect timeout, worker limit, rate limit, upstream errors and profile mismatch separately.
Check MCP 5xx alongside this ratio since a terminated request may never emit an outcome.
No query, page, user identifier or vector is included in the new event or stored counters.
One fixed log line is added per eligible call. No extra inference or database writes.

Explicit lexical, exact, dated and unsupported queries are excluded. Test clients should
set `params._meta["memini.dev/diagnostic"] = true` on tools/call. This flag only skips
the ratio. It grants no permissions and usage still counts towards quotas. Unmarked tests
can affect the measure. See the [benchmark guide](../benchmarks/README.md).
