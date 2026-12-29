# Can an assistant find the right page across languages?

[Aurora](retrieval.json) is a fictional research station. Each of its 25 English field notes has one question in each of four languages. The buoy note, for example, explains in English why a team samples at dawn. The Italian question asks “Perché la boa campiona all’alba?” A hit requires the expected page in the first five results.

## Reproduce the fixture

Run this from the checkout in a virtual environment. Set `BRAIN_TEST_DATABASE_URL` in the environment to an **empty, disposable** PostgreSQL database with pgvector available and permission to install the schema. The test creates and removes database objects. Keep the worker database separate.

```sh
python -m pip install -e '.[test,embeddings]'
: "${BRAIN_TEST_DATABASE_URL:?select a disposable test database}"
BRAIN_TEST_MODEL=1 python -m pytest -q -rs -s tests/test_indexer.py -k aurora_retrieval
```

The first run downloads the [pinned E5 checkpoint](https://huggingface.co/intfloat/multilingual-e5-small/tree/fd1525a9fd15316a2d503bf26ab031a61d056e98) unless already cached. The test builds English pages, embeds them and scores all 100 questions on the same index. It requires at least 20 hits out of 25 in each language, four empty lexical controls and eight checks at effective date boundaries. A skipped test provides no score.

## Evaluate your own Wiki

Create a private JSON file following [the fixture](retrieval.json). Give each topic one or more acceptable Wiki paths in `expected` and four `questions` keyed by `it`, `en`, `es` and `pt`. Only the disposable test uses `passage`. Add lexical queries that should return nothing in `negative` and dated examples in `temporal`. Check each dated claim the day before its start and on its start date. Use empty arrays for unused controls.

With the matching encoder already cached locally, use a protected JSON settings file (mode 0600) with a top-level `BRAIN_DATABASE_URL`. The role needs read access to generations, state, documents and chunks and permission to execute the ranker. Run the following in the worker environment.

```sh
python scripts/retrieval_quality.py \
  --suite "$HOME/.config/memini/questions.json" \
  --config "$HOME/.config/memini/jobs.json" \
  --output "$HOME/Library/Application Support/Memini/control-ui/retrieval-quality.json"
```

[The evaluator](../scripts/retrieval_quality.py) encodes locally in offline mode and queries one read-only, repeatable database snapshot. It compares lexical search, the baseline hybrid ranking and the current hybrid ranking. It consumes database resources and transfers result paths. It makes no MCP or Edge requests. Keep questions and connection details private. The database receives the queries.

| Field | Interpretation |
| --- | --- |
| `n` and `missing` | Questions scored and questions skipped because all expected pages were missing |
| `first` and `five` | Hits at rank one and in the first five. Divide by `n` for the hit rates. |
| `mrr` | Mean reciprocal rank through position five. A miss contributes zero. |
| `improved` and `regressed` | Paired rank changes relative to the baseline hybrid ranking |

The latest 12 reports keep counters, revision, suite and ranker identifiers. Place the report next to the backlog file for [Monitoring → Quality](../docs/monitoring.md#cloud-and-quality). Compare runs with matching reference sets and check missing questions before interpreting a gain. A fixture score measures ranking on this corpus. Check the actual client, authorization, fallback and citations separately.

## Passage coverage

[Silvio De Pasquale’s vault-engine measurements](https://github.com/cattanisimone/memini/issues/2) suggested measuring the actual text available before a fetch. [The separate cases](questions.json) pair a conversational question with a short query made from the question and its context. This is a development set. The author knows the reference pages. Keep the original ranking suite and its fingerprint independent.

Each case names one expected path and literal markers. Empty markers score page retrieval only. A marked hit needs every substring, ignoring case, in **one excerpt of that page**. Cited hits also require indexed pins for the configured Raw repository. The strict row counts only cases labeled simple, with a vector and no query relaxation. Dates and quoted or numeric queries follow the gateway’s lexical rule. Missing paths remain in the denominator. Quality displays cumulative counts at ranks one and three against the same snapshot.

These measures estimate text coverage. They cannot detect a negated claim, validate the truth of a source, confirm the live Wiki head or count actual client calls avoided. The gateway and reader still check the statement. Never use a marked hit alone to authorize an action. No prompts, excerpts or URLs go into the report. At most 40 pairs can run in the same read-only snapshot, with offline vectors and one rank query per wording. The client issues just one search during normal use.


The included cases are fictional. Plain Aurora field notes lack immutable Raw citations, so the citation checks must abstain. A separate generated page in the database tests exercises the positive case. For your own index, pass `--questions /path/to/private/questions.json` alongside `--suite` to `scripts/retrieval_quality.py`. Set `raw_repo` to your own repository. Keep real questions, labels and reports outside the public checkout. Omitting the option preserves the original ranking run.

### Multi-evidence coverage experiment

[Wang et al., Beyond Recall](https://arxiv.org/abs/2612.18117v1) separate obtaining evidence from using it to answer. [AgentMemory's 15 December retrieval report](https://github.com/rohitg00/agentmemory/blob/main/docs/benchmarks/2026-12-15-retrieval.md) compares complete evidence under fixed retrieval budgets. Its results are author-reported on development samples, not a head-to-head comparison with Memini. [Wang et al., Beyond Source Records](https://arxiv.org/abs/2612.06827v1) motivate checking both source and derived content after withdrawal. The experiment borrows evaluation questions, not code, data, models or scores. All fixtures are new and fictional.

Run from the checkout with the worker and test dependencies installed:

```sh
python benchmarks/evidence_coverage.py
python -m pytest -q tests/test_evidence_coverage.py tests/test_retrieval_quality.py
```

This invokes the real standalone lexical backend (`local_gateway.lexical`) against temporary bare Git stores, including normal Wiki parsing, chunking, scope filtering and the forget ledger. Each case shares a fixed Wiki revision and query across the default grouped-page arm, the existing grouped-passage arm and an experimental **page-first refill** arm. Refill preserves the page result order, then fills unused slots with distinct passages from the second ranking. It never uses expected markers to select results. It requires two ranking calls instead of one; this is a prototype in the benchmark, not a new tool, job or deployed ranker.

Each relevant fragment is annotated with a specific Wiki path. Every fragment must occur in an excerpt from that path for a complete hit. A fragment on a different page, or split between separate excerpts, is insufficient. Report top 1, 3 and 5, plus the first 160 and 640 UTF-8 bytes of the ordered excerpts (one newline between excerpts). UTF-8 bytes are an explicit tokenizer-independent proxy, not model tokens, billed tokens, or serialized MCP size. A separate unsupported case contains a marker on the wrong page. The two policy controls require the permitted evidence and check for the forbidden markers across all five returned excerpts, irrespective of byte budget. The script confirms that the direct and dependent copies were searchable before withdrawal, and that the out-of-context marker was searchable before applying the context filter. This is a context-filter test, **not** a multi-user authorization test.

Measured on the `f629a21` runtime (six answerable cases, one unsupported case, one no-match case):

| Fictional checks | Page | Passage | Refill |
| --- | ---: | ---: | ---: |
| Any expected page in top 5 | 6/6 | 5/6 | 6/6 |
| Complete evidence in top 3 | 5/6 | 5/6 | 6/6 |
| Complete evidence in top 5 | 5/6 | 5/6 | 6/6 |
| Complete evidence within 160 excerpt bytes | 4/6 | 4/6 | 5/6 |
| Complete evidence within 640 excerpt bytes | 5/6 | 5/6 | 6/6 |
| Forbidden markers in top 5 (lower is better) | 0/2 | 0/2 | 0/2 |
| Unsupported case falsely scored complete | 0/1 | 0/1 | 0/1 |
| No-match case returns no passages | 1/1 | 1/1 | 1/1 |
| Ranking calls per ordinary query | 1 | 1 | 2 |

Grouped-page retrieval misses a second section on the same page. Grouped-passage retrieval can crowd out two relevant pages with five high-scoring passages from a distractor. Refill recovers both cases on this small, intentionally adversarial development set. All three retrieve an expected page in the unsupported case, but the complete-evidence metric correctly fails it. None of these counts estimates answer accuracy or proves security, citation integrity, deletion from Git history, or performance on a real Wiki. Refill cannot improve coverage when the grouped-page results already exhaust the limit. The benchmark calls the local backend directly; it does not measure hosted SQL, vectors, network requests, MCP response construction, or model reasoning.

Before considering deployment, compare against the existing single-call ranker on a larger independently annotated corpus, test fixed-vector and multilingual queries on a disposable pgvector database, enforce a single pinned authorization and forget-policy snapshot, and measure latency. Prefer a single backend query if it can preserve both page diversity and passage recall. There are no configuration changes, no service calls or new dependencies and no change to the scheduled retrieval report or architecture diagrams.

### Question recovery

[@svdepasquale's report](https://github.com/cattanisimone/memini/issues/1) reproduced the empty lexical result on a question about pruning apple trees. His [vault-engine measurements](https://github.com/cattanisimone/memini/issues/2) inspired the rank-one and change-of-answer checks. These are independent tests with fictional data. The [30 questions and 12 negative controls](../tests/fixtures/lexical_questions.json) are new translations and probes, distinct from the reporter's private evaluation set.

Run `python -m pytest -q -rs tests/test_indexer.py -k 'natural_questions or stemming or current_claim or recall_and_context'` against a disposable PostgreSQL database with pgvector via `BRAIN_TEST_DATABASE_URL`. The focused checks use fixed vectors and do not call a model. A skipped database test provides no evidence.

| Local evaluation | Before | After |
| --- | ---: | ---: |
| Expected page first for same-language questions, lexical | 17/30 | 27/30 |
| Empty result on nearby questions with no answer | 12/12 | 12/12 |
| Current decision ahead of its expired predecessor in the radio schedule case | No | Yes |

Only a miss on both literal and relaxed terms triggers stemming. Existing project, type, context, navigation and forgetting boundaries apply. Prefixes narrow the pool and at most 40 passages receive full normalization. A candidate needs at least two distinct stems and 40% of the remaining query stems. The mountain clothing, invoice and podcast paraphrases still need semantic retrieval. A lone rare word admitted too many unrelated results in the exploratory checks.

For changed answers we compare distinct pages with cited, contiguous effective intervals. The preference is bounded to grouped finalists that match the subject inside the claim. It cannot infer a missing date, fix contradictory evidence or identify every historical question. Explicit date filters remain authoritative.

On the separate Aurora fixture, pinned multilingual E5 returned the target first for 93/100 questions, up from 90/100. Top-five hits remained 99/100. The previous losses concerned the beacon twice and the spare antenna once. A single translated concept could outweigh the vector result. The test now compares each query to the paired baseline as well as checking aggregate thresholds. These are development fixtures and do not estimate accuracy on a personal Wiki.

## Evidence selection

[Supermemory’s search modes](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/apps/docs/recall/search.mdx#search-modes), [visible context](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/packages/tools/src/tools-shared.ts#L295-L320) and [update semantics](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/apps/docs/concepts/graph-memory.mdx#memory-relationships) inspired these tests. Following [MemoryBench](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/apps/docs/memorybench/memscore.mdx), we report correctness and context size separately. We wrote independent fixtures and used neither provider calls nor a model judge.

Run from the root with the worker and test dependencies installed. Set `BRAIN_TEST_DATABASE_URL` to an empty disposable PostgreSQL database with pgvector. The tests roll back their transactions. Use exactly the same two test files against the parent and candidate. For the parent, copy only these tests into a detached checkout of `5899408`. Missing database checks count as unmeasured.

```sh
PYTHONPATH=src python -m pytest -q -rs tests/test_evidence_selection.py
node --test mcp/evidence.test.mjs
```

| Fictional checks | Parent | Candidate |
| --- | ---: | ---: |
| Prefer the matching passage and retain the page score | 0/8 | 8/8 |
| Preserve explicit and unique results, mixed content and date filters | 12/12 | 12/12 |
| Keep the correct rules in both prompt budgets | 10/18 | 18/18 |
| Verify support for a practical step | 8/9 | 9/9 |
| Keep prose and keys while removing verified URLs from prompts | 10/14 | 14/14 |
| Compact sections, citation integrity and fallback | 11/13 | 13/13 |

With three inline keys and 24 source definitions, the UTF-8 section text falls from 2,470 to 341 bytes. With three definitions it stays at 341 bytes. This measures text before protocol framing. It does not measure tokens billed or answer quality.

The search tests run actual PostgreSQL ranking with lexical terms and fixed vectors. They exercise section selection, not encoder quality. Only the next strict hit on the same page can replace a recognized Markdown link list. Page ranking, visibility filters and the number of RPCs stay the same. An earlier design sorted all candidates twice. The selected version reuses the page window and checks returned rows by primary key. Use the multilingual fixture separately to assess E5.

## Derived claims and ranking traces

Hindsight's [retraction checks](https://github.com/hindsightai/hindsight/blob/39803fb540f41e2ce3d6dde674acdf6329b504eb/hindsight-api-slim/hindsight_api/engine/reflect/retractions.py) inspired a check for dated copies whose declared premise disappeared or was explicitly replaced. Its [ranking traces](https://github.com/hindsightai/hindsight/blob/39803fb540f41e2ce3d6dde674acdf6329b504eb/hindsight-api-slim/hindsight_api/engine/search/trace.py) inspired a test-only explanation of winning passages. We implemented both independently using the existing SQL ranker. No Hindsight code, service or model is required.

Run against an **empty, disposable** pgvector database with `BRAIN_TEST_DATABASE_URL` set. Use the same tests on both revisions.

```sh
python -m pytest -qs tests/test_derived_recall.py
```

A fictional radio schedule changes from sunset to dawn. The original decision closes when its named replacement starts. A summary still quotes the old open interval. In a separate run the source disappears. The test publishes both revisions through the indexer and checks the first result for two dependency forms (ID and path) across lexical, fixed-vector hybrid and dated search. The hybrid fixture tests SQL selection, not embedding quality.

| Check | Before | After | Target |
| --- | ---: | ---: | ---: |
| Replacement selects the current decision | 0/6 | 6/6 | 6/6 |
| Missing premise leaves no unsupported answer | 0/6 | 6/6 | 6/6 |
| Controls including history, forget and unrelated edits | 17/17 | 17/17 | 17/17 |
| Trace matches the normal response on synthetic winners | 5/5 | 5/5 | 5/5 |

The test harness instruments a session-local copy of the SQL from the checkout. It prints lexical and vector positions when available, concept and title hits, fusion score, interval adjustment and excerpt substitution. It strips diagnostics and compares the remaining synthetic result with the normal RPC. The trace covers winners before optional citation enrichment. It runs only in the test transaction. No production query logging or new RPC is involved.

Grouped search checks standalone dated claims with one explicit `depends_on` entry and one dated fact on the page. A copy drops out of the shortlist when its premise has no indexed passage, or when the source explicitly replaces the same claim in the same context. Replacement requires matching kind, start, wording and citation keys, an unambiguous old section, and a same-kind `@supersedes` starting at the old interval's exclusive end. The check uses `valid_at` or the current UTC day. Earlier dates keep the copy while its source is indexed.

Use `group_by="passage"` to audit individual passages, including unsupported copies. Unfiltered quoted, numeric and history queries keep their existing behavior. Mixed prose, multiple dependencies and paraphrases need manual verification. The check runs after page selection, so a filtered page may leave fewer hits. It never rewrites the Wiki or relaxes forgetting rules.

## Mental model checks

[Hindsight mental models](https://hindsight.ai/oss/developer/mental-models) inspired standing questions with explicit scope and freshness checks. We adapted the [refresh logic](https://github.com/hindsightai/hindsight/blob/39803fb540f41e2ce3d6dde674acdf6329b504eb/hindsight-api-slim/hindsight_api/engine/mental_model_refresh.py) to assemble cited lines from one current Wiki revision on demand. No Hindsight code, service or model is required.

Run `node --test mcp/mcp.test.mjs`. The fictional station checks exact quotations and line numbers, revised wording, unchanged neighboring sections, all-or-nothing reads across pages, evidence withdrawal, incorrect contexts, expired and superseded statements, Git races and OAuth scope. The model path must never call the encoder or database. Discovery uses the existing fetch input.

For a paired evaluation, fix the Wiki revision and write down the facts and exceptions required to answer each standing question. Retrieve the selected sections separately with compact fetch. Join their text with a newline and compare it with the model text, including headings and source URLs. Count both with the same tokenizer. Require at least 50% fewer tokens per question, every required qualifier, a verifiable citation for each selected statement, and no retired answer on the negative fixtures. Keep the questions, results and personal data local. These checks measure retrieval context and evidence coverage, not downstream answer accuracy or billing.

## Topic hints

Can a question suggest one useful page without sending the reader to a different topic? [Silvio De Pasquale](https://github.com/cattanisimone/memini/issues/67) proposed using semantic similarity. Inspired by [Cohen et al.](https://arxiv.org/abs/2105.04651) and [Kamath et al.](https://aclanthology.org/2020.acl-main.503/), we measured correct links, errors and abstentions separately. [E5 scores cluster together](https://huggingface.co/intfloat/multilingual-e5-small#faq). We chose the thresholds on development examples, including the first 18 articles of the development file. The papers supply evaluation ideas, without prescribing these values or adding any runtime dependency.

Use the test environment above with Node, an empty disposable pgvector database and the pinned E5 model. The first run uses the fictional bilingual fixture. For the second, download [dev-v2.0.json](https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v2.0.json) from [SQuAD 2.0](https://aclanthology.org/P18-2124/) by Rajpurkar, Jia and Liang. The script checks the file digest, indexes only the selected passages in a rolled-back transaction and prints aggregate counts. No dataset is bundled.

```sh
PYTHONPATH=src:tests python benchmarks/topic_hints.py
PYTHONPATH=src:tests python benchmarks/topic_hints.py --squad dev-v2.0.json
```

The held-out run uses ten passages each from articles 19–28 and fifteen questions each from seven further articles omitted from the index. The first eligible answerable question per paragraph has no digits or double quotes. Each indexed paragraph becomes a separate page. A hit must select that exact page. The 105 absent-topic questions come from omitted articles, independent of the dataset's impossible-question labels. We replay the same ten-result RPC output through the gateway with and without the optional signal.

| Rule on the first result | Correct page / 100 | Other page / 100 | Link to absent topic / 105 |
| --- | ---: | ---: | ---: |
| Always suggest first result | 88 | 12 | 105 |
| Original strict title and excerpt | 0 | 0 | 0 |
| Cosine ≥ 0.44 | 88 | 12 | 105 |
| Cosine ≥ 0.85 | 51 | 6 | 0 |
| Also require a vector lead ≥ 0.01 | 40 | 5 | 0 |
| [Gateway rule](../mcp/README.md#retrieval-contract) including excerpt checks | 23 | 0 | 0 |

On this split, 23 of 23 suggested pages were correct. The rule skipped 77 questions with a page available. This small English sample measures navigation only. It cannot establish a production error rate or verify the answer inside a passage.

On the fictional fixture the gateway suggested 11 of 30 same-language questions, zero of 30 cross-language questions and all 30 exact titles, with no incorrect links or suggestions on 12 negatives. The first result was correct for 20 of the 30 cross-language questions. Literal overlap limits hints across languages even when search succeeds. Re-evaluate the thresholds on separate topics before changing profiles or expanding the rule.

## Keep ranking quality separate from load

Use `scripts/retrieval_quality.py` for ranking on a fixed SQL snapshot with local embeddings.
Its scheduled or manual report contains no gateway load test. Keep that result independent
of network timing, worker rotation and lexical degradation.

Run `python scripts/retrieval_stress.py --requests 20 --concurrency 2` only against an
approved test gateway. Set MCP_TEST_URL to its HTTPS MCP endpoint and MCP_TEST_TOKEN
to a short-lived read token in the environment. The four synthetic questions exercise
the same read path. Each call consumes normal resources and carries the diagnostic
marker. The standalone JSON shows observed modes, errors and latency across all attempts.
There is no scheduled stress job and no write to the quality history. Repeated questions
measure this workload only. Do not interpret these numbers as ranking accuracy.
