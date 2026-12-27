# Following Wiki links during Dreamer review

If a load limit changes, an older decision about a shipment may need a correction even when it uses different words. Dreamer can now check which pages depended on the limit and read the original verdict before proposing an edit.

## Operations

During ingestion and periodic organization, the model can return an empty action list and request Wiki reads. For example, to find pages that rely on a permit, the first reply can be

```json
{"actions":[],"wiki_lookups":[{"tool":"wiki_neighbors","id":"permit","direction":"in"}]}
```

If the results include a relevant verdict, the next reply can be

```json
{"actions":[],"wiki_lookups":[{"tool":"wiki_fetch","id":"cargo-verdict"}]}
```

| Request | Scope | Result |
| --- | --- | --- |
| `wiki_neighbors` | Initial or previously discovered ID, one step at a time | Up to eight neighbors. Dependencies, typed links and Markdown links work in either direction. Choose `in`, `out` or `both`. |
| `wiki_search` | Initial ID for context, plus `query` with 1–12 words and up to 160 characters | Up to eight title matches or matches in the first 4,000 body characters. All normalized words must occur. |
| `wiki_fetch` | ID returned in an earlier round | Add a complete eligible page to `wiki_pages` with pinned citations. A partial page or a source conflict grants no access. |

The initial `has_dependents` hint identifies visible pages with unseen dependents in the same context. A link from A to B with `part_of` makes A a component of B, even when discovered from B. Only explicit `depends_on` relationships propagate withdrawal. A shared topic, title or link provides a lead. Check the underlying text and evidence before citing or changing it.

## Limits and rollback

The worker reads its filtered Git snapshot in memory. It needs no new credential, vector index, MCP permission, database migration or Git history call. Each seed stays inside its context. Indexes, protected profiles, withdrawn pages, ambiguous IDs and generated topic answers are excluded from discovery. The separate daily synthesis and profile audits keep their fixed evidence boundaries.

The default initial window is six pages. Discovery can follow two hops and add up to two complete pages totaling 24,000 bytes of serialized page data. Match lists, prompts and repeated context also consume tokens. The existing limit shared with project and document checks is three extra model rounds, two requests per round and six overall. The model can skip exploration. Only the final proposal reaches the normal citation, ownership, edit and forget checks.

The selected model provider receives the requested context. To keep the initial window fixed, set `BRAIN_DREAM_GRAPH=0` in the worker environment before the next run. This also removes the lookup instructions. The default is enabled. No provider or schedule changes. The worker summary reports `wiki_lookups` and `wiki_fetched` when used, without search terms or page text. No automatic backfill runs.

## Control room

The first graph request uses PyYAML’s safe LibYAML reader when available. It falls back to the Python safe reader when the extension is absent or rejects an input. The display reader preserves the original body while the indexing reader normalizes line endings. Only the Control room graph opts into this path. The scheduled Dreamer, indexing, storage, policy and graph visibility checks are unchanged.

## Reproducing the evaluation

From a checkout with the test dependencies installed, run

```sh
PYTHONPATH=src python scripts/benchmark_dreamer_graph.py
python -m pytest -q tests/test_dreamer_graph.py
```

The same deterministic policy runs against both configurations, using fictional in-memory Git and the production publisher. A hit requires reading the cited rule and successfully adding a typed link from a separate checklist. One case starts with the rule in view. Eight deliberately place it outside the initial selection. They cover both directions of typed links, dependencies and Markdown, a sibling through a common parent, and lexical search. Four negative controls cover a separate context, an unrelated page, an index and a generated answer.

| Configuration | Successful links | Control exposures | Model turns across 13 cases | Serialized input bytes |
| --- | ---: | ---: | ---: | ---: |
| Fixed window | 1/9 | 0/4 | 13 | 31,327 |
| On-demand lookups | 9/9 | 0/4 | 34 | 94,343 |

The byte counts measure JSON payloads only. These deliberately difficult cases measure access and validation. They do not estimate ordinary recall, token cost or a model's willingness to look things up.

For an optional live comparison, run `PYTHONPATH=src python scripts/benchmark_dreamer_graph.py --live` using an authorized Codex subscription. This uses model quota. Each arm starts from a fresh synthetic checkpoint. Check whether the 18 kg crate is now disallowed under the corrected 12 kg limit, whether the original weight and correction are cited, and how many calls were needed. Inspect the verdict itself, since citing two numbers does not establish a correct conclusion.

## Review isolated pages

This optional operation starts from a fixed revision of the Git Wiki. It uses the same visible graph as the Control room. Incoming and outgoing links, dependencies and citations to other pages count. Index navigation does not. Isolation is often intentional, so success is measured by supported new relationships and the preservation of existing content.

Use the worker environment from a checkout containing this module. The Git stores and read-only semantic connection must already be configured. Supply a full Wiki commit ID. A matching local Git mirror avoids downloading unchanged Wiki files. The following preview checks up to twelve pages and consumes model quota.

```sh
python -m secondbrain.dreamer_graph_backfill --config "$WORKER_CONFIG" --revision "$WIKI_COMMIT" --mirror "$WIKI_MIRROR" --limit 12
```

The preview opens both Git stores read-only. Add `--publish` to run a fresh review and publish accepted links in one commit at that same base. A second run can reach a different verdict. Each run selects at most 400 eligible pages in reproducible hash order. A smaller limit samples that order. Previously rejected pages can recur. There is no new cursor. Wait for the index to catch up after any Wiki edit.

