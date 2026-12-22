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
