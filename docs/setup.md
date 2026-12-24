# Install Memini

For local Git and stdio, [install on one computer](standalone.md). The instructions below apply to the **hosted** paths. Both store Raw and Wiki in separate private GitHub repositories.

## Prepare a hybrid deployment

After [installing the CLI with embeddings](../README.md#set-up-a-hybrid-instance), run `memini setup --hybrid`. Check the prepared project with `memini doctor --hybrid` before provisioning. Setup stages the following files under `~/.local/share/memini/hybrid`. Use `--root` for another private, unused directory outside the checkout.

| File | Next step |
| --- | --- |
| `jobs.json` | Edit the example settings after steps 2 and 3. Pass this specific path to workers with `--config`. Skip copying the example again in step 4. |
| `instance.toml` | Optional [Dreamer profile](workers.md). Select this file with `BRAIN_INSTANCE_FILE` in the worker settings. |
| `schema.sql` | Use this copy for step 1 of the [Supabase guide](supabase.md) on a fresh project. |
| `supabase/` | The staged functions from step 3. Set `STAGE` to the instance root. Skip the staging script. |

The command makes no network requests and provisions no accounts. Rerunning verifies the existing directory and leaves its contents unchanged. For upgrades, generate files in a fresh directory, review the changes and follow the [index upgrade instructions](deployment.md#upgrading-an-existing-index). Keep the previous runtime, configuration and backups until verification succeeds.

## Hosted deployment prerequisites

Choose a [deployment path](deployment.md) and start from a Memini checkout. These examples assume a fresh account on the worker host. Keep each installation’s data, credentials and schedules isolated.

For an offline trial or to connect a terminal to a running gateway, use the [Memini CLI](cli.md).

For an existing instance, follow the [index upgrade steps](deployment.md#upgrading-an-existing-index) to enable typed links in MCP context.

## Reusing an existing Raw archive

Leave the layout settings unset for a fresh installation. If an earlier paired ChatGPT importer used a different logical prefix, set `BRAIN_PAIRED_IMPORT_ID` to that existing extractor ID (for example `harbor-imports`) before starting any reader or writer. Reserve the ID exclusively for the paired archive. Update the gateway repository exclusions and store IDs separately.

For an existing Claude work profile that was already moved, `BRAIN_CLAUDE_PROFILE_MOVE` accepts the prior 64-character lowercase hex directory name followed by `=` and its destination date in YYYY-MM-DD format. This maps `extractors/claude-work-profile/<digest>/` to `extractors/claude/work/profile-<date>/`. The process reads both settings at startup. Keep them identical for ingestion, Dreamer, indexing, the control room and restores. Verify the aliases, old evidence identifiers, withdrawals and import retries on a copy before switching. These settings do not move data or create migration markers.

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
| [Optional extractor](extractors.md) | Read one authorized source, read and write only its private Raw destination |
| [Dreamer project reader](project-sources.md) | Read selected repositories with local Git, GitHub CLI, GitHub MCP or a separate read-only App |
| Gateway project tools | Read selected GitHub repositories with a separate read-only App |

Set the [instance policy](dreamer-sources.md#instance-policy) before choosing a connector. Identify the permitted provider, fallback, document collections and operations. If the instance already has a native connector such as Notion in Claude Code, [check the scheduled launcher](dreamer-sources.md#check-native-access) first. Use a private `BRAIN_DREAM_SOURCES_FILE` for [native Claude Code connectors](dreamer-sources.md#use-a-native-claude-code-connector) or direct worker endpoints. For a shared Claude Code profile, [pin each native connector](dreamer-sources.md#pin-one-connector) to keep unrelated servers from starting. Leave the file variable unset to disable both.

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

Follow the [local subscription and scheduling guide](workers.md). For the standard launcher, confirm that the instance permits the [provider and fallback](workers.md#instance-and-provider-settings) before signing in under the worker account. Claude-only jobs need both `BRAIN_DREAM_PROVIDER=claude` and an explicit `BRAIN_DREAM_MODEL` such as `opus`. If the installation already provides a different launcher, follow its authentication instructions. The Indexer loads the pinned embedding weights on first use. Check model and data handling with the intended work accounts before ingesting work data.

## 5. Bring up one serving path

- **Hybrid.** Follow the [Supabase instructions](supabase.md) to create the database roles, configure OAuth and package the MCP handler.
- **Local on a separate Mac.** Follow the [local runbook](../deploy/local/). Pass the new Raw and Wiki names and the new App to `manage.py init`. The local bootstrap writes the configuration used by `manage.py run`; use that file for this path. Use this instance's HTTPS URLs, OAuth realm and databases. The standard local stack uses fixed ports, Compose name and LaunchAgent labels, which suit a separate host.

Run the [synthetic acceptance exercise](deployment.md#first-end-to-end-check) and choose the [monitoring sources](monitoring.md#choose-monitoring-sources) installed on your worker. Verify a capture, Wiki citation and indexed search with your own credentials. All readers of an instance share the same trust boundary. Keep a second installation completely separate.

## Search with citations

Install the current schema, Indexer, gateway and client instructions together. The same read scope and credentials apply. Older clients can continue verifying results with fetch. See [cited passages](../mcp/README.md#cited-passages) for conditions and [passage coverage](../benchmarks/README.md#passage-coverage) for the offline check.

## Search for derived decisions

Upgrade the ranking function with the existing schema deployment procedure. No reindex, data migration, extra job, permission or model call is required. The check uses the current index snapshot inside the same query. See the [retrieval contract](../mcp/README.md#retrieval-contract) for historical and audit reads.

## Configure a mental model

Deploy the gateway with the existing read permissions. Pick a standing question, for example “What should the station crew check before leaving?” Review the full paragraphs and their evidence in the private Wiki. Start with one to three active pages in a single explicit context. Use direct pages without dependencies. The entries refer to line offsets below a heading, counting blank lines. In this example the heading is followed by a blank line and a cited statement.

```sh
deno run --allow-env=LOG_TOKENS,LOG_STREAM scripts/model_section.mjs owner/raw safety 2 < wiki/tower.md
```

Run the helper from the code checkout with the Markdown file on stdin. Keep YAML debugging variables unset. Replace `owner/raw` with the configured repository name. Put the returned selector, including its hash, into the private Wiki repository at `.brain/mental-models.json`. This file stays outside indexed pages. It contains selectors only.

```json
{"version":1,"models":{"station":{"context":"station","pages":[
  {"id":"tower","path":"wiki/tower.md","sections":[
    {"anchor":"safety","lines":[2],"hash":"replace-with-the-generated-hash"}
  ]}
]}}}
```

Choose a lowercase slug beginning with a letter, up to 48 letters, digits or hyphens. The registry limit is 32 KiB. Each page must have an explicit stable ID, at most five path components and no more than 128 KiB. Select up to four sections per page and six increasing offsets per section. Each selected line ends with generated source references backed by unique immutable Raw pins. The combined response text is capped at 5,000 characters.

A wording correction with unchanged citation slots is read at the new revision. Changes to source pins, selected section layout, validity, supersession, context or visibility require review. Read the updated section and its evidence before regenerating a selector. Removing the slug disables it. No data backfill or schema upgrade is needed. See [read behavior](../mcp/README.md#mental-models).

## Optional retrieval measurements

Both comparisons default to off. Set either switch to `1` on a hosted gateway to enable it. The switches are `BRAIN_SHADOW_NUMERIC` and `BRAIN_SHADOW_SYNTHESIS`. Restart the hosted worker after configuration changes and refresh the client's tool list. Check that the translated question field appears only when the synthesis comparison is available. See [eligibility, permissions and costs](../mcp/README.md#shadow-evaluation).

## Dreamer context

With a model provider, [Wiki exploration](dreamer-graph.md) is enabled by default for ingestion and ordinary review. The provider may receive up to two additional same-context pages. Use `BRAIN_DREAM_GRAPH=0` on the worker to disable this. No extra permissions are required.

The separate [isolated page review](dreamer-graph.md#review-isolated-pages) requires a current pgvector generation and a Git-backed worker. Use the existing read-only semantic connection and the same configured model subscription. Preview with read-only Wiki access. Only publication uses the existing Wiki writer. No new permission, collector or scheduled job is required.
