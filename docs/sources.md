# Connect a source

Start with the [connector directory](../integrations/connectors/) for prerequisites
and disabled configuration examples by family.

A source is a set of records to collect. A profile identifies a way to read them.
One installation includes both direct and agent connectors. All examples start
disabled. Listing profiles opens no account, reads no credential, runs no model
and creates no schedule. It describes the package defaults. Check your private
configuration for active jobs.

## Try a plan offline

Use a private directory outside the checkout. Choose a new filename.

```sh
memini sources list
memini sources example github-gh > board.yaml
memini sources validate --config board.yaml
memini sources simulate --config board.yaml sample-projects
```

Simulation applies the deterministic selection rules to one fictional “Orbit launch
decision” per container. It reports counts and a coverage ceiling. It never uses a
binding or an AI model. The JSON form of the example is also a valid instance file.

| Source | Direct profile | Agent profiles | Unit of collection |
| --- | --- | --- | --- |
| Mail | `gmail-api` | `gmail-mcp`, `outlook-mail` | One message in an allowed label or folder |
| Calendar | `google-calendar-api` | `google-calendar-mcp`, `outlook-calendar` | One event occurrence on a named calendar |
| Chat | | `slack-search`, `slack-history`, `teams-chat` | One referenced message, optionally linked to a thread |
| Meeting notes | | `notion-notes`, `granola-notes` | Changed note sections, optionally linked to an event |
| Projects | `github-gh` | `github-projects`, `linear-issues` | Issue card and changes to selected fields |
| AI conversations | | `chatgpt-browser` | Attributed user text, assistant text, summary or candidate |

**What runs immediately?** The built-in Projects reader can use an existing authorized
GitHub CLI session. Every other profile requires a trusted instance binding. The package
provides Google API and tool readers, Work IQ projections, a Slack search adapter,
meeting-note and conversation adapters, and a shared page contract. The host supplies
the authorized transport, including any client-specific parsing. Slack history,
GitHub Projects over MCP and Linear require a host implementation of the page contract.
A listed service conveys no access or guarantee of availability.

The [file readers](collectors.md) have their own enablement and receipts. Import a
WhatsApp excerpt or a ChatGPT JSON file there. There is no live WhatsApp connector.
An agent that uses a browser can supply AI conversations with partial coverage.
A model that classifies mail does not change how the mailbox is accessed.

## Use GitHub Projects directly

In the generated example replace `access.binding` with the exact GitHub login
and `scope.boards` with a list of permitted `organization/number` strings.
Authorize only boards whose issue titles and card fields you may read, including
cross-repository items. The board is the read boundary. A query only narrows the
view. Use a dedicated account if a board contains material the worker must never see.

