# Keep instance decisions outside the core

Pin the reviewed [release](releases.md) and its matching optional packages. Use separate private settings and keep just one writer for each stream. The following interfaces are independent. None enables a service or discovers executable plugins from a configuration file.

## Use your own Raw writer

Trusted Python code in an instance can use the same [file readers](collectors.md) as the CLI. This example requires explicit enablement and rejects notes that would need credential redaction.

```python
from secondbrain.agent_capture_redaction import redact_text
from secondbrain.connectors.files.imports import import_selected

def select(name, path, active, save=None):
    return import_selected(name, path, enabled=active,
                           accept=lambda note: redact_text(note) == note,
                           writer=save)
```

The previous `from secondbrain.collectors import import_selected` still works. Pass a `Path`. Only literal `True` enables a reader or approves a note. With no writer this returns a preview count. A run calls `save(key, {"text": note})` once and returns the instance receipt. The key stays `collector-<reader>-<sha256 of UTF-8 note>`. The writer owns authorization, idempotency, conflicts, evidence IDs and destination checks. Apply any stronger rules in both preview and run. Revalidate changed files. Put custom sources and transformations in the instance.

## Describe existing local components

For the standalone viewer, keep a private `architecture.json` (0600) next to `instance.toml`. Include only processes you installed. The two optional roles describe a local writer to Raw and a local reader of the Wiki. For example, an observatory might use the following file.

```json
{
  "format": 1,
  "reader": {"name": "Log import", "action": "Append notes", "detail": "Save local readings."},
  "consumer": {"name": "Briefing", "action": "Read pages", "detail": "Prepare a local draft."}
}
```

Use short, printable plain text. The name, action and detail limits are 14, 32 and 400 characters. Both local views and the phone list use these labels. Anyone who can reach the viewer can see them. Omit private paths and identifiers. Run `memini doctor --local` for the same root and restart the viewer. Labels describe your installation and make no health claim.

## Set agent preferences

Keep [Dreamer settings](workers.md#personalize-dreamer) and add separate sections to the same TOML only for the roles you use.

```toml
[agents.ideator]
guidance_file = "agents/ideas.md"

[agents.reviewer]
guidance_file = "agents/review.md"
```

Set `BRAIN_INSTANCE_FILE` for the Ideas worker. These preferences apply to proposal generation and review respectively. Each UTF-8 Markdown file stays inside the instance and is limited to 4096 bytes. Base instructions, validation and permissions remain in effect. Preferences are sent to the model, including on retries and permitted fallback. They can increase token usage within existing calls. The [provider policy](export-policy.md) checks them before invocation. Keep private terms and credentials out of prompts.

## Hold passive capture by project

If you use the optional transcript worker, add arrays to its private JSON config alongside `roots`, `mcp_url` and `token_file`. For example, use `"excluded_projects": ["/example/private-project"]` or `"excluded_roots": ["/example/logs/private"]`. Use absolute directory names as supplied by the hook. Do not mix path aliases. Matching is lexical, case-folded and covers descendants. It does not follow symbolic links to identify a project or inspect message contents. Include each alias in the list. Use separate accounts or disable the hook if directory information is unreliable.

Registration stores local fingerprints of the reported working directory and ancestors in the private SQLite queue. These fingerprints can reveal guessed paths. They are never added to capture payloads. With project exclusions active, unknown, old or ambiguous sessions stay local, including clients that omit `cwd`. Any excluded working directory reported for the session holds that session. The worker checks before reading a transcript and again before each delivery, including retries. Transcript exclusions apply to the registered file path. Existing batches stay queued. Removing a rule can resume delivery. Stop the worker before changing rules and inspect pending data before relaxing a rule or reverting to an older worker. A rule cannot recall previously delivered content. This only covers passive capture.

## Run a separately installed worker

An instance launcher can call `secondbrain.cli.main(argv, worker_python=resolve_worker)`. Only top-level `dream` and `index` use the resolver. It takes the job name (`dreamer` or `indexer`) and resolved state directory and returns a trusted absolute Python executable as a `Path`. Never resolve this path from evidence. Preserve the virtual environment path, including its Python symlink. A missing executable fails closed.

Memini loads private job settings, removes gateway token variables, shares the supervisor lock and starts the chosen module in isolated mode in the state directory. A busy bound worker reports a nonzero exit. The ordinary scheduler retains its existing skip behavior. Use the same state directory as the scheduler. No new services, credentials or gateway permissions are required.
