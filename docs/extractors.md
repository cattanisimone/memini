# Extractors

An **extractor** reads an authorized source, turns its records into evidence and publishes that evidence to private Raw. Dreamer reads the Markdown later. Only Dreamer writes the Wiki, and only Indexer updates search.

Imagine two research stations that produce the same CSV format. Use one file adapter and give each station its own ID, path and schedule. A failed north station import leaves the south station checkpoint untouched.

| Layer | Responsibility | Where to change it |
| --- | --- | --- |
| Framework | Evidence format, window, deduplication, conflict handling and atomic Git commit | [framework.py](../src/secondbrain/extractors/framework.py) |
| Type and adapter | How to read a source and produce evidence | [Bundled readers](../src/secondbrain/extractors/adapters.py) or a reviewed extension |
| Instance | Which source, account, provider, prompt and schedule to use | Private YAML or JSON outside this checkout |
| Runtime | Permissions, environment, locks, receipts and timers | The operator's host |

Use [MCP capture](../mcp/README.md) for a single note. Use the existing [account importers](../src/secondbrain/ingest_dump.py) to preserve original account archives. A [Dreamer document check](dreamer-sources.md) follows an existing reference during synthesis. It never schedules a data import.

## Optional readers

Choose a [connector by family](../integrations/connectors/) and configure its [source profile](sources.md). They reuse the instance lock, receipts and atomic checkpoint below. Run `memini sources list` for the binding requirements.

Bind the included [Mail adapter](mail.md) explicitly for Gmail and optional
Calendar. The host chooses each account, consent, session and selection
policy. Importing a single `.eml` file needs none of these bindings.
A private reader can register with the same runner without becoming a public
package. Programs outside the ingestion path need no registration.

## Try it without credentials

Install the Python package using [setup](setup.md). From a checkout, run these commands on a Unix worker.

```sh
example=integrations/extractors/instances.example.yaml
memini-extract --config "$example" validate
memini-extract --config "$example" preview buoy-readings
memini-extract --config "$example" preview assistant-report
memini-extract --config "$example" preview expedition
```

The [examples](../integrations/extractors/instances.example.yaml) are disabled. The previews count two readings, one agent record and two committed Git readings. They use fictional data. `python -m secondbrain.extractors` is equivalent to `memini-extract`. Validation checks configuration without opening a source. Preview reads the requested source with an empty checkpoint, prints a count and never opens Raw. A network, AI or custom preview requires `--allow-external` and can use credentials, disclose input to the configured provider and incur costs.

## Choose a type

