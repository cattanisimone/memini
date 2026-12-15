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
