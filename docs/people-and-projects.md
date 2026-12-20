# People and project memory

The useful test is whether a reader can find the right person, explain a connection and follow it to a decision or a project. A larger page count by itself does not establish that.

## What qualifies

- A person has one stable page per resolved identity in a context. Look for meaningful involvement in independent episodes. Copies, chunks, email delivery, shared attendance and name frequency alone do not qualify. Only a clear introduction by the owner establishing a durable personal relationship can justify a single origin. An incidental mention stays in its source.
- The person page lives in `wiki/people/`. Keep the owner at `owner-profile.md`. A deployment with a pre-existing owner ID can set `BRAIN_OWNER_PAGE_ID` in the worker settings. Never move a profile across contexts. Reuse an existing ID and path when a nickname, surname or handle resolves unambiguously.
- Store cited facts about the relationship, joint activities, work, demonstrated expertise, team, responsibilities and decisions. Distinguish dates, former roles, authors and reports by others. A topical mention alone fails the expertise test. Work contexts accept professional facts only. Ordinary review may include an explicitly authorized work channel. Backfill omits contact details. Exclude health, private details, insults, subjective judgements and sensitive inferences.
- Projects have a goal and sustained effort or an explicit mandate. Keep an overview with cited goals, owners, participants, dated decisions, status, blockers and next steps. A task or repository does not qualify automatically. Preserve milestones and details, linking confirmed members to the overview with `part_of`. Use `related_to` for collaboration or other supported relationships. Both endpoints must share a context. A link provides navigation, never proof.
- Use one citation per assertion, for example `- [alias] Lex [^source-key]`. The Knowledge Map uses cited aliases, title words and paths for lookup. A person has a distinct page type. The ordinary Indexer picks up the Markdown on its next pass. MCP page search prioritizes a matching person or project when the query matches the title or the canonical filename and the page satisfies the lexical query. Permissions and tool signatures are unchanged.

## How review works

The regular rotation can use one available slot to pair a seed with a relevant page. It preserves required coverage and review limits. A second read-only model pass checks proposed non-owner profiles before publication. The publisher separately checks path, scope, citations and source independence for new people. The model still judges meaning and can make errors. Verify homonyms, sensitive content and current roles against the linked evidence.

For an existing Wiki, the Dreamer can group excerpts by context and review repeated names, role descriptions and project classifications. A directory of existing titles and cited aliases helps it reuse pages. It scans ordinary pages with original references, skips generated detail sections, and limits the evidence per name and per window. It can miss initials, languages with different capitalization, untagged projects and names present only in Raw. Identity resolution is conservative. A project detail can join an existing overview only when its tag matches the overview file stem, the model confirms membership and existing parent links allow it. Backfill can append cited facts or create a page. It never deletes, merges or moves files. The model sees existing profile statements and can add a verified link without repeating a fact. Manual text, the owner and existing citations are protected. Oversized or conflicting edits are deferred.

Run on the Dreamer host using the normal private job settings and state directory. Start with a preview.

```sh
python -m secondbrain.dreamer_entity_backfill --config "$JOBS" --state "$STATE" --limit 1
python -m secondbrain.dreamer_entity_backfill --config "$JOBS" --state "$STATE" --publish
```

A preview can consume model quota. Each eligible window takes one request, plus a separate audit for proposed profile or overview text. A transient provider or formatting failure can cause one retry. Existing provider settings, Git access and privacy boundaries apply. Only the Wiki excerpts and their source references supply facts. The worker checks Raw for changes and pending erasure controls without re-ingesting inputs or advancing the normal cursor. No new credential or service is required. An optional `--mirror` accepts a local checkout as a cache of matching Git blobs.

A publication owns the normal worker lock for one window at a time. Rerun with the same state directory to resume. The local `entity-backfill.json` contains scope and completed window digests. A pending erasure stops maintenance until normal Dreamer processing has applied it. If the run stops, check the last status and fix the reported failure before resuming. Counts measure actions during that invocation. Empty reviews and rejected proposals can leave the Wiki unchanged.

