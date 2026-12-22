# Local workers and model subscriptions

[Deployment options](deployment.md) · [Installation](setup.md) · [Monitoring](monitoring.md)

Run these steps as the OS user that will own the scheduled jobs. Use a dedicated machine or account for one instance. The host needs network access to GitHub, the database and model services. A subscription authenticates a CLI. It does not host the gateway or pay for other services.

## 1. Sign in on the worker

### Instance and provider settings

Choose which accounts may process Raw and Wiki excerpts, including during quota exhaustion. Check the executable and arguments in the scheduled job. If the instance permits only one provider, verify that a fallback cannot send data to another provider before using real material.

The [standard launcher](../src/secondbrain/dreamer_model.py) has two routes. Configure them in the private settings of each job using this launcher.

| Provider | Model | Behavior |
| --- | --- | --- |
| `codex` | `gpt-6.2-sol` | Default. Only recognized subscription exhaustion triggers a Claude Code attempt with `sonnet`. |
| `claude` | `opus`, `sonnet` or `haiku` | Explicit Claude-only route without cross-provider fallback. |

Set both `BRAIN_DREAM_PROVIDER` and `BRAIN_DREAM_MODEL` together. An incompatible pair stops inference before evidence is sent. For [native document checks](dreamer-sources.md#use-a-native-claude-code-connector), select the Claude-only route and [pin the connector](dreamer-sources.md#pin-one-connector) when other services must stay disconnected. Existing name-only entries allow the CLI to start other servers. For [direct endpoint checks](dreamer-sources.md#connect-a-source), scope reader credentials to Dreamer. Keep source settings out of Indexer. Checks share three lookup rounds with Git and can consume quota during previews.

### Incremental knowledge review

Dreamer records its own software release (`dreamer_version`) and applicable
editorial revision (`dreamer_revision`) in the front matter when it generates
or rewrites managed text. A move, classification or new link alone leaves the
producer unchanged. A software patch alone schedules no work. The checkpoint
format stays at version 1. No migration, backfill, new service, grant or
subscription is required.

During intake and idle review the worker may flag one fully editable, cited,
machine-written page already in the window. The first rule checks whether the
page leads with the reusable answer while retaining dates, limits and evidence.
It applies to concepts, decisions, entities, events, notes, preferences and
projects. An unversioned page starts at revision zero. Mixed or manually
modified bodies and owner profiles stay out of this check. Standard review
and publication rules still apply. The model can defer. Only an explicit
unchanged verdict for the same content adds a receipt under `page_reviews`
in `.brain/dreamer-state.json`, keyed by the exact Git blob. There is no
Markdown rewrite for a receipt. Replaced and deleted blobs lose their receipts.

Topic synthesis has its own revision sequence. Existing signed answers and
earlier negative decisions start at revision one because the synthesis rules
have not changed. The `reflection_version` field still fingerprints the
premises, excluding the two producer labels. On a future synthesis upgrade,
new or changed evidence takes priority. Older abstentions, rejections and
untouched answers can use the remaining daily slot. The reviewer must approve
a material improvement before an existing answer is replaced. An identical
proposal skips the audit. Failure leaves the previous answer in place.
A change in evidence still triggers the usual withdrawal checks.

Set `BRAIN_DREAM_UPGRADES=0` on the worker to stop opportunistic checks and
version-driven topic retries. Generation labels, normal intake, new evidence,
forget controls and withdrawal remain active. Review adds a short instruction
to an existing request only when a page qualifies. In a synthetic replay of
six short pages, this added 96 input tokens per flagged prompt using
`o200k_base`, then zero once all six were confirmed. Actual output, lookups
and provider retries vary. A future synthesis upgrade may use an otherwise
idle day for one proposal and at most one audit, with the old answer supplied
only for comparison during the audit. The daily limit is unchanged.

For maintainers, bump `DREAMER_VERSION` independently. Append increasing,
type-scoped checks to `PAGE_REVISIONS` in `dreamer_policy.py` when older text
needs review. Change `REVISION` in `dreamer_reflection.py` only when earlier
topic decisions warrant another assessment. Run
`python -m pytest -q tests/test_dreamer_revisions.py` with synthetic examples.

### On-demand Wiki review

[Wiki lookups](dreamer-graph.md) let the model follow links, find dependent decisions and read up to two extra pages before proposing a change. The three extra rounds are shared with project and document checks. Set `BRAIN_DREAM_GRAPH=0` to keep the initial window fixed. No additional reader service is required.

### Daily topic review

Scheduled Dreamer runs reserve a review after normal intake drains, including
days with new evidence. Set `BRAIN_DREAM_REFLECTION=0` on the worker to stop
new thematic proposals. Expiry and forget checks remain active. Use
`--dry-run` to preview one pass. A full input batch defers the review to a
later draining pass. A preview never persists a checkpoint and can spend quota.

A topic uses an exact context, primary domain path with a subdomain and the
same set of project labels. Two to six ordinary pages must fit the configured
page and body limits and a combined 24,000-byte JSON evidence budget. Larger
groups are skipped to avoid dropping exceptions. Profiles, people, tasks,
indexes and generated answers are excluded. The candidate must cite independent
direct sources from separate pages. A second call critiques the evidence,
ambiguity, novelty and exceptions. Both use the normal subscription route,
including its quota fallback. No new tools, credentials or data stores are
needed. The calls receive current page titles and text, with citation keys and
without generated footnote definitions. This can add two model requests per
committed UTC day, plus provider fallback or an uncommitted retry.

An approved answer occupies one stable `wiki/concepts/synthesis-*.md` path
per topic. Its question is the title. Its short answer, limits, original
citations, dependencies and related links are validated by the Wiki publisher.
The source pages are preserved. A change to a premise or topic membership
withdraws the untouched generated answer on normal review, even without
generation quota. Owner edits protect it from automatic replacement. Explicit
forget requests still take precedence. Check the CLI's `reflection` outcome
and the Wiki revision separately from the downstream index. The checkpoint
stores the UTC day, waiting counts and hashes. Abstentions and rejections skip
unchanged inputs. A provider outage allows a later retry.

See [the evaluation and its limits](reflection.md) for reproduction.

An instance with `review_when_idle = false` also disables new thematic reviews.
Instance guidance applies within the standard permissions and validation rules.

### Optional review settings

Set these switches on individual workers. Leaving them unset preserves the standard prompts, reads and writes.

- `BRAIN_EXTENDED_REVIEW=1` on Dreamer allows a long, unchanged generated page to fit the review budget by omitting regenerated source definitions from the reading copy. The prose, source metadata, citation checks and stored original stay intact. Editable long pages may include up to 20 section headings.
- On Ideator the same switch includes up to four additional passages per proposal from eligible Wiki pages in the review prompt. This can increase token usage within the same model calls. The reviewer must address contrary evidence, simultaneous feasibility and external prerequisites. No live integrations are installed. A trusted caller may supply a verifier to `generate`. Unknown prerequisites block practical proposals.
- To include private dismissal feedback, enable extended review on Ideator and set `BRAIN_IDEATOR_FEEDBACK=1` on both Ideator and the matching gateway. Allow up to eight internal reads per run. At most three relevant reasons of up to 480 characters each can reach the configured reviewer per proposal. A missing gateway capability stops the run. Enable this only if that transfer is acceptable.
- `BRAIN_ENTITY_RECEIPTS=1` on the entity backfill command adds progress counters alongside changed pages and one completion commit after a nonempty run, even if all proposals were rejected. Wiki receives a revision, status, format and counts in `.brain/entity-backfill.json` or `.brain/entity-consolidation.json`. Dry runs never write. Keep the local resume file separate.

### Sign in for the standard launcher

Install [Claude Code](https://code.claude.com/docs/en/setup) for the Claude-only route and skip the Codex steps. For the default route install the official [Codex CLI](https://developers.openai.com/codex/cli/) and Claude Code for fallback. Use each provider's interactive login on this host. Check the active account and plan privately.

```sh
codex --version
codex login
codex login status
```

Choose **Sign in with ChatGPT**. Check [Codex authentication](https://developers.openai.com/codex/auth/) and confirm access to the pinned model before scheduling. For Claude Code, run the following separately.

```sh
claude --version
claude auth login
claude auth status
```

Choose your own eligible Claude subscription. Verify the first-party Claude.ai login with no API key source. Never paste status output, session tokens or the CLI credential store into Git, Supabase or a job file. Verify that the login persists after restarting the user session.

| Component | Current behavior |
| --- | --- |
| Dreamer | Uses the selected route. Check model availability on your plan. |
| Quota fallback | A recognized Codex subscription exhaustion triggers a Claude Code attempt using `sonnet`. Missing login, an unknown model or a generic failure is not a fallback trigger. Without a usable Claude login the fallback fails. |
| Ideator | Uses the same model adapter and can consume the same quotas. Schedule separately after [Ideas setup](ideas.md). |
| Indexer and query encoder | Use local embedding weights and CPU or supported accelerator resources. Neither needs a chat subscription. The first run may download weights. |

The [login checks](../src/secondbrain/dreamer_subscriptions.py) depend on CLI flags and status formats. Test after CLI upgrades. The default route keeps automatic quota fallback. Both routes require subscription login.

**Data and billing.** On the default route either provider may receive selected evidence and Wiki excerpts. Use the Claude-only route when the account policy requires it. Review plan limits, optional additional spend, workspace policies and permission for unattended use. Use the unmodified CLIs with your own login. Never proxy a personal subscription for other users. For a hosted service, implement an appropriately authorized API integration. See [Claude Code terms and credential use](https://code.claude.com/docs/en/legal-and-compliance) and [Codex non-interactive use](https://developers.openai.com/codex/noninteractive/).

## 2. Run once

The [Memini CLI](cli.md#run-workers-on-their-host) can run Dreamer and Indexer with the same private settings and supervisor locks. Start with a preview using a [fictional capture](deployment.md#first-end-to-end-check).

Complete [setup](setup.md) and provision one database first. From the checkout, activate the installed virtual environment. Pick **one** configuration. The following example uses the hybrid worker. For the Mac bootstrap replace the `JOBS` line with `JOBS="$PWD/deploy/local/.runtime/jobs.json"`.

```sh
. .venv/bin/activate
JOBS="$HOME/.config/memini/jobs.json"
STATE="$HOME/Library/Application Support/Memini"
chmod 600 "$JOBS"
memini dream --config "$JOBS" --state "$STATE" --dry-run
```

The preview skips Git writes. It can still send evidence to a model or a configured document service and consume quota. A job with no pending evidence may exit without testing the model. For other preview options, the Mac bootstrap supports `python deploy/local/manage.py run dreamer --dry-run`. The direct command `python -m secondbrain.dreamer --dry-run` reads settings from the environment.

**The next two commands write to the Wiki and index.** For optional [Dreamer preferences](#personalize-dreamer), check the effective profile before running them. After reviewing the preview, run them with the same settings. Check the Wiki commit, then check the indexed revision.

```sh
python -m secondbrain.supervisor run dreamer --config "$JOBS" --state "$STATE"
python -m secondbrain.supervisor run indexer --config "$JOBS" --state "$STATE"
```

A Claude installation can set `BRAIN_DREAM_JSON_FENCE=1` to accept a single
JSON object inside one Markdown fence with either an empty label or the
`json` label. All existing response and action checks still run. Prose and
multiple blocks fail the turn. The default remains strict JSON.

### Personalize Dreamer

The worker has a complete prompt and defaults. To add private preferences,
keep `instance.toml` outside the software installation, next to an
`agents/dreamer.md` file. Omit any setting you do not need.

```toml
format = 1

[agents.dreamer]
page_limit = 8
review_when_idle = false
guidance_file = "agents/dreamer.md"
```

For example, the fictional Aurora team might put this in the Markdown file.

> For instrument changes, include the documented reason and rejected
> alternatives. Keep tentative proposals distinct from completed work.

Inspect the profile offline with a synthetic empty input. This command prints
private instructions to the terminal. Keep its output out of logs.

```sh
python -m secondbrain.dreamer --instance ./instance.toml --show-profile
```

Set `BRAIN_INSTANCE_FILE` to an absolute path in the worker settings or pass
`--instance` to select the file for one invocation. The explicit path takes
priority. The command-line `--page-limit` overrides the file (2 to 16, default
6). Idle organization is enabled by default. Disabling it still allows new
evidence and withdrawals to be processed. An external scheduler can skip
starting the process entirely when it has checked for both.

Dreamer uses its file during ingestion, organization and reflection.
Entity checks and classification backfills keep their own rules.
[Idea generation and review](instance-extensions.md#set-agent-preferences) each accept an independent file.
The additional input can increase token usage on each model call, including
retries and any configured fallback. It grants no tools, permissions or
access to new sources. Keep secrets out of instructions. Enforce exclusions
before evidence reaches the worker.

Use a nonempty UTF-8 Markdown file within the instance directory, up to 4096
bytes. Invalid settings fail before the stores are opened. Keep the previous
file and profile fingerprint alongside the pinned software revision. Changing
guidance invalidates disposable idle-review hints only. Removing the setting
restores the base prompt on the next run. No automatic replay takes place.

### Review and typed links

Dreamer compares the current evidence with a rotating sample of Wiki pages. In a daily export, a memory entry with an explicit reference such as `- source_reference: batch#C21` can point back to the original conversation in export `batch`. Exact episode matches rank ahead of matches on the batch alone. Mentions in the body and references to other batches do not establish this provenance. A retelling of one observation adds no independent confirmation.

During idle review, Dreamer can bring together pages with matching titles in the same context or shared terms that suggest a project. It also prioritizes missing classifications within the page budget and preserves owner overrides. These are review suggestions. A merge still needs evidence of identity and must preserve citations, authored content and redirects. A dated observation and a recurring survey can remain distinct.

**MCP capture outcomes.** For newly processed captures, the Dreamer can record an optional `handling` value on the existing versioned file cursor under `processed` in `.brain/dreamer-state.json`. Read it at the committed Wiki revision with its version and offset. A positive offset is partial. An offset of `-1` indicates that scanning reached the end. The value summarizes the fragments processed at that time.

| Value | Meaning |
| --- | --- |
| `reviewed` | A validated pass received the fragment without using its source key directly on a changed Wiki page. |
| `referenced` | Each reviewed fragment had its key accepted by the publisher on at least one changed page. Multiple references to the same fragment count once. |
| `mixed` | Only some reviewed fragments were referenced. |
| `duplicate` | The scanner skipped the whole capture because its author and normalized payload fingerprint were already seen. |
| Absent | Unknown. This includes old or partially upgraded checkpoints, suppressed entries, control requests and invalid attribution. |

Use this diagnostic only for processing history. A citation can change or be withdrawn later. Verifying current visibility, indexing and a successful search requires separate checks. The field stores no content, model output or page lists. The existing commit publishes the cursor together with edits. Conflicts, failed validation and dry runs publish neither. A withdrawal removes affected and unverifiable labels from the current state, including matching duplicates. No new job, read scope, API, model call or network request is required.

**Idle review coverage.** The scheduled CLI can rotate optional candidates after an idle pass that returned no edits and used no project lookups. The mandatory sweep, correction retries, reconciliation and reserved classification slots retain priority. The two highest remaining semantic matches stay first. Only positions 3–6 within those hits can rotate. Other available slots prefer fresh pages outside the next three sweeps. Evidence ingestion keeps the original ordering.

The local `dreamer-notes.json` in the worker state directory stores only a scope digest, times and hashed paths of fully editable pages. Entries expire after three recorded windows or seven days. Changes to Raw, regular Wiki pages, the forget policy or review limits invalidate them. A completed forget pass clears the file. No-op refers to a successful response without edits. It does not certify the page or suppress future review. A failed or dry run records nothing. Removing the file or losing access to it restores the original order. There is no new external call, credential, service, Wiki record or search input.

To link the fictional Aurora observation to the survey, Dreamer can propose this action.

```json
{"op":"relate","path":"wiki/dawn.md","id":"dawn","relations":{"tide":"instance_of"}}
```

A `write` action also accepts `relations`. Each proposal can add one to six targets per source page by stable ID. Both ends must be ordinary pages in the same context, editable in the review window or written in this proposal. Dreamer checks the cited content. The publisher validates the endpoints, direction and allowed types, rejects self-links and preserves existing kinds.

| Type | Meaning from the source | Example target |
| --- | --- | --- |
| `instance_of` | One occurrence of a recurring activity | Tidal survey |
| `part_of` | A component of a larger system | Buoy assembly |
| `related_to` | A documented association | Radio schedule |

The publisher stores the mapping under `semantic_links` in Wiki front matter. Write one direction and let the Inspector and [MCP context](../mcp/README.md) show the reverse. Links support navigation. Keep citations for evidence and `depends_on` for dependencies that propagate forgetting. Forgetting a target removes the navigation link while the neighboring page survives unless it is independently affected. There is no additional scheduled job or model call for link validation. The extra review instructions and metadata can affect token use.

## 3. Schedule on macOS

After the foreground test, keep the same shell variables and virtual environment. The example runs Dreamer hourly and checks the index every 15 minutes. Adjust for volume, freshness and quota. Both jobs run immediately on load and their timers are independent.

```sh
AGENTS="$HOME/Library/LaunchAgents"
python -m secondbrain.supervisor configure --config "$JOBS" --state "$STATE" \
  --dream-interval 3600 --index-interval 900 --output "$AGENTS"
for job in dreamer indexer; do
  plutil -lint "$AGENTS/com.memini.$job.plist"
  launchctl bootstrap "gui/$(id -u)" "$AGENTS/com.memini.$job.plist"
  launchctl print "gui/$(id -u)/com.memini.$job"
done
```

Check `dreamer.log`, `indexer.log` and the corresponding `*.error.log` under the state directory. Rotate them privately. The supervisor uses per-job locks. A later Indexer run catches a publication that finished after the previous run. For strict ordering use an operator-owned sequential schedule instead of both timers.

- **Works in Terminal only?** Check `command -v codex` and `command -v claude`. LaunchAgents have a limited PATH. If needed, put an explicit absolute PATH string in the private job file, including the CLI and runtime directories. JSON does not expand shell variables. Check keychain access under the same signed-in user.
- **Changing schedules?** Run `launchctl bootout "gui/$(id -u)/com.memini.dreamer"` and the equivalent for `com.memini.indexer` before regenerating and reloading. The labels are fixed. Avoid a second scheduler for the same workspace.
- **Other hosts?** Use a POSIX scheduler with the same user, absolute virtual-environment Python path, config and state. Validate login persistence, locking and permissions. Native Windows and system service installation are outside this runbook.

The two timers do not start MCP, the encoder, UI, monitoring refresh, extractors or Ideator. See [Mac services](../deploy/local/README.md), [monitoring](monitoring.md) and [Ideas](ideas.md).

## Reconciliation checks

An exact episode or capture takes precedence. An explicit title and semantic
candidates can outrank a shared export identifier. Idle review also compares
reordered titles with a common project or multiple rare terms on untagged
pages. A distinctive title match can also invite comparison of overlapping
prose within the first 3,000 characters, excluding generated references.
These hints never trigger an automatic merge. The worker also offers missing
project links for review.
A project tag alone never creates a link. The existing window, provider,
retry limit, Git stores and worker permissions stay the same.

For new or renamed pages, a normalized title collision in the same context and task
category triggers validation feedback, including collisions within a proposal.
The next attempt can inspect the existing page when it fits. Distinguish
homonyms in the title. A page derived from a moved document may keep its
title with an explicit citation to that document. New unresolved Markdown
links inside the wiki are rejected after moves and redirects. A retirement must preserve the predecessor's source
records in the same context. A rejected proposal can consume an existing
retry. Exhaustion leaves the checkpoint unchanged.

Run `python -m unittest discover -s tests -p test_dreamer_reconciliation.py`
with the package installed. These scripted cases measure selection and
publication safeguards. Evaluate factual equivalence and search separately.

### Wiki navigation without vector search

The generated section of `wiki/index.md` lists up to twelve project pages
with at least three incoming semantic links from other non-task pages in the
same context. The remaining catalog follows, with each page listed once.
The task index stays separate. This uses the current Wiki tree and adds no
model calls, services, permissions or scheduled jobs. On moves, an existing
broken link in preserved text no longer blocks publication. New broken
destinations still fail validation.

## People and projects

Dreamer skills 8 and 9 maintain cited person profiles and project overviews during intake and rotation. Use one canonical person page in `wiki/people/` when independent episodes establish a role, or when the owner explicitly introduces a durable personal connection. Keep a project overview separate from dated milestones. Link related people, concepts and projects within their own context. See [eligibility, privacy, quota, backfill and workbenches](people-and-projects.md).