The reader checks the active login and runs fixed [Projects queries](https://docs.github.com/en/graphql/reference/projects)
through `gh api graphql` on github.com. No login or permission change is performed.
The account needs [project and issue read access](https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/using-the-api-to-manage-projects).
Each board lists up to 25 cards per page. Set `options.query` to a board filter and
`options.fields` to up to ten exact names. Status is the default. Supported values
include text, single selection, number, date and iteration. The card contains the
issue number, title, state, link and chosen fields. Drafts and pull requests are
skipped. A missing field, hidden issue or formerly populated board returning no
issues stops the batch for review. Absence never implies closure. Claims about
initiative importance, private fields and follow-up on transferred issues stay
with your host.

1. Run `memini sources preview --config board.yaml --local-root ~/private-notes --allow-external sample-projects` against an existing local instance. This reads the live board with an empty checkpoint. It can use quota even when disabled. It prints a count and writes no Raw data.
2. Review scope and output, then explicitly set `enabled: true` in the file. Use `memini sources run --config board.yaml --local-root ~/private-notes sample-projects`. Run `memini local --root ~/private-notes dream` separately to publish cited local pages.
3. For a hosted writer, deliberately omit `--local-root` and follow the [Raw-only setup](extractors.md#run-and-schedule). Use one destination per configuration. Only `run` publishes. A local note exceeding 12,000 serialized characters fails the entire window. Reduce the selected content before retrying.

## Configure an agent

```yaml
version: 1
extractors:
  - id: orbit-chat
    type: source
    adapter: chat
    enabled: false
    options:
      service: slack
      access:
        method: agent_mcp
        binding: team
        tool_profile: slack-search
        agent_profile: reader
      scope:
        channels: [C_ORBIT, C_ALERTS]
        never_read: [C_PRIVATE]
        direct_messages: false
        group_messages: false
      quiet_minutes: 30
      rules:
        - channel: C_ORBIT
          select: mentions_or_followed_threads
          priority: high
          output: excerpts
        - channel: C_ALERTS
          include: [incident, launch]
          exclude: [rehearsal]
          output: summary
      ai:
        classify: false
        summarize: brief
        instructions: "Keep decisions, owners and open questions."
      limits: {max_pages: 20, max_records: 1000, max_chars: 200000}
```

Use stable IDs, never a wildcard. List only authorized containers. An overlap with
`never_read` is invalid. The reader must constrain metadata as well as messages
before retrieval. A post-filter cannot enforce a read prohibition. Use separate
grants for direct and group messages. Use `channels/channel`, `calendars/calendar`,
`labels/label`, `boards/board`, `collections/collection` or `projects/project` for
the scope list and single rule selector respectively.

- Each group has at most one rule. The default keeps permitted extracts. A high priority group is read first. When a limit is exceeded the whole window waits. No low priority data is silently discarded. Limits apply to pages, records and text characters per run. Detail calls and retries can add cost.
- `include` keeps a record matching any literal phrase, ignoring case. `exclude` always wins. Mail rules can also set `senders` and `exclude_senders` with exact addresses or domains. An unknown sender fails a sender filter. These are selection rules after reading.
- `output: original` requires verified full coverage of the declared fields. It rejects selection filters, a classifier, truncation and search-only profiles. Credentials are redacted. This is not a service backup. `excerpts` keeps selected text. `summary` keeps only a generated summary with provenance and requires a separately approved model. An incoming summary always retains its origin. A complete page of search results can still have partial coverage.
- `ai.classify` and `ai.summarize` take independent model aliases or `false`. Customize `ai.instructions` for the instance. The host chooses each provider and model, including the reader. A small compatible reader such as Haiku is an option. No fallback is automatic. Keep model steps tool-free and authorize the data sent to each provider separately. A remote reading agent can see results before local selection. Apply any required exclusions upstream. Check the [model policy](export-policy.md) before connecting external services.
- Calendar looks back three days and forward fourteen by default. Change `past_days` and `future_days` separately. Keep recurring occurrence IDs stable. Google keeps status, title and times and excludes descriptions, meeting credentials in conference fields and attendees. Cancellations require explicit evidence. The historical [Mail and primary Calendar](mail.md) contract remains available.
- `quiet_minutes` delays the chat window. The host can group bursts, follow threads and enforce a per-thread quiet period. `settle_minutes` delays note collection by 30 minutes by default. List by last edit, including older meetings with recent changes. `sections` defaults to `[notes, summary]`. `transcript` requires an additional host grant. An optional agenda callback links a unique timed match. Keep uncertain matches unlinked. No agenda is contacted by default.

## Bind a trusted reader

The [code map](../src/secondbrain/connectors/) lists the readers by family.
The imports below target the reorganized source tree. Existing launchers using
`secondbrain.extractors.source_agents` and `secondbrain.extractors.sources` continue
to work, including on earlier builds that predate the new paths.

Instance code passes bindings to `secondbrain.extractors.runner.main`.
There is no executable or credential in YAML. The runner accepts `--config FILE`,
optional `--local-root DIR`, then `validate`, `simulate ID`, `preview ID --allow-external`
or `run ID`. A daily `schedule` and `--if-due` use the existing [runner](extractors.md).
The regular CLI only has the built-in GitHub reader. For other live profiles,
invoke your launcher with the same arguments.

```python
from secondbrain.extractors import runner
from secondbrain.connectors.chat.slack import slack_search
from secondbrain.connectors.core.agents import Agent
from secondbrain.connectors.core.contracts import Model


def run_chat(argv, scoped_search, summarize):
    # Both functions are provided by the private launcher.
    reader = slack_search(Agent("reader", "claude"), ["C_ORBIT", "C_ALERTS"],
                          scoped_search, user_id="U_SAMPLE")
    return runner.main(
        argv, bindings={("orbit-chat", "team"): reader},
        models={("orbit-chat", "summarize", "brief"): Model("codex", summarize)},
    )
```

`scoped_search(channel_id, start, end)` must return all verified hits in the bounded
window as dictionaries with `channel_id`, string Unix timestamp `ts`, `permalink` and
`text`. Optional fields include `thread_ts`, `user_id` and `visibility`. Authorize the
channel at the service. Refuse an incomplete page or an unscoped search. Set the
visibility explicitly when the client can see private messages. The summarizer
takes `(text, instructions)` and returns a short string. A classifier returns a boolean.

### Bindings for other hosts

- [Google readers](../src/secondbrain/connectors/providers/google.py) use `google_api(source, containers, open_session)` with a scoped read-only session context manager, or `google_mcp(source, containers, invoke, agent_profile=..., provider=...)`. The tool callback receives a name and parameter dictionary. This client dialect uses `list_events` or `search_threads` and `get_thread`. Map schemas at the host boundary. Only use the thread reader where reading other messages in the same thread is permitted. It filters each message for publication. The Google API reader excludes attachments and drafts. Binding the API and MCP to the same account alias preserves IDs when their fields match.
- [Microsoft readers](../src/secondbrain/connectors/providers/microsoft.py) share `work_iq`. Its host supplies `fetch(path, request)` returning a list of objects and a next cursor or `None`. Pin the [resource path](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/work-iq/mcp/entity-model) as well as the operation. Validate folders, calendars, supported time filters and thread access on the tenant. A Teams chat grant does not imply channel access.
- `meetings` takes a listing callback yielding a list of `NoteRef` and the next cursor, plus `read_note(ref, sections)` returning only the requested sections. Bind to a specific collection. Convert vendor markup at the host boundary. `conversations` accepts a read-only callback returning a finished batch with `complete: true`, `coverage: partial_unverified` and `items` containing `project`, `id`, `at`, `reference`, `role` and `text`. Allowed roles are `user`, `assistant`, `summary` and `candidate`. Never point it at a job that already writes the same stream.
- For other authorized clients implement the [Binding contract](../src/secondbrain/connectors/core/contracts.py). A read receives one `Request` with an authorized container, window and cursor. Return `Page(records, cursor)` with a terminal `None` only after successful enumeration. Keep stable timestamps, native IDs, references and revision semantics. Raise on timeout or incomplete replies. Full mode is off until the host explicitly attests to the declared fields. Private services can also register a [custom adapter](extractors.md#choose-a-type).

[Tool discovery](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
is a check against an approved profile. The optional `VerifiedTools` wrapper
compares pinned schemas to the client's complete name-to-schema inventory, asks
a trusted argument guard, and checks a single tool receipt. The client must
enforce the same restrictions before execution and reject unrelated calls.
Never trust write-safety annotations, a prompt or assistant prose as proof.

## Migrate one stream

Keep the existing writer active during offline comparisons. Compare synthetic
records, stable IDs, timestamps, coverage and scope. Stop the old writer and
drain its queue before switching. Preserve its checkpoint and receipts. The
new runner rejects unrelated checkpoints. Do not copy an old state file into a
new format. Use a separately reviewed conversion or start after a known boundary.
The default first window is one day. Check the local and hosted layouts separately.

Source identity includes instance, service and account alias. Each record also
includes container, native ID and origin. A checkpoint keeps the latest 3,000
record fingerprints and section digests, with no source bodies. Missing data
never causes inferred deletion. Replaying a known revision skips model work.
Rules apply prospectively. Changes to alias, destination, selection or coverage
require an explicit migration review. Backups and Git history persist when a
source is disabled. To revert, stop the new writer, reconcile its receipts and
resume the old one from a verified checkpoint. No changes to Dreamer tools or
permissions are required.
