# Weekly Skill Curator

Use a separate worker when several independent, verified episodes show how to do a task.
Keep facts in the Wiki and fixed operations in tested code. Default mode is off.
The worker uses the existing subscription adapter and needs Python 3.11+, Git, a supported
signed-in CLI, a private state directory and read access to two local stores if Raw is enabled.
The following example is fictional. Use a disposable instance for the first run.

```json
{
  "mode": "observe",
  "read_raw": true,
  "prefixes": ["extractors/lab/"],
  "deny_terms": ["restricted station"],
  "protected": ["safety-check"],
  "topic_rules": {"compare-depth": "Normalize readings to the same tide datum before comparison."},
  "topics": {"compare-depth": "Compare station depth measurements across dates. Exclude calibration requests."}
}
```

Save the settings outside the stores. Supply a separate directory for the installed skill sources.
An empty catalog is normal, including a missing skills directory after the last removal.
There is no minimum catalog size or weekly quota. Without a qualifying change the worker
records a receipt and the publisher leaves the version untouched.
The root contains wiki.git and, optionally, raw.git. With the installed worker interpreter, run

```sh
umask 077
python -m secondbrain.skill_extractor --config options.json --root lab --catalog skills --state receipts
```

Use a weekly local timer, for example Tuesday at 14:00 in the host time zone. Use the same
state directory for retries. Each ISO week has at most one final decision. The worker locks
state and saves an atomic receipt. Only retry failures after checking quota. An interruption
before the receipt can repeat inference. Disable the timer and set mode to off to stop it.

## Permissions and limits

The core has no deployment credentials. Enforce read-only access to the stores at the OS or
adapter boundary. The local reader consumes an immutable Wiki revision with transitive forget
suppression. A hosted adapter can supply a filtered snapshot and a read-only Raw store.
Use only owner-approved prefixes. A cited Wiki sentence and, when enabled, the corresponding
Raw detail are sent to the configured model. Source tags, fingerprints and citations are required.
A timestamp records observation, not necessarily when work happened. The source window is 30
days, at most 36 distinct episodes and 12 bounded Raw lookups plus their manifests. Never
authorize a source on the strength of redaction alone. Set BRAIN_INSTANCE_FILE when using
an instance model policy. Keep credentials out of the state folder.

The basic extractor requires three separate tasks with two observed successes.
In curation mode a verified recurring problem in at least two of those tasks also qualifies
for investigation. The same quality tests apply before publishing. For creation the independent check must confirm a specific, recurring decision
in those tasks and an observed benefit in at least two successes (correction, prevented error
or saved work). A new title on a generic checklist is insufficient. Observe stops there. Review and auto also simulate six relevant and four near-miss
tasks on three independent passes with and without the candidate, including the current version
for changes. Answer keys stay outside the tested prompts. The grader rejects lost successes,
missed or false activations, and malformed output. A new skill must improve at least two
distinct relevant cases over the baseline without it, each in at least two of three passes.
Token savings alone cannot justify creation. Updates require gains in two passes or a 15%
median token saving with equal quality. Only measured CLI usage counts. Enable BRAIN_DREAM_RUN_RECEIPTS=1
for those counters. Without external curation a new skill costs up to nine adapter calls, an update up to twelve, plus
any provider quota fallback. These simulated choices are a preflight, not a live client test.

The optional state/observations.json array accepts name, client (a slug), task (an opaque
deduplication key), content (SHA-256 of installed SKILL.md) and result. Allowed results are
first_pass, corrected, failed, missed, false_trigger and unknown. Report coverage separately.
No client telemetry is collected implicitly. The model sees only the grouped counters.

## Public sources and local comparison

Curation is opt-in. Add this object to the existing settings. Start in observe mode to inspect
the sources and evidence without releasing anything.

```json
{
  "curation": {
    "enabled": true,
    "directory": true,
    "repositories": [
      "anthropics/skills", "anthropics/claude-plugins-official", "openai/plugins",
      "microsoft/skills", "google-gemini/gemini-skills",
      "vercel-labs/agent-skills", "github/awesome-copilot"
    ],
    "automatic": []
  }
}
```

