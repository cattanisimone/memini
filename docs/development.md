# Development

The public-facing name is Memini. Python imports retain the `secondbrain` namespace and environment variables use `BRAIN_`. Worker state and configuration belong outside the checkout.

## Checks

Use the [connector code map](../src/secondbrain/connectors/) to find a reader. Run `python -m pytest -q tests/test_connector_layout.py tests/test_source*.py tests/test_collectors.py tests/test_mail*.py` to check examples, compatibility imports and opt-in profiles. Synthetic clients cover scope, pagination, model permissions, identity and both publication formats. Live compatibility and scheduled authorization require a separate check on the intended account.

Install age and age-keygen for the encrypted recovery and browser tests. The release workflow exercises a standalone round trip and stages a hybrid project outside the checkout. It checks a first note, local and hybrid diagnostics, and one fictional email import from the same wheel. The default tests never pull a Docker image or fetch E5 weights. To include the temporary local vector stack, install the embeddings extra and set `MEMINI_TEST_VECTOR_IMAGE` to a reviewed `pgvector/pgvector@sha256:<digest>` for PostgreSQL 17. This opt-in test creates a fresh local Compose project, loads E5 and removes that project and its volume on exit. Use a disposable test host.

From the repository root with a Python virtual environment active and recent Node.js and Deno 2 releases installed, run the following.

```sh
python -m pip install 'setuptools>=77.0.3' build wheel -e '.[test,telemetry]'
python -m pytest -q tests deploy/local
node --test mcp/*.test.mjs
deno check --frozen mcp/mod.ts deploy/local/serve.ts deploy/supabase/functions/memini-mcp/index.ts
```

The [CLI tests](../tests/test_cli.py) exercise the real MCP handler on loopback with synthetic stores and identities. Install a recent Node.js release to include these checks. Run `memini demo` to check a citation in a fresh Python installation.

For the independent browser suite, install Playwright and its Chromium build. The suite chooses a free loopback port. Set `MEMINI_BROWSER_TEST_PORT` to choose a specific free port. The suite supplies synthetic responses. Set `CHROMIUM_PATH` to an existing Chromium executable if needed.

```sh
python -m pip install playwright
python -m playwright install chromium
python tests/control_ui_browser.py
```

Optional tests can skip when dependencies or integration services are absent. Review skips with `pytest -rs`. These checks do not certify a production deployment.

## Control room styling

Ideas and Skills use the shared Control room breadcrumb and revision indicators above the title. On phones the compact navigation replaces that header. The review panes use the same title size, search fields, selected rows and square controls as the rest of the workspace. The Skills shadow tree inherits the theme, fonts and review layout variables from the host. Use the existing status colors and keep circular status markers distinct from controls. The Chromium suite checks computed styles in both themes and exercises the phone layout, review actions and settings dialog with synthetic data.

Architecture keeps the **Legend** button beside the reading direction controls. Open it to highlight component types, read status colors and compare connection styles. Choose the active type again to clear the highlight. Escape, the close control or a click outside dismisses the panel. On a phone, choose **Diagram** first.

The diagram uses the space below the title and alerts in either reading direction. Opening the legend leaves the diagram in place. The SVG stays between 85% and 100% of its native dimensions. The workspace scrolls when the diagram cannot fit at the minimum readable scale. Phones still open the list first and allow panning in Diagram mode.

## Browser and install icons

The [Cobalt Territori master](brand/memini-cobalt-glass.png) uses overlapping regions with softened corners. Use this PNG for install icons. The [original vector mark](brand/memini-cobalt-app-icon.svg) keeps its separate regions. Export the full opaque square at 180 px for the Apple touch icon and at 192 and 512 px for the web app manifest. Leave the corner mask to the operating system.

The browser tab uses the [Cobalt Territori favicon](../src/secondbrain/ui/favicon.svg) with a solid background and a lime center. Keep the 16, 32 and 48 px PNG fallbacks in sync with the SVG. The desktop sidebar and phone header use separate assets.

## Architecture and retrieval checks

Follow the [shared instructions](../AGENTS.md) when a change affects a workflow. Check Memory, Ideas and Deployment in both directions, including shared positions, highlighting, node details and the phone layout. Update the illustrative screenshots when the reference installation changes. Use [the Aurora fixture](../benchmarks/README.md) for a disposable database and real multilingual weights. See [the Edge build](supabase.md#optional-edge-e5) for encoder parity checks.

## Scope of the preview

- Available for inspection: Python ingestion and workers, Git storage, SQL schema, MCP server, Atlas, Ideas, monitoring UI, retrieval benchmark, local deployment and optional Supabase Edge packages.
- Requires independent setup: OAuth, access to model providers, GitHub App installations, embeddings, telemetry backends and periodic jobs.
- The [extractor framework](extractors.md) includes normalized readers and disabled examples. Run `python -m pytest -q tests/test_extractor*.py` with synthetic inputs.
- External adapters illustrated by the architecture panel, including mailbox, browser and portfolio collectors, are examples of possible sources. Live access requires separate configuration. The [Mail adapter](mail.md) ships unbound.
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
