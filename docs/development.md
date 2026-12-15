# Development

The public-facing name is Memini. Python imports retain the `secondbrain` namespace and environment variables use `BRAIN_`. Worker state and configuration belong outside the checkout.

## Checks

From the repository root with a Python virtual environment active and a recent Node.js release installed, run the following.

```sh
python -m pip install -e '.[test,telemetry]'
python -m pytest -q tests deploy/local
node --test mcp/*.test.mjs
```

For the independent browser suite, install Playwright and its Chromium build. Keep loopback port 8765 free. The suite supplies synthetic responses. Set `CHROMIUM_PATH` to an existing Chromium executable if needed.

```sh
python -m pip install playwright
python -m playwright install chromium
python tests/control_ui_browser.py
```

Optional tests can skip when dependencies or integration services are absent. Review skips with `pytest -rs`. These checks do not certify a production deployment.

## Architecture and retrieval checks

Follow the [shared instructions](../AGENTS.md) when a change affects a workflow. Check Memory, Ideas and Deployment in both directions, including shared positions, highlighting, node details and the phone layout. Update the illustrative screenshots when the reference installation changes. Use [the Aurora fixture](../benchmarks/README.md) for a disposable database and real multilingual weights. See [the Edge build](supabase.md#optional-edge-e5) for encoder parity checks.

## Scope of the preview

- Available for inspection: Python ingestion and workers, Git storage, SQL schema, MCP server, Atlas, Ideas, monitoring UI, retrieval benchmark, local deployment and optional Supabase Edge packages.
- Requires independent setup: OAuth, access to model providers, GitHub App installations, embeddings, telemetry backends and periodic jobs.
- External adapters illustrated by the architecture panel, including mailbox, browser and portfolio collectors, are examples of possible sources. This edition does not install them.
- Screenshot data is synthetic. No sample server, production jobs, operational logs or personal archive is distributed.

## Review a snapshot before sharing

Run `python3 scripts/check_public.py` after staging changes. It scans the Git index. Add `--history` to include commits reachable from local refs in a complete clone. Supply extra private terms as newline-separated values in the local environment variable `MEMINI_PRIVATE_TERMS`. Never commit the list. File identifiers in reports are the first ten hexadecimal digits of SHA-256 of the repository-relative path.

The check catches common home paths, email addresses, token formats and PNG metadata. Inspect names, screenshots, embedded assets, logs, branch names and release descriptions separately. Review the rendered README with synthetic data. A clean scan cannot establish that all personal information is absent.

For a first release from a private workspace, run `bash scripts/clean_snapshot.sh ../memini-preview` from a clean checkout. This creates a separate local repository with one neutral commit and the same tracked files. Check the result with `git -C ../memini-preview log --all --format=fuller`. It has no remote. The original workspace and its history remain private. Preserve all licenses, attribution and notices when preparing a release.

## Compare changes to memory behavior

Run the offline [memory replay](../tests/memory_cases.py) from the checkout with the worker and test dependencies installed.

```sh
python -m pytest -q -s tests/test_memory_replay.py
python tests/memory_replay.py --output /tmp/reference.json
# Apply one change to the worker or graph code, keeping the suite fixed.
python tests/memory_replay.py --compare /tmp/reference.json --output /tmp/candidate.json
```

Use a fresh filename for each report. The CLI refuses to overwrite a file. The report records the local Git HEAD when available. Run from a clean checkout when attributing a result to a commit. No production settings, databases, model providers or credentials are required. The suite calls the worker functions with synthetic in-memory Git repositories and scripted model replies. The cases disable run telemetry and exercise these boundaries.

| Area | Measured behavior |
| --- | --- |
| Ideator | Eight positions of a superseding decision in a page paired with a short note. Check the exact current rule including its citation, the reason and the second page independently in generation and review. Bound each page to 1,400 or 3,500 characters respectively. Reject duplicate titles and ungrounded sources. |
| Intake and review | Exact repeat, independent writer, correction, explicit conversation reference, chunk spans, restart and six busy rotation windows. |
| Publication and withdrawal | Invalid citation rejection, pinned reference after a later Raw commit, internal premise and an indexable passage without copied source data. Apply a withdrawal to both the current Wiki and historical data with the current ledger. Keep an unrelated page. |
| Atlas | Compare the same three Wiki pages with and without a shared Raw citation. Check graph payload, explicit links, isolation and all four weighting modes separately. This exercises the server data and relational layout inputs. The browser test covers rendering. |
| Validity | Preserve the predecessor anchor and a contiguous half-open date boundary in indexed facts. |

### Interpret the comparison

Each entry in the [reviewed reference](../tests/fixtures/memory_baseline.json) is a target with a stable name. True means the target was met on the recorded revision. False identifies a known gap. A false-to-true change is a gain. A true-to-false change fails pytest and the CLI even when another check improves by the same amount. The CLI also checks the committed floor when comparing with a different run. The ordinary pytest job appends the table and individual changes to the GitHub step summary when available.

Record the intended metric, preserve other passing cases and compare the same inputs on both revisions. Page characters and call counts help spot extra work. They do not measure billed tokens, latency or the usefulness of generated ideas. The position sweep probes truncation by design. Its fractions are not estimates of traffic or model accuracy. Evaluate downstream usefulness separately with the same model, page pairs and budget, hiding the method from the reviewer.

Keep the reference fixed during an experiment. After accepting a change, review the candidate JSON from its clean commit and promote the improved results in a separate diff. Preserve every passing target. The comparator rejects a changed case-module fingerprint, missing outcomes and metric-set changes. When cases change, run the new suite against the previous code first and start a new comparison series. Use the existing retrieval benchmark for database ranking and multilingual questions.

### Optional attribution contract for message adapters

Use `secondbrain.attribution.commitment_role` on the decisive approved
excerpt. Supply the trusted author flag in `mine`, mark a personal action
with `personal=True` and set `author_marked` only if a third-party proposal
identifies this exact sender. Omit an unsupported commitment when the
result is `None`. This checks authorship and a few common acknowledgements.
The meaning of the statement still requires review.

`evidence_trace(primary, context)` accepts local records containing
`id`, `at`, `mine` and `text`. Use a stable, opaque local ID. Bind the
result to the version of the proposal. Changing any of up to three
supporting excerpts changes the trace. Keep these pseudonymous references
private. The helper is optional and enables no collection or publication.

## Paired citation and effective date checks

[Honcho by Plastic Labs](https://github.com/plastic-labs/honcho/blob/2d852e4734a475977b9fb6eac975f6bff3455b91/src/models.py#L1160-L1177) inspired the distinction between evidence and premises. This implementation checks pinned Wiki citations locally. The date filter, source validation and history checks use the existing Wiki format. See [design influences](../README.md#design-influences).

The same [synthetic cases](../tests/fixtures/citation_contract.json) ran against `87c854d` and the revised readers. The initial 24 citation cases were followed by 13 URL edge cases. Tests were applied before each change. Scores are counts of expected behaviors on deliberately difficult cases.

| Check | Before | After |
| --- | ---: | ---: |
| Inspector, citation and pin classification | 18/37 | 37/37 |
| MCP explain, citation and pin classification | 29/37 | 37/37 |
| Inspector, explicit predecessor or uncertainty | 4/12 | 12/12 |
| MCP explain, explicit predecessor or uncertainty | 9/12 | 12/12 |
| MCP effective date, boundaries, overlaps, limits and discovery | 2/11 | 11/11 |

An unrelated duplicate definition no longer invalidates a good pin. A valid citation with an unknown episode remains visible and ungrouped. History resolution requires one earlier claim in the named section. The Inspector preserves the current statement even if the pointer fails. A shared start day provides no within-day ordering.

The previous server did not advertise `explain.valid_at`. The two passing controls were an unfiltered timeline and an overlap that already included both choices. With 24 expired lines followed by one active line, the default response stops before the active line. The selected day retrieves that line in one request. The UTF-8 structured result shrinks from 7,500 bytes to 396 bytes in this fixture, excluding protocol framing. The two cold readers each make two Wiki head checks and two file reads in this fixture, including the policy file. Redirects can add reads as before. No Raw reads, additional model calls, index requests, stores, new grants or scheduled tasks are needed. Real traffic and answer quality can differ.

Run `python -m pytest -q tests/test_citation_contract.py tests/test_citation_support.py`, `node --test mcp/*.test.mjs`, `python tests/control_ui_browser.py` and `python tests/memory_replay.py`. The existing replay retained 104/104 checks. For a paired run, keep the same test files and JSON fixture on both revisions.

## Scoped evidence and rule updates

[Supermemory](https://supermemory.ai/about/) exposes its clients and documents its engine behavior. This evaluation uses the public [MCP reader](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/apps/mcp/src/server/client/index.ts#L342-L381), [mode-specific deduplication](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/packages/tools/src/tools-shared.ts#L295-L315) and [change semantics](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/apps/docs/concepts/graph-memory.mdx#L61-L100). The [MemScore discussion](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/apps/docs/memorybench/memscore.mdx#L25-L48) inspired separate quality and resource checks. We implemented the changes locally and used no provider endpoint, SDK or source code in the runtime.

| Synthetic contract | Before | After | What is checked |
| --- | ---: | ---: | --- |
| Compact section | 12/15 | 15/15 | Keep required and nested citations, hand notes, complete reads, policy and fallback behavior |
| Idea prompts | 8/16 | 16/16 | Preserve prose, citation keys, edits and the original cutoff in both stages |
| Rule updates | 10/24 | 24/24 | Twelve change histories evaluated separately during generation and review |

1. A compact section can omit a generated definition only if its pin matches a single metadata record and its managed block checksum passes. A manual definition may use another key. Those links remain visible. Missing or ambiguous direct provenance keeps the existing full-page fallback. Withdrawal checks still see the complete page.
2. Select the same prompt window first, then omit the verified URL footer or its truncated prefix. Keep path attribution and inline keys. Never use freed room to expose additional content. Manual or uncertain footers stay intact.
3. In long excerpts, a replacement can retire only a single strictly earlier rule in force in the named section at the time of the change. Ignore ambiguous and reciprocal pointers for retirement. An unrelated later detail under the same heading remains eligible. The character cap still limits what fits.

Run `node --test --test-name-pattern="scoped passage" mcp/mcp.test.mjs`, `python -m pytest -q tests/test_ideator.py -k "prompt_sources or specific_update"` and `python tests/memory_replay.py`. Use the same test files on both revisions. Full browser checks use `python tests/control_ui_browser.py`. The comparison measures selection and attribution. It does not evaluate generated answers or proposal usefulness.

The reference revision is `79cc63e`. The synthetic memory replay retained 104/104 checks. No extra services or provider configuration are required.