Omit `repositories` to use these defaults. Configure up to 16 public GitHub repositories
with owner and repository names. The optional [skills.sh directory](https://skills.sh)
supplies up to four additional repositories using fixed public terms. Tracked sources can
also be revisited. [Claude's directory](https://claude.ai/plugins) is a reference for
operators. Its public GitHub sources cover a subset of the directory. No browser login,
external marketplace installation, or additional MCP grants are needed.

The worker makes credential-free HTTPS reads to the GitHub API and the raw file host.
It fetches a commit and tree per repository. The optional directory adds four reads.
Search uses names and task keywords locally. Only public repository and file identifiers
are sent to these services. There is no remote task search. Unavailable or incomplete
trees stay out of this cycle. No outage is a signal to remove an existing skill.

The worker checks up to six matching paths and compares up to two eligible external
procedures, one local solution, one adaptation and one combination. Each competes on
the same ten fictional cases in three trials. The controls are reused. The maximum is
25 model calls per weekly decision before provider fallback. The separate tool-free audit
receives public instructions and a bounded task description, never the original citations.
Prefer direct reuse on equal results. Rejection, a lack of usable evidence, or no improvement
can all leave the catalog unchanged. A need with no native solution can use an empty
steps array. This never generates a placeholder.

### Trust and delivery

The `automatic` list names repositories allowed to contribute audited text to automatic
release under auto mode. Keep it empty to require review of every import. Directory
suggestions, custom prose, changes of supplier and ambiguous instructions require review.
A trusted repository alone is insufficient. Retain the duty to inspect publishers,
updates and the license of each component. The checks recognize the standard MIT
and Apache-2.0 grants conservatively. They retain license text and notices, and reject
unrecognized or incompatible terms. They do not prove safety or legal compatibility.

Only plain Markdown instructions and a bounded set of local text references can be
packaged. Dependencies on scripts, links, tools, services or executable assets require
a separate engineering review. Never use an in-app approval to bypass these restrictions.
An opaque receipt identifies each exact proposal and base. Each Markdown companion is
addressed by its SHA-256 digest under `references/`. Verify those bytes in both the
publisher and the installer, remove obsolete managed references on replacement or
retirement and restore the complete previous bundle on rollback. Upstream metadata,
tests and evidence remain in local state. Back that directory up privately.

A changed managed source gets a three-way merge using the previous upstream text,
the installed adaptation and the new upstream text. Preserve local changes and require
the same safety checks, zero regressions against the installed version and repeated
gains over no skill. Conflicting edits leave the current version active. Resolve those
edits offline and submit them for fresh evaluation. A changed commit with identical
content and notices does not cause a release. One eligible refresh can take the weekly
slot before new discovery. A missing or retired source never triggers automatic deletion.

### Observations

In Skills, use the distribution view to inspect source coverage, the run to compare
alternatives and exclusions, and review to inspect the diff and reference text. The
catalog shows source revisions, version-bound outcomes and first-pass counts for
clients with observations on two versions. Record one outcome per actual task in the
catalog, or provide attributed observations via the existing JSON adapter. No transcript
is required. Replayed identifiers are deduplicated. Different task mixes can change
the counts, so the comparison alone cannot establish cause.

## Decisions and delivery

Native automatic creation requires a trusted trigger in `topics`, its specific decision in `topic_rules` and
prewritten read-only steps. The model can only select and order those steps.
Treat freely authored text, protected or hand-written skills and retirements as review items.
Retire only after two equivalent reviews. Low usage alone is insufficient. Evidence from
an approved retirement is excluded when proposing another creation under the same name. New scripts or
permissions require a separate engineering review. Inspect packages under the digest from the
weekly receipt, then record the decision with the matching week and digest.

```sh
python -m secondbrain.skill_extractor --state receipts --decision approve --week "$WEEK" --digest "$DIGEST"
```

Use reject to suppress the identical proposal. A separate publisher must recheck the weekly
receipt, source eligibility, base digest and package content. Only ship approved SKILL.md text and the verified Markdown files it references.
Keep the manifest, tests, proposals, source digests and receipts local. A withdraw decision
requires removing the affected managed version from every client. Never overwrite drifted files.

## Owner control room

Open **Skills** next to Ideas or use `#skills`. The catalog shows the local copy of each
skill. Review shows the proposed diff, paired evaluations and any reason a proposal is
blocked. Runs shows up to 52 weekly receipts. Distribution reports only client observations
provided by the installation. Missing usage or a missing client check means unknown.

To enable the view, set these variables on the control room process.

| Variable | Value |
| --- | --- |
| `BRAIN_SKILL_STATE` | Owner-only worker state directory (mode 0700) |
| `BRAIN_SKILL_CONFIG` | Path to the worker's base settings |
| `BRAIN_SKILL_PLUGIN` | Local directory with `plugin.json` and optional `skills/` |
| `BRAIN_SKILL_ZONE` | Worker's IANA time zone for weekly decisions, UTC by default |
| `BRAIN_SKILL_SCHEDULE` | Optional display label for the external scheduler |

Use the local HTTP control room on loopback or the configured owner's device over the
private network. The same-origin `POST /api/skills` endpoint reads local records and
approved catalog text. It never needs a Raw token, Git credentials or a model. Settings
write `preferences.json`. Both UI and worker apply the more restrictive mode and Raw policy.
Changing preferences takes effect on the next job and does not change the scheduler.

Approval applies only to the current week's exact package and catalog base. To support
manual delivery, first install an independent publisher that watches
`publish-requests/approved.json`, takes the worker's `deployment.lock`, checks authorization
and revalidates the week, digest, receipt and source before publishing once. Then set
`BRAIN_SKILL_DELIVERY=1` on the UI. A request does not imply publication or installation.
Report publication in `delivery/<week>.json` and optional client checks in `clients.json`
as a list under `clients` with name, result, version and observation time (`at`).
Opening the page and requesting publication consume no model calls. No MCP grants change.

## Client installation

Use a private versioned catalog with one plugin and per-client manifests. See
[Claude marketplaces](https://code.claude.com/docs/en/plugin-marketplaces) and
[Codex packaging](https://developers.openai.com/plugins/build/plugins). Check active file
digests, exercise a matching and unrelated request per client, and retain the prior package
for rollback. Keep the runner, identities and client installation settings in the deployment.

[Agent Skills evaluation](https://agentskills.io/skill-creation/evaluating-skills) and
[OpenAI skill evals](https://developers.openai.com/blog/eval-skills) informed the paired
comparison and near-miss checks. Neither is a runtime dependency.
