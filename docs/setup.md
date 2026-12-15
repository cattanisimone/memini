# Install Memini

Choose a [deployment path](deployment.md) and start from a Memini checkout. These examples assume a fresh account on the worker host. Keep each installation’s data, credentials and schedules isolated.

For an existing instance, follow the [index upgrade steps](deployment.md#upgrading-an-existing-index) to enable typed links in MCP context.

## Evidence selection upgrade

Apply the updated [shared schema](../src/secondbrain/sql/schema.sql) to an existing index with the migration role. Update the gateway and Ideator to pick up the context changes. No index rebuild, new grant, job, or embedding refresh is needed. Verify [evidence selection](../benchmarks/README.md#evidence-selection) against a disposable database before rollout.

## 1. Choose where to run it

- **Hybrid** uses the [Supabase recipe](supabase.md) for the gateway and index, with local workers.

- **macOS** has the documented local stack and `launchd` scheduling. Start with the foreground checks below.

- **Linux or Windows** needs a separate worker validation. The app code and the host deployment scripts have different requirements. The launchd examples target macOS. Native Windows does not provide the POSIX supervisor's file-locking interface.

## 2. Create the private stores

Install Python 3.11+ and authenticate `gh` as the user account that will own the data repositories. Replace `YOUR_GITHUB_LOGIN` with that login. Choose unused names for a fresh installation.

```sh
python3 scripts/bootstrap_repositories.py \
  --owner YOUR_GITHUB_LOGIN \
  --raw-name memini-raw \
  --wiki-name memini-wiki
```

The bootstrap creates private repositories on `main` and seeds missing files. Reusing an existing private name resumes that store. The default names are `memini-raw` and `memini-wiki`. The bootstrap supports user-owned stores. For an organization-owned pair, create the private repositories in the organization and add the [same seed files](../scripts/bootstrap_repositories.py) on `main`.

## 3. Limit access to this installation

Create a GitHub App for the new instance and install it only on its Raw and Wiki repositories. Keep the PEM outside Git. Where you use multiple App identities, scope each to its job and give each worker its own private settings file.

| Process | GitHub Contents access |
| --- | --- |
| Dreamer | Read Raw, write Wiki |
| Indexer | Read Wiki |
| MCP | Read Wiki, write Raw if capture is enabled |
| Optional extractor | Read its source where applicable, write Raw |
| Optional project reader | Read only selected project repositories through a separate App |

Start with project reading, passive capture and account imports disabled. Add the work sources individually after checking which repositories and accounts the instance can access.

## 4. Set up the worker

Run these commands from the Memini checkout. On a dedicated POSIX worker host, keep the config and process state separate from any existing installation.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[embeddings]'
install -d -m 700 "$HOME/.config/memini"
if [ ! -e "$HOME/.config/memini/jobs.json" ]; then
  install -m 600 config/jobs.example.json "$HOME/.config/memini/jobs.json"
fi
```

Edit the file before running a worker. Set `BRAIN_RAW_REPO`, `BRAIN_WIKI_REPO`, the GitHub App and installation IDs, and `BRAIN_GITHUB_PRIVATE_KEY_FILE`. Use the separate index writer's `BRAIN_DATABASE_URL` where required. Leave the optional source repo unset until you enable its import. Set `BRAIN_STATE_DIR` to an absolute, private directory for this instance's Dreamer state. Use a separate supervisor `--state` directory for locks and logs.

Follow the [local subscription and scheduling guide](workers.md). Sign in to Codex under the worker's account. The Dreamer expects Codex/Sol. Sign in to Claude Code under the same account if you want the subscription quota fallback. The Indexer loads the pinned embedding weights on first use. Check model and data handling with the intended work accounts before ingesting work data.

## 5. Bring up one serving path

- **Hybrid.** Follow the [Supabase instructions](supabase.md) to create the database roles, configure OAuth and package the MCP handler.
- **Local on a separate Mac.** Follow the [local runbook](../deploy/local/). Pass the new Raw and Wiki names and the new App to `manage.py init`. The local bootstrap writes the configuration used by `manage.py run`; use that file for this path. Use this instance's HTTPS URLs, OAuth realm and databases. The standard local stack uses fixed ports, Compose name and LaunchAgent labels, which suit a separate host.

Run the [synthetic acceptance exercise](deployment.md#first-end-to-end-check) and set up [monitoring](monitoring.md). Verify a capture, Wiki citation and indexed search with your own credentials. All readers of an instance share the same trust boundary. Keep a second installation completely separate.

## Search with citations

Install the current schema, Indexer, gateway and client instructions together. The same read scope and credentials apply. Older clients can continue verifying results with fetch. See [cited passages](../mcp/README.md#cited-passages) for conditions and [passage coverage](../benchmarks/README.md#passage-coverage) for the offline check.

## Search for derived decisions

Upgrade the ranking function with the existing schema deployment procedure. No reindex, data migration, extra job, permission or model call is required. The check uses the current index snapshot inside the same query. See the [retrieval contract](../mcp/README.md#retrieval-contract) for historical and audit reads.
