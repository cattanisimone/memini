# Classify and review a local export

A [standalone](standalone.md) owner can approve a plain text snapshot for one private folder. There is no schedule, push, network client or automatic sharing. The local map shows the Wiki → Export connection only with a configured target. Treat the destination, temporary files there and any sync client as part of the trust boundary.

## Choose a policy

Create a separate empty directory with mode 0700 outside the instance and any Git checkout. Put `policy.toml` in the private instance root with mode 0600. Replace the illustrative path.

```toml
format = 1
deny_terms = ["Fictional Bluebird"]
model_providers = []

[targets.research]
directory = "/private/example/research"
sensitivity = ["public"]
ownership = ["personal"]
```

With a policy present, the subscription adapter denies providers by default. Allow an entry such as `model_providers = ["claude"]` only if that provider may receive **all** model inputs including unclassified Raw, context and preferences. The adapter checks literal deny terms in its input. It cannot police a connector, tool result, client or a subsequent provider action. Standalone commands select the instance automatically. For separate workers set `BRAIN_INSTANCE_FILE` to the instance TOML, or pass Dreamer its `--instance` path. Without a neighboring policy or a selected instance, provider behavior is unchanged. Check policy presence after a restore and before any downgrade. An older worker can ignore these controls.

## Review a page

Use `memini local --root "$root" status` for `wiki_sha`. Check the page and its sources at that revision. Replace the three shell variables with the instance path, page path and commit you inspected.

```sh
memini classify --root "$root" --page "$page" --revision "$commit" --sensitivity public --ownership personal
memini export --root "$root" --target research --dry-run
memini export --root "$root" --target research --review
```

`classify` records the owner's latest decision in private `classifications.json`, keyed by Wiki path and Git blob. An edit invalidates that decision. The Wiki stays unchanged. Page labels and the matching owner decision are combined. Each value of both dimensions must match the target exactly. A personal label cannot override an existing `company-ip` label. Other dimensions are descriptive. A page may already qualify from its frontmatter. Labels can be wrong or model-generated.

The export uses the current visible Wiki. It skips people, tasks, indexes, missing dimensions, mixed disallowed values and pages depending on unavailable or rejected pages. It drops frontmatter and source footnotes. Recognizable credentials, email addresses, URLs, some paths and literal deny terms can exclude a page. These heuristics have false positives and miss sensitive text. Review names, proprietary information, copied passages, provenance and all remaining identifiers yourself.

## Approve the exact copy

The default dry run returns counts and a digest. Review writes numbered UTF-8 files to `$root/memini-<digest>`. Inspect them as untrusted text. Approve only that digest after you have checked **every** file.

```sh
memini export --root "$root" --target research --approve "$digest"
```

Approval requires a matching local preview. It recalculates the notes, Wiki revision, rules, destination and classifications. A stale digest or a changed copy fails. Stop writers while reviewing and exporting. A retry leaves identical files in place. The approved `memini-<digest>` directory contains plain text. Review and destination copies survive a later withdrawal. Remove obsolete copies and manage downstream retention separately.

[Encrypted backups](backups.md) include the rules and decisions. They include the full repositories regardless of export rules. The policy does not constrain search, MCP, other writers, client reads, remote tools or manual Git operations. Keep separate instances for separate access boundaries. This feature does not replace organization-specific approval, distillation or disclosure checks.
