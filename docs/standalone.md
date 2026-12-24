# Memini on one computer

Use this path when Raw and Wiki should stay in local Git repositories and your assistant can launch an MCP command. A separate [Mac-hosted recipe](../deploy/local/README.md) serves remote clients over HTTPS with GitHub storage. Neither recipe makes a remote assistant or model run offline.

## First note

Install [uv](https://docs.astral.sh/uv/), Git and Node.js 22+ on macOS or Linux. Downloading software requires network access. The note exercise runs locally.

The [guided installation](../README.md#install-locally) uses `memini init`. For automation, `memini init --local` does the same offline trial in a new directory and prints a read-only MCP entry. A failed trial discards the staging directory. Repeating the command on an existing instance preserves its settings and leaves the queue alone. Choose `--empty` or use the lower-level setup path below to start without a sample.

If you have already installed the CLI, skip the first command. If you have already initialized this instance, start with `memini local status`.

```sh
uv tool install --python 3.12 'memini-workbench[local]'
memini setup --local
memini local status
memini local remember "The buoy samples at dawn." --key first-note
memini local dream
memini local search "buoy"
memini local ui
```

If the shell cannot find `memini`, check the directory printed by `uv tool dir --bin` and your PATH. With a reviewed checkout, a [virtual environment](cli.md#first-run) and `python -m pip install '.[local]'` also work. To pin a revision, append `@<full-commit-SHA>` to the Git URL. Use a single installation with both extras `[local,embeddings]` if you need both sets of dependencies. The CLI serves multiple roots.

The default location is `~/.local/share/memini/local`. To choose another location or port, start with the following commands. Use the same root for every operation. Choose a new directory outside any code checkout, shared drive or synced folder. Give each instance its own port. The port is part of every immutable source URL.

```sh
memini setup --local --root "$HOME/.local/share/field-notes" --port 8789
memini local --root "$HOME/.local/share/field-notes" status
```

Setup creates a private directory with bare Git stores `raw.git` and `wiki.git`, settings in `memini.json` and a Dreamer profile in `instance.toml`. Running setup again verifies the stores and preserves the files. A remote, an unrelated directory or a different mode stops setup. Hosted client profiles and background jobs stay separate.

- `remember` writes one UTF-8 note to Raw. Omit the text to pipe it on stdin. The serialized payload limit is 12,000 characters. Retrying the same key and text returns the original commit. A changed payload requires a new key.
- `dream` calls the normal Dreamer checks and publisher. The default offline writer quotes a note and cites its Git revision. A short ID in the title distinguishes notes with similar first lines. Markdown in pasted text stays literal. The offline writer works on plain notes and performs no model inference. Run it again after adding notes. There is no automatic ingestion.
- `search` matches words against the current visible Wiki snapshot and returns pinned IDs. Use `memini local fetch 'SHA:wiki/path.md'` with a returned ID. The lightweight search supports context, project, type and grouping filters through MCP. Dated claim filters require the optional database.
- `ui` serves the [Control room](http://127.0.0.1:8787/) in the foreground on IPv4 loopback. The map shows actual local components. Follow a Wiki citation to a plain-text copy of the referenced Git blob. The viewer cannot write, provision integrations or expose a general filesystem. Anyone able to reach this machine's loopback interface can read visible content. Use a trusted computer. Stop it with Ctrl-C.
- Use `memini local --json status` for machine-readable revisions. Status reports configuration and Git access. Verify retrieval with a real query.

## Connect an assistant

Preview the entry for your client. For a custom instance include `--root PATH` after `--local`.

```sh
memini connect codex --local
memini connect claude-code --local
memini connect cursor --local
```

For Codex or Claude Code, check for an existing `memini-local` entry before adding `--apply`. Cursor prints JSON for manual integration. Grant `--allow-capture` only if you want to let this client write notes. Preview and application use the same setting. Refresh the registration after changing the executable path.

Register the installed executable as a **stdio** server in a trusted local client. Use the absolute path printed by `command -v memini` if the client has a different PATH. For clients that accept JSON, this example uses the default root.

```json
{
  "mcpServers": {
    "memini": {
      "command": "memini",
      "args": ["local", "mcp"]
    }
  }
}
```

For another root insert `"--root", "/absolute/instance/path"` after `"local"`. The child process exposes `search`, `fetch`, `explain` and `changes`. A vector-enabled instance also exposes `context`. It shares the gateway's tool implementation, citation rules and withdrawal checks. No TCP listener, OAuth registration or GitHub token is needed.

Append `"--allow-capture"` after `"mcp"` only for a trusted writer. This adds `capture` for plain notes. Use the following arguments to test a retry. The CLI and local clients share one writer identity.

```json
{"kind":"note","key":"first-note","payload":{"text":"The buoy samples at dawn."}}
```

Run `memini local dream` before searching for a new note. Read-only clients cannot write via the tools. Clients and other programs with the same OS identity may still have access to the files. A cloud-backed assistant can send retrieved excerpts to its provider. No passive capture, project lookup, mail reader, Ideas service or schedule is enabled by this setup.

## Choose a model

For optional [project access](project-sources.md), add a private `projects.json` in the instance directory. Test a read with `memini local --root "$INSTANCE" check-project example-team/aurora`. Model-backed Dreamer runs can cite a verified file even when both memory stores are local. Offline transcription ignores these settings. Back up this access policy separately.

During guided setup you can save a provider and model for this instance. For unattended setup the equivalent is `memini init --local --provider claude --model sonnet`. Memini keeps the preference in `memini.json`. Both the first note and plain `memini local dream` stay offline. Running `memini local dream --configured` explicitly uses that saved choice for one pass. Selecting a hosted model may incur usage charges and sends selected excerpts to its provider.

Use the default offline writer first. To send selected Raw and Wiki excerpts to a provider, sign in under the worker's account and explicitly choose **one** of the following commands for that pass.

```sh
memini local dream --provider claude --model sonnet
memini local dream --provider codex
```

The local launcher calls the selected subscription directly, with no cross-provider fallback. Claude supports `opus`, `sonnet` and `haiku`. Codex uses the [worker model](workers.md#instance-and-provider-settings). Check provider permissions and quota before continuing. Previously processed notes retain their checkpoints.

Keep the shared Dreamer defaults or add preferences to the private `instance.toml`. Put `preferences.md` alongside it and keep both files readable only by the owner. The guidance file is UTF-8 and limited to 4,096 bytes. The offline writer ignores model guidance.

```toml
format = 1

[agents.dreamer]
page_limit = 6
review_when_idle = false
guidance_file = "preferences.md"
```

### Sensitivity labels

A model-backed Dreamer can use [instance guidance](workers.md#instance-and-provider-settings) to classify pages. For example, put the following instruction in the Markdown file selected by `guidance_file`.

> When supported by evidence, use the classification dimensions `sensitivity` with paths `internal` or `confidential`, and `ownership` with `company-ip`. Leave uncertain dimensions absent. Preserve existing owner classifications.

Labels describe a page. An optional [export policy](export-policy.md) enforces allowed labels for a reviewed text copy and can restrict provider calls. Client reads and backups retain the full content. The offline writer quotes notes without assigning sensitivity. Keep restricted material in a separate instance with approved clients, storage and providers. Never rely on missing labels to establish that a page is safe to share.

## Optional multilingual search

For local E5 embeddings, install the `[local,embeddings]` extras together and start Docker with Compose v2 on a local Unix socket context. Use a separate environment for the expanded installation if you already have the CLI. Keep the prior environment available during upgrades.

```sh
uv venv --python 3.12 .memini-vector
uv pip install --python .memini-vector/bin/python 'memini-workbench[local,embeddings]'
. .memini-vector/bin/activate
memini local index
memini local search "boa"
```

Indexing creates a dedicated Compose project with a loopback-only random PostgreSQL port and a named volume. It downloads the pgvector image and the revision-pinned multilingual E5 weights on first use. Model execution stays local. Use `--image pgvector/pgvector@sha256:<digest>` on first index creation to pin a reviewed image. Store `vector.json` privately. It contains database credentials. Queries use a separate reader role.

Run `memini local index` after Dreamer changes the Wiki. Check the returned Wiki revision. A stale withdrawal ledger blocks retrieval. Run `memini local stop-index` to stop the database and resume word search. The volume is retained. Restart the UI and stdio client after switching modes and use the same Python environment with embeddings installed.

## Backup and recovery

Use [encrypted snapshots and verified restore](backups.md) to protect Git history, or make a manual copy. Scheduled encrypted backups require explicit setup.

For a manual copy choose a protected destination, such as an encrypted external drive or a folder of encrypted archives synchronized by your storage provider. Keep the live repositories outside synchronized folders. Stop clients and writers, stop the optional index and back up the entire private instance directory to protected storage. Keep the installed version and model preferences with the backup. Git retains prior versions, including withdrawn material. Restrict access to all copies. A database volume is a separate copy of derived data.

To verify a restore, use an isolated machine or account with the same port, no running writers and no access to the original Docker daemon. Restore the directory with owner-only permissions. Check both bare stores with `git fsck`, then run `memini local status`. Rebuild a configured index with `memini local index`. Verify one search, fetch and citation before reconnecting clients. Avoid running two copies with the same Compose project on the same host.