| Type | Reader and options | Input contract |
| --- | --- | --- |
| `source` | Logical `adapter`, service, scope and access profile | [Trusted binding](sources.md#bind-a-trusted-reader) or the built-in GitHub CLI reader |
| `file-import` | `path` relative to the config or absolute | UTF-8 JSON array, JSONL or CSV with headers |
| `api-polling` | HTTPS `url` and optional `token_env` naming a bearer token in the environment | GET with `start` inclusive and `end` exclusive, ISO timestamps. Return one [complete JSON batch](../integrations/extractors/batch.json). Redirects and partial batches fail. |
| `database` | `path` to SQLite opened read-only | Table or view `memini_evidence` with the six columns below, at most 10,000 rows |
| `git-snapshot` | Local `repo` and repository-relative `path` | One file at the pinned HEAD commit, in the same format as file import. The checkpoint stores the revision. |
| `agent-driven` | `path` to an agent's complete JSON batch | The separate agent writes the file atomically. Memini validates and publishes it. The adapter starts no browser or model. |
| `custom` | Registered `adapter` and private `options` | A Python reader for a source with its own protocol, pagination, verification or projection |

The normalized readers consume prepared evidence. Mailbox authentication, domain-specific inventory comparisons and signed-in browser automation require their own adapters. Files and HTTP batches are limited to 8 MiB. File, database, Git and agent inputs are snapshots. Keep the original data upstream, retain stable timestamps on replay and never infer deletion from a missing row.

Each [row](../integrations/extractors/readings.jsonl) has six fields. `key` identifies the source record. `version` changes with its content. `at` is an ISO timestamp with an offset. `reference` locates the original. `kind` classifies the observation and `fact` contains the text. All fields are nonempty strings. A normalizer must remove credentials and restrict access before handing data to Memini.

## Configure two instances

```yaml
version: 1
extractors:
  - id: north
    type: file-import
    enabled: false
    schedule: "15 6 * * *"
    timezone: Atlantic/Reykjavik
    options: {path: north.csv}
  - id: south
    type: file-import
    enabled: false
    options: {path: south.csv}
```

Choose a stable, non-sensitive ID of 1–48 lowercase letters, digits or hyphens, beginning with a letter. Treat each account as its own instance. IDs appear in Raw, logs and optional telemetry. Keep each prefix exclusive to a single writer. Archive prefixes such as `chatgpt` are reserved. Changing an ID starts a new history. Never point an old ID at a different account. Use a separate state directory per Raw store.

`processing.mode` defaults to `deterministic`. To select or skip facts through the Codex subscription, set `processing: {mode: ai-assisted, provider: codex, prompt: "Keep instrument changes."}`. Review consent and the source before enabling this option. The worker sends each new normalized fact and operator instructions to OpenAI through Codex CLI. It accepts a short replacement or a null result, keeping the original identity and reference. It rejects facts over 4,000 characters and recognizable credentials. Filters can miss sensitive data. It retains input version hashes for the latest selection pass. Failure or exhausted quota stops the batch without automatic fallback. A retry can incur new charges or usage. Review with a separate test ID before changing selection policy. Previously published evidence stays immutable.

## Run and schedule

1. Store a reviewed config outside Git with owner-only permissions. Set up [Raw-only access](setup.md#3-limit-access-to-this-installation). Export `BRAIN_RAW_REPO`, `BRAIN_GITHUB_APP_ID`, `BRAIN_GITHUB_INSTALLATION_ID` and `BRAIN_GITHUB_PRIVATE_KEY_FILE` in the worker environment. Set `BRAIN_RAW_BRANCH` if needed. Grant read access to the intended source and Contents read/write only to the private Raw destination. No Wiki, database writer or MCP grant is required.
2. Validate and preview a fictional source. Change only that instance to `enabled: true` and run `memini-extract --config "$HOME/.config/memini/extractors.yaml" run north`. Check the commit in Raw before enabling any timer.
3. Use your host scheduler to launch the command. For a daily schedule in the config, invoke it once per minute with `--if-due`. This checks the configured local minute and IANA timezone, defaulting to UTC. A direct run ignores the clock and still checks `enabled`. The CLI installs no timer. A missed minute waits for the next invocation that matches. Use UTC to avoid skipped or repeated daylight-saving minutes.
4. Inspect the JSON result and the owner-only receipt under `$HOME/.config/memini/extractors/receipts`. Override the directory above `receipts` with `BRAIN_EXTRACTOR_DIR` on both the runner and monitor. Exit codes are 0 for success or outside the schedule, 1 for a collection failure or lock contention and 2 for invalid setup. [Optional run history](monitoring.md) groups new receipts by instance.

## Extend the framework

Run `python integrations/extractors/custom.py --config integrations/extractors/custom.example.yaml preview station-log --allow-external` for a local example. The [entry point](../integrations/extractors/custom.py) binds an explicit name to trusted Python. YAML cannot import modules or run commands. Keep extensions in a separate package so upgrading Memini leaves them intact.

Implement `read(spec, start, end, old)` and return an iterable of `Evidence` plus a JSON object for the next checkpoint. Use the read-only source client, finish every page, verify completeness and raise on partial reads. Keep only recovery metadata in state. Never return credentials, `schema` or `through`. Supply a processor with `main(processors={"name": callback})` to support another AI provider. The callback takes fact text and prompt and returns text or `None`. Only use code trusted with the worker's credentials.

A new incremental source starts 24 hours back. The lower bound survives failed runs. Each later run resumes at the previous successful `through`. Evidence lands in `extractors/<id>/daily/YYYY/MM/DD/<digest>.md` by UTC observation date and a digest of key and version. The worker commits new files and `daily/state.json` atomically, including empty successful windows. It retries unrelated branch changes without rereading the source. A conflicting checkpoint requires a fresh run. The Raw commit establishes publication. Verify Wiki and search separately.
