# Local macOS deployment

For local Git and a client on this device, use [standalone setup](../../docs/standalone.md). This runbook serves remote MCP clients and uses private GitHub storage.

The Mac runs MCP, the multilingual query encoder, the Dreamer, the indexer and PostgreSQL with pgvector. Docker Compose provides PostgreSQL, a read-only PostgREST gateway and Keycloak. Native MCP and encoder processes bind to loopback. A TLS tunnel publishes the MCP endpoint and the OAuth issuer for remote agents.

## Prerequisites

- A Mac with Docker Compose v2, Deno 2, the shared Python package and its embedding dependencies installed in a Python 3.11+ virtual environment. Run the commands below from the repository root with this environment active.
- Two private data repositories and a GitHub App installed on them. Use the repository settings and App permissions from the [installation guide](../../docs/setup.md). Keep the App's PEM outside the checkout with mode `0600`.
- Two HTTPS hostnames under your control, a tunnel to the Mac and the exact callback URI shown by each MCP client. The Mac must be powered on, connected and awake while serving remote agents.
- Install the common Dreamer from `main`. Choose the [provider route](../../docs/workers.md#instance-and-provider-settings) and sign in under the worker account. Follow the [shared worker setup](../../docs/setup.md#4-set-up-the-worker). The indexer and query encoder use the same model, revision and profile.

## Bootstrap

Replace the example domains, IDs and paths. Supply one `--redirect-uri` per authorized client callback. Desktop clients can use an exact loopback callback. Add `--allow-capture` only for a client that should be able to write to raw.

```sh
python deploy/local/manage.py init \
  --mcp-url https://brain.example.org/mcp \
  --auth-origin https://brain-auth.example.org \
  --redirect-uri https://your-client.example/registered-callback \
  --raw-repo YOUR_GITHUB_LOGIN/memini-raw \
  --wiki-repo YOUR_GITHUB_LOGIN/memini-wiki \
  --app-id 12345 --installation-id 67890 \
  --private-key-file "$HOME/.config/memini/app.pem"
docker compose --env-file deploy/local/.runtime/compose.env -f deploy/local/compose.yaml up -d
```

Initialization generates `.runtime/` with mode `0700`. It includes private secrets, OAuth client registration and the agent job configuration. Keep a protected backup of this directory alongside the PostgreSQL data backup. Compose runs the common schema on the first initialization of an empty database. It creates a database owner for index writes and an RPC-only reader for MCP. Keycloak uses its own database and login. The compose services publish ports only on `127.0.0.1`.

The bootstrap pins Codex and `gpt-6.2-sol` in `deploy/local/.runtime/jobs.json`. For Claude-only use, change both settings to `BRAIN_DREAM_PROVIDER=claude` and `BRAIN_DREAM_MODEL=opus` in that private JSON file. Configure [optional native document checks](../../docs/dreamer-sources.md#use-a-native-claude-code-connector) in the Dreamer job. The bootstrap includes the GitHub App key path, raw/wiki repositories, writer database URL and local embedding token. Retain mode `0600`.

### Public URLs and client registration

Use your TLS reverse proxy or a named Cloudflare Tunnel. [tunnel.example.yml](tunnel.example.yml) shows ingress for the two hosts. Route DNS for both names to the tunnel, replace the example values and validate the rules before starting cloudflared. Publish MCP on port 58080 and only the realm and resource paths on port 51808. Ports 55432, 53000 and 8081 remain private to the Mac.

The issuer is `https://brain-auth.example.org/realms/brain`. Its OIDC discovery document is under `/.well-known/openid-configuration` **relative to that issuer**. Both the token audience and the MCP resource URL are `https://brain.example.org/mcp`. Enter that MCP URL, client ID `brain-client` and the value from `.runtime/client.secret` in the cloud agent's OAuth settings. Use pre-registered client credentials in clients that offer a choice of registration modes. The authorization flow uses PKCE S256. Sign in as `brain-owner` with `.runtime/owner.password` and set a new password on the first login. Keycloak persists the new password in its database.

The client receives `brain:read` and, with the explicit bootstrap option, `brain:capture`. When capture is enabled, the bootstrap adds the owner subject's writer ID to the shared Dreamer/MCP forget allowlist. Authorized browser-based web clients can have their exact Origin added to `BRAIN_ALLOWED_ORIGINS` in the private job configuration. The smoke-test service account receives only `brain:read`. If agents must have independent raw writer identities, register distinct Keycloak subjects. The MCP derives the writer from the authenticated identity. Keycloak creates the realm at first startup and preserves existing realms on restart. Change callbacks, active users and client grants in the live realm when adding clients later.

## Run and verify

To test the two native server processes, start each in its own terminal with the virtual environment active. The first encoder load may download the pinned model.

```sh
python deploy/local/manage.py run encoder
```

```sh
deno cache deploy/local/serve.ts
python deploy/local/manage.py run mcp
```

Build the initial index and run the authenticated end-to-end check. The check inspects OAuth and tool responses without printing wiki passages or tokens.

```sh
python deploy/local/manage.py run indexer
python deploy/local/check.py
```

Use the [shared scheduler](../../docs/workers.md#3-schedule-on-macos) for Dreamer and indexer with `--config "$PWD/deploy/local/.runtime/jobs.json"` and your chosen intervals. It owns their batch schedules. To supervise only the two local serving processes, stop their manual copies and write the launch agents below from the same Python environment.

```sh
python deploy/local/manage.py launch-agents --directory "$HOME/Library/LaunchAgents"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/dev.memini.local.encoder.plist"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/dev.memini.local.mcp.plist"
```

The jobs start at user login. The plist records the current checkout and virtual environment paths. Configure Docker and your tunnel to start on login too. Logs for MCP and the encoder are under `.runtime/`. Restart either native service after editing its settings. Schedule log rotation appropriate to the Mac's available disk.

### Acceptance checks

- `python -m unittest discover -s deploy/local -p 'test_*.py'` checks generated realm scopes, token boundaries, secret file modes, launch agents, callback validation and reinitialization protections using synthetic data.
- `python deploy/local/check.py` checks the public OAuth issuer, verifies unauthenticated requests are denied, initializes MCP, lists tools and searches the active index. It also checks the actual encoder profile. Run after the worker has published the first index. Test any configured chat agent through the same public endpoint.
- Compare `search` and `fetch` with the common bilingual reference cases, a moved page and an explicit forget instruction. Re-run the indexer after disconnecting and restoring the Mac's network to verify reconciliation.

## Maintenance and recovery

For schema upgrades, back up PostgreSQL, then run `python deploy/local/manage.py run indexer --init-db`. Notify PostgREST to refresh its schema cache after a function changes:

```sh
docker compose --env-file deploy/local/.runtime/compose.env -f deploy/local/compose.yaml exec -T db psql -U postgres -d brain -c "NOTIFY pgrst, 'reload schema'"
```

Keep a protected, tested PostgreSQL cluster backup including roles, the Keycloak database and its signing material. Keep the encrypted GitHub App key and tunnel credentials in the owner's secret store. A recoverable Keycloak backup preserves user subjects and OAuth clients, which also preserves their raw writer identity. On a replacement host, restore matching configuration and database credentials, validate the issuer and public URLs, then run the indexer and the smoke check. The vector store alone can be rebuilt from the wiki Git history.

The host MCP receives a scoped, server-side token for its loopback PostgREST connection. Public MCP clients authenticate with expiring Keycloak access tokens. If rotating the PostgREST signing secret, change `REST_JWT_SECRET` in the private compose environment, recreate the PostgREST service, and restart MCP. Rotate GitHub App credentials and Keycloak client credentials separately. Git history, source exports and backups have their own physical deletion policy.

Stop the local services with `launchctl bootout` for their labels and `docker compose ... stop` for the stack. Preserve the named data volume and the matching runtime directory when taking the deployment offline.

## Agent capture and Git project references

For a new local realm, pass `--capture-worker` to `manage.py init` to generate a dedicated capture-only service account and a private `.runtime/capture.json`. Its transcript roots start empty. Enroll the intended roots, then use the [agent worker and client guides](../../integrations/README.md). For an existing realm, register an equivalent confidential client with service accounts, the `brain:capture` scope and the MCP audience. Preserve its issuer and service-account subject across restarts.

Follow the [project sources guide](../../docs/project-sources.md) to enable live read-only Git project references. Place the project App ID, installation ID, owner and its private PEM **path** in the private `.runtime/jobs.json`. The launcher passes the dedicated reader identity to the MCP process. Only the operator configures visibility at GitHub. Restart the gateway after changing its reader settings.
