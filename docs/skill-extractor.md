# Optional weekly skill extraction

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

The proposal and independent evidence check require three separate tasks with two observed
successes. For creation the independent check must confirm a specific, recurring decision
in those tasks and an observed benefit in at least two successes (correction, prevented error
or saved work). A new title on a generic checklist is insufficient. Observe stops there. Review and auto also simulate six relevant and four near-miss
tasks on three independent passes with and without the candidate, including the current version
for changes. Answer keys stay outside the tested prompts. The grader rejects lost successes,
missed or false activations, and malformed output. A new skill must improve at least two
distinct relevant cases over the baseline without it, each in at least two of three passes.
Token savings alone cannot justify creation. Updates require gains in two passes or a 15%
median token saving with equal quality. Only measured CLI usage counts. Enable BRAIN_DREAM_RUN_RECEIPTS=1
for those counters. A new skill costs up to nine adapter calls, an update up to twelve, plus
any provider quota fallback. These simulated choices are a preflight, not a live client test.

The optional state/observations.json array accepts name, client (a slug), task (an opaque
deduplication key), content (SHA-256 of installed SKILL.md) and result. Allowed results are
first_pass, corrected, failed, missed, false_trigger and unknown. Report coverage separately.
No client telemetry is collected implicitly. The model sees only the grouped counters.

## Decisions and delivery

Auto requires a trusted trigger in `topics`, its specific decision in `topic_rules` and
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
receipt, source eligibility, base digest and package content. Only ship approved SKILL.md text.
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
