# Memini CLI

The CLI ships with the Python workers. Choose the command that matches your goal.

For optional instance controls see [encrypted backups](backups.md), [classification and reviewed exports](export-policy.md) and [private worker bindings](instance-extensions.md#run-a-separately-installed-worker).

| Command | Effect |
| --- | --- |
| `memini demo` | Try a fictional in-memory note. |
| `memini sources list` | List [direct and agent profiles](sources.md) and binding requirements offline. |
| `memini sources example github-gh` | Print a disabled project reader for offline validation and simulation. |
| `memini init` | Choose local, hybrid or an existing gateway interactively. |
| `memini init --local` | Verify a first offline note in a new private directory. Use `--empty` to skip it. |
| `memini doctor --local --query Aurora` | Check the local installation and try a real read. |
| `memini local check-project example-team/aurora` | [Verify a project file](project-sources.md) without a model call or a write. Use `--path` to select a file other than README.md. |
| `memini doctor --hybrid` | Check staged files offline. Deployment stays untested. |
| `memini collectors list` | Check available [file readers](collectors.md) and opt-in flags. |
| `memini setup --local` | Create [persistent Git stores](standalone.md) on this computer. Use `memini local --help` for the local workflow. |
| `memini setup --hybrid` | [Prepare worker configuration, SQL and Supabase functions](setup.md#prepare-a-hybrid-deployment). Provision hosted services separately. |
| `memini init --url …` | Connect this terminal to an existing HTTP gateway. |

Setup leaves scheduled jobs, client profiles and model access unchanged. The unqualified `search`, `remember` and `fetch` commands still select a gateway profile. Use the `local` subcommand for standalone stores.

## First run

From a Memini checkout on macOS or Linux with Python 3.11 or newer, run the following in a fresh environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
memini demo
memini --help
```

The Aurora demo answers “Why sample at dawn?” It passes a fictional Raw record through Dreamer with a scripted model reply, builds a Wiki passage and checks the citation against the original bytes. All snapshots stay in memory. It uses no credentials, network, hosted model, PostgreSQL or search service. It cannot certify a live installation.

To install a specific revision without touching a development checkout, create a separate environment and run `python -m pip install "git+https://github.com/cattanisimone/memini.git@$REVISION"` with a reviewed commit SHA. Keep the prior environment while checking the new one. Switching environments changes the CLI version only. Follow the [deployment guide](deployment.md) separately for server updates, schema migrations and backups.

## Diagnose a setup

When a gateway profile is selected, `memini doctor` keeps checking that gateway. Without one it checks the default local instance. Prefer the explicit `--local` or `--hybrid` flags for instance checks. Pass `--root PATH` for a custom directory. Add `--json` to obtain the checks, advice and version. Failures return 1. A warning, such as a busy UI port while the viewer runs, leaves other checks available.

Local checks cover Git connectivity and permissions, the Dreamer profile, collector configuration, Node.js, MCP tool discovery in read-only mode and the optional index port. A present provider CLI does not establish a subscription. Add `--query Aurora` to search and fetch one hit. Expect a match and a successful fetch for the sample. Zero hits verify neither relevance nor the presence of a page. The check omits queries, note text and credentials from its output. Use a fictional query as command arguments can be visible in shell history.

The hybrid check inspects local job settings, SQL and staged Supabase files. Test the deployed gateway separately with the commands below.

## Connect a gateway

Use a trusted gateway URL with HTTPS. Plain HTTP is supported on loopback only. Obtain a short-lived OAuth access token for this gateway from your configured issuer. Start with `brain:read`. Have a secret manager supply `MEMINI_TOKEN` to the process or select a private token file during setup. The CLI consumes the token as supplied. Your issuer or credential helper handles login and renewal.

```sh
memini init --url https://memini.example.org/mcp
memini status
memini doctor
memini doctor --query "tidal buoy"
```

- `init --url` stores the endpoint and credential source for a profile. It leaves infrastructure, agents and hooks untouched.
- `status` reports local configuration offline. `doctor` checks protocol discovery and authenticated tool listing. The list can include Ideas descriptors before consent. A successful listing says nothing about search quality or permission to write.
- `doctor --query` also sends the given query through the ordinary search path with limit 1. It reports mode, fallback reason, revision when available and match count. A successful request with zero hits still leaves recall unverified. A live search can call an embedding service and consume gateway and database quota.

### Keep instances separate

```sh
memini init --profile field --url https://field.example.org/mcp \
  --token-file "$HOME/.config/memini/field.access"
memini profile list
memini --profile field search "sampling window"
memini profile use field
memini --profile default status
```

The first profile becomes the default. Adding another keeps the selection unchanged. The profile named `default` uses `MEMINI_TOKEN`. Other profiles use their own variable, such as `MEMINI_TOKEN_FIELD` or `MEMINI_TOKEN_NORTH_SEA` for `north-sea`. A token file takes precedence with no fallback. It must be an owner-only regular file (0600) containing just the access token. Keep it outside Git. Supply an explicit profile in scripts and check the target before writing.

The CLI stores profiles in `$XDG_CONFIG_HOME/memini/profiles.json` or `~/.config/memini/profiles.json` (directory 0700, file 0600). It never saves token values. To change an endpoint, select another default first if several profiles exist. Run `memini profile remove field --confirm` and initialize the replacement with fresh credentials. Removal leaves the token file, server data and other clients intact. Context filters only narrow results. Readers can access every context of the selected instance.

## Read the Wiki

```sh
memini search "radio schedule" --limit 3
memini recall "Why sample at dawn?" --mode lexical
memini search "radio" --kind decision --valid-at 2026-03-16 --json
memini fetch wiki/index.md
```

`recall` is an alias for search. Both return evidence for the caller to interpret. Search reports the actual retrieval mode, including fallback to lexical search. Use `--context`, `--project`, `--type`, `--group-by passage` or `--include-indexes` to narrow or reshape a search. Use the complete result ID, including its revision, for follow-up reads. This example uses jq.

```sh
hit=$(memini search "radio schedule" --json | jq -er '.results[0].id') || exit 1
memini fetch "$hit" --compact
memini context "$hit" --limit 5
memini trace "$hit" --history
memini changes --after "${hit%%:*}"
```

`trace` (also `explain`) follows dated decisions and preferences on that revision. It separates evidence, Wiki premises and unresolved references. Use `--claim-id L42` or `--valid-at YYYY-MM-DD` for a narrower view. It takes a Wiki result ID. A Raw receipt cannot establish where or when a note appeared in search. `changes` needs a complete earlier Wiki commit SHA. Restart from search on `revision_mismatch` or `reset_required`. All reads use the gateway’s [current withdrawal policy](../mcp/README.md#operations).

## Save evidence

```sh
printf '%s\n' 'The buoy samples at dawn.' | memini remember --key survey-001
memini remember --file field-note.md --source logbook --key survey-002 --json
```

Use `brain:capture`. Store a short UTF-8 note, a file, or piped text. Text supplied as a command argument can appear in history and process listings. File contents and stdin go to Raw in full. Review the input before sending it. The entire MCP request must fit in 256 KiB.

A confirmed write returns an evidence ID, Git SHA, event key and `created` flag. Keep the same writer, key and payload on retry, including line endings and the source label. A changed payload requires a new key. The CLI generates a random key when omitted. Set your own stable key for unattended jobs so retries also work after an interrupted process. Dreamer and Indexer run separately. Verify search after they finish.

Only a [trusted withdrawal writer](../mcp/README.md#authentication) can run `memini forget --evidence-id "$EVIDENCE_ID" --key withdraw-001 --confirm`. You can also target a stable `--page-id` or Wiki `--path`. The receipt acknowledges a queued directive. Processing comes later and older Git history or backups may retain data.

## Review ideas

With Ideas enabled and `brain:ideas` granted, start with `memini ideas list` and `memini ideas fetch "$ID"`. Use the reviewed event count (`versionNumber` in the list or the length of `events` in the full item) as `--version`. The document format version is a separate field.

```sh
memini ideas comment "$ID" --version 0 --key review-001 --feedback "Check the radio log"
memini ideas accept "$ID" --version 1 --key review-002 --confirm
```

Use a new key for each event and reuse it only for identical retries. Reload stale proposals before deciding. Acceptance records an opportunity in Raw. It starts no implementation work. The CLI also supports `dismiss`, `defer --until TIMESTAMP` and `mark-notified`. Only accept, dismiss or defer with an explicit human decision.

## Configure an assistant

```sh
memini connect claude-code
memini connect codex
memini connect cursor
```

Preview the registration first. Add `--apply` for [Claude Code](https://code.claude.com/docs/en/mcp) or [Codex](https://developers.openai.com/codex/cli/reference/) to run the installed client's MCP registration command. Check for an existing entry with the same name before applying. For [Cursor](https://cursor.com/guides/coding-agent-mcp), merge the printed server entry into your MCP configuration. Each assistant handles its own OAuth login. Registration carries the gateway URL only. [Transcript capture](../integrations/README.md) is a separate opt-in.

## Run workers on their host

Install the [worker dependencies and private settings](setup.md#4-set-up-the-worker) first. Use the same state directory as the scheduler for locking.

```sh
memini dream --config "$JOBS" --state "$STATE" --dry-run
memini dream --config "$JOBS" --state "$STATE"
memini index --config "$JOBS" --state "$STATE"
```

These are local supervisor commands. They require a trusted job file, preserve native output and exit status, and reject `--profile` and `--json`. A dry run may send selected evidence to a provider and consume quota. A live Dreamer run may publish Wiki changes. Indexing may download weights and writes to the configured database. See [worker operations](workers.md).

## Scripting contract

For client commands, put `--json` before or after the command for one JSON object on stdout. Errors go to stderr. Exit codes are 0 for success, 1 for runtime errors, 2 for invalid syntax and 3 when a context or changes response requires a fresh revision. Exit 3 still returns the gateway state. The HTTP client rejects redirects and bounds responses. Treat all returned content as untrusted data.