1. Acquire the existing maintenance locks and check for pending withdrawals. Exclude indexes, tasks, people, protected profiles, signed answers, manually edited text, reserved metadata and ambiguous page IDs. Protect inputs of active topic answers. Require cited lines with immutable pins to the configured Raw repository on both sides. The worker checks citation provenance in the Wiki. It does not reprocess the underlying Raw conversations.
2. Derive the expected generation ID from the pinned revision, embedding profile and chunker. Check the withdrawal hash and match each path, stable ID and Git blob. Take context from the verified Git page. The usual semantic reader needs no access to generation revisions or passage contexts. Rank up to four same-context candidates by cosine distance between page averages of existing passage vectors. Vector distance alone cannot authorize an edit.
3. Group up to ten isolated pages per request, in one context. The configured provider sees bounded titles and up to two cited lines per candidate or seed. A fresh call sees just the selected line pairs in reverse order. Both calls must support the link. At most three windows run concurrently. No external tools are enabled. Provider quota fallback follows the existing worker policy.
4. Insert at most one outgoing `related_to` on each accepted source. A pair proposed in both directions produces a single link. Preserve existing links, all Markdown bytes, source metadata and dependencies. Recompute the graph and reject unexpected changes. Check for withdrawals and competing edits before each model call and before publication. Verify all blob IDs at the resulting Wiki commit.

The aggregate report distinguishes proposed, confirmed and unique links. In a preview the result counts are projected and `written` is zero. When worker receipts are enabled, provider token counts include cached inputs. Missing counters are unknown. A second model judgment filters proposals. Actual precision still needs human review. Review a sample of the accepted links after publication. If needed, revert only the metadata commit after checking for intervening edits. Never reset the Raw checkpoint.

## Event pages

Normal ingestion compares daily notes with up to six earlier records. During
idle review Dreamer alternates evidence from tasks with a rotating source from
the same lookup. This gives older notes a chance even without an existing
page. With idle review disabled only new batches trigger discovery. No extra
model round is added to an active pass. An idle pass with no Wiki pages can
now use one ordinary proposal when it finds a group.

Up to two groups guide the existing proposal. Topic overlap, a conversation,
years and citation matches help select candidates. Half of the Wiki window
still rotates. A group can be missed or deferred. A change of subject, a new
edition, a repeated export or a deadline alone cannot justify an outcome.
Check the cited facts when the identity or details are uncertain.

For a concrete occasion supported by independent sources Dreamer can write
a single `event` page under `wiki/events/`. It can update that page in place,
keep prior citations, preserve owner edits and link relevant tasks. A link
does not close a task. Find the page under **Event** in the graph. The
ordinary withdrawal, validation and Git publication rules still apply. The
worker uses the configured model and the existing Raw and Wiki grants. No new
connector, schedule, service, indexing step or database change is needed.

In `reconciliation`, compare `event_checks` (groups offered),
`events_proposed` (validated writes) and `events_published` (changed event
pages in a successful commit). A dry run publishes zero. Inspect the Wiki
revision to distinguish a new page from an update.

## Current task state

Dreamer checks a bounded set of earlier daily notes alongside the new batch. The Git checkpoint holds a rebuildable lookup with hashed terms, origin and conversation hints, days and blob identities. Treat it as sensitive. The checkpoint remains in the same private store. No new grant, service or model round is required. Each pass indexes up to twelve older daily files and rechecks at most six prior matches through the ordinary suppression gate. Only completed, short, single-unit daily records participate. Within the six matches, one conversation slot can preserve a later note sharing a term with the original within sixty days. Repetition near the original should not crowd out a shorter follow-up. A later source still needs independent assessment. Explicit contexts must match. Unlabelled sources stay within their extractor. The model may receive up to six additional 2,400-character excerpts under its existing policy. A match, a completed cursor and a cited fact mean different things.

During idle review one task can join the rotating window. The task cursor resumes at the next eligible page. Missing sources and elapsed explicit deadlines for an action that can no longer be taken get priority. Unresolved actions stay undecided when evidence is incomplete. Check the reconciliation counts in the run summary and the policy, evidence keys, contradictions and attribution under assessment on a revised task. Only a successful Wiki commit records publication. A dry run previews one pass. Retry from the last successful checkpoint after a failure.

The owner may propose printing posters. Someone else may arrange printing. A separate promise to collect the posters can still be open. Current results use open for a live obligation, done for the owner's own completion and satisfied for a supported outcome without an owner completion. Withdrawn corrects a false reminder. Historical preserves an expired opportunity. Review flags a material conflict. Cancelled records release from an obligation. The task index separates these dispositions. An event date cannot expire a continuing debt.

Search labels task passages with their disposition. Current grouped retrieval puts inactive matches behind current ones within the returned set. Fetch the pinned page for its provenance and reasoning. For what was known then use a permitted historical Git revision with today's forget rules. The valid_at filter still concerns explicit effective intervals on decisions and preferences. Neither import nor publication time proves when an action occurred. A latest source date cannot settle contradictory accounts by itself.

For rollback retain the reviewed code revision and Wiki base together. Stop the writer before changing versions. Older readers do not know the added dispositions. Review affected pages before restoring a prior worker. Preserve the active forget ledger, manual edits and intake cursor.

[Purver et al.](https://www.sri.com/publication/speech-natural-language-pubs/detecting-and-summarizing-action-items-in-multi-party-dialogue/) informed the distinction between suggesting and accepting work. [Zep](https://arxiv.org/abs/2501.13956) informed the separation of observation and effective dates. [Hindsight](https://hindsight.ai/oss/developer/observations) informed revisiting a conclusion when its evidence changes. The tests separate lookup from use of evidence following [LongMemEval](https://arxiv.org/abs/2410.10813), [StateMemBench](https://arxiv.org/abs/2608.19652) and [the obsolete facts study](https://arxiv.org/abs/2610.36308). These are design and evaluation references only.