## Reproducible evaluation

Run from the checkout with the package and test dependencies installed. These exercises use fictional evidence and scripted proposals, with no external model or live writes.

```sh
python tests/entities_workbench.py
python tests/project_workbench.py
python -m pytest -q tests/test_dreamer_entities.py
python tests/control_ui_browser.py
```

The first exercise measures how many relevant pages appear alongside another match at least once in 202 six-page windows over 604 pages, with a fixed seed and no vectors.

| Relevant pages | Previous selection | Paired review |
| ---: | ---: | ---: |
| 1 | 0 | 0 |
| 2 | 0 | 2 |
| 8 | 0 | 8 |
| 46 | 9 | 46 |

The project exercise offers every other page in the window as a possible member. In 30 windows across two contexts, 1,020 of 1,020 expected links reached six overviews, with zero wrong links and all original bodies intact. These are selection and validation checks. They do not measure a live model's factual accuracy. The smaller fixtures test rejected personal details, an isolated mention, aliases, independent sources, protected paths, conflicting citations, pending erasure and restart. For live evaluation, sample accepted and omitted cases, verify sources, check for duplicates and test name and alias lookup after indexing.

## Design comparisons

| Source | Adaptation |
| --- | --- |
| [Attio contact creation](https://attio.com/help/reference/email-calendar/email-and-calendar-syncing) | Require meaningful involvement before creating a page. Message volume alone is insufficient. |
| [Zep entity and relationship resolution](https://help.getzep.com/v4/how-graph-creation-works) | Prefer an unresolved name to a false merge. Keep dates and prior roles in cited Markdown. |
| [Jurnie memory pages](https://jurnie.ai/help/memory-pages) | Maintain connected person and project views with visible source references. |
| [Linear project and initiative updates](https://linear.app/docs/initiative-and-project-updates) | Preserve updates and link them to an overview so a reader can trace status over time. |

These products informed the design. No code, data source or runtime service from them is required.

## Exact name lookup

A project overview can be buried under dozens of details that repeat its name. For grouped searches, the ranker prioritizes visible `person` and `project` results matching the entire title or the filename in their designated directory. Spaces in the lookup can match filename hyphens. The match must already satisfy the full lexical query. This leaves context, source withdrawal, type, project and date filters intact. A name match alone never resolves two homonyms. A cited alias is searchable text and participates directly in map lookup. It receives no special SQL priority.

Passage searches, dated or typed fact requests, index-inclusive results, quoted searches and baseline comparisons keep ordinary ranking. The regression test in `tests/test_indexer.py` includes 55 competing pages for each target, with lexical and hybrid retrieval, negative controls and scope checks. On an existing installation use the migration owner and a transaction to update the rank function from the shared schema. No re-embedding, new grant, extra model call or index rebuild is needed.

## Reviewing repeated statements

On the worker host, preview with `python -m secondbrain.dreamer_entity_backfill --config "$JOBS" --state "$STATE" --deduplicate`. Add `--publish` to apply. This pass waits behind an active entity backfill and uses its own checkpoint. It can ask the same model to check up to twelve pairs per candidate page. It can remove only a repeated field from a Dreamer-managed block when an earlier statement retains all its citations, matching numbers and negation markers and the model confirms equivalent meaning. The reply contains indices only. The publisher preserves every reference, link and field except the managed text digest. The owner, hand edits, dated decisions and status history are excluded. Review is conservative and may leave repetitions in place.

When a new overview first appears during a review, earlier detail windows may have lacked that target. Add `--link-overviews` to the consolidation command for a follow-up check. This offers at most 40 cited details per request, only when they have one matching project tag and no existing parent. The model may select supported memberships to the supplied structured overview. It cannot change their prose or create pages in this step.
