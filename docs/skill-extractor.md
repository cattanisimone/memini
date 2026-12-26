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
  "topics": {"compare-depth": "Compare station depth measurements across dates. Exclude calibration requests."}
}
```

Save the settings outside the stores. Supply a separate directory for the installed skill sources.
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
successes. Observe stops there. Review and auto also simulate six relevant and four near-miss
tasks on three independent passes with and without the candidate, including the current version
for changes. Answer keys stay outside the tested prompts. The grader rejects lost successes,
missed or false activations, and malformed output. Require a gain in two passes or a 15% median
token saving with equal quality. Only measured CLI usage counts. Enable BRAIN_DREAM_RUN_RECEIPTS=1
for those counters. A new skill costs up to nine adapter calls, an update up to twelve, plus
any provider quota fallback. These simulated choices are a preflight, not a live client test.

The optional state/observations.json array accepts name, client (a slug), task (an opaque
deduplication key), content (SHA-256 of installed SKILL.md) and result. Allowed results are
first_pass, corrected, failed, missed, false_trigger and unknown. Report coverage separately.
No client telemetry is collected implicitly. The model sees only the grouped counters.

## Decisions and delivery

Auto only releases procedures assembled from trusted topic descriptions and read-only rules.
Treat freely authored text, protected or hand-written skills and retirements as review items.
Retire only after two equivalent reviews. Low usage alone is insufficient. New scripts or
permissions require a separate engineering review. Inspect packages under the digest from the
weekly receipt, then record the decision with the matching week and digest.

```sh
python -m secondbrain.skill_extractor --state receipts --decision approve --week "$WEEK" --digest "$DIGEST"
```

Use reject to suppress the identical proposal. A separate publisher must recheck the weekly
receipt, source eligibility, base digest and package content. Only ship approved SKILL.md text.
Keep the manifest, tests, proposals, source digests and receipts local. A withdraw decision
requires removing the affected managed version from every client. Never overwrite drifted files.

Use a private versioned catalog with one plugin and per-client manifests. See
[Claude marketplaces](https://code.claude.com/docs/en/plugin-marketplaces) and
[Codex packaging](https://developers.openai.com/plugins/build/plugins). Check active file
digests, exercise a matching and unrelated request per client, and retain the prior package
for rollback. Keep the runner, identities and client installation settings in the deployment.

[Agent Skills evaluation](https://agentskills.io/skill-creation/evaluating-skills) and
[OpenAI skill evals](https://developers.openai.com/blog/eval-skills) informed the paired
comparison and near-miss checks. Neither is a runtime dependency.
