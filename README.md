<!-- Cobalt 3D uses the same colors in both themes. On small screens the tagline wraps to two lines. -->
<picture>
  <source media="(max-width: 640px)" srcset="docs/brand/memini-cobalt-3d-mobile.png">
  <img alt="Memini — Open-source memory for your AI assistants" src="docs/brand/memini-cobalt-3d.png" width="100%">
</picture>

[![M8ven Score](https://m8ven.ai/badge/mcp/cattanisimone-memini-gxsyqs?v=90b80d740bebfb139b8297dfd4622e2d)](https://m8ven.ai/mcp/cattanisimone-memini-gxsyqs?s=readme)

Memini gives your AI assistants a shared, private Markdown wiki. Save a note in one assistant and ask about it in another. Every cited answer takes you back to a Git revision and the evidence behind it.

[Get started](#get-started) · [CLI](docs/cli.md) · [Architecture](#architecture) · [Retrieval](#retrieval) · [Ideas](#ideas) · [Run a first test](#try-a-single-pipeline-test) · [Deployment](docs/deployment.md) · [Release builds](docs/releases.md) · [MCP](mcp/README.md) · [Security](SECURITY.md)

## Get started

The `memini` command comes from [memini-workbench on PyPI](https://pypi.org/project/memini-workbench/). Try it with [uv](https://docs.astral.sh/uv/) and Git. The first run downloads the package and dependencies. The demo uses a fictional note and runs offline.

```sh
uvx --python 3.12 --from memini-workbench memini demo
```

**Want to keep your notes?** Choose where they live. Both options run Dreamer on your computer.

| | Local | Hybrid |
| --- | --- | --- |
| Notes and Wiki | Two private Git stores on this computer | Two private GitHub repositories |
| Assistant access | Local MCP over stdio | HTTPS with OAuth |
| Search | Local word search, optional E5 and pgvector | Supabase, optional query encoder |
| While your computer sleeps | Unavailable | Capture and the last indexed results can stay online |
| Setup | [Start on one computer](docs/standalone.md) | [Prepare cloud services](docs/setup.md) |

### Install locally

Start in a personal account on macOS or Linux with Git, [uv](https://docs.astral.sh/uv/) and Node.js 22+. Already using Memini? Check [upgrades and rollback](docs/releases.md#upgrade-or-roll-back-with-uv) first.

Choose **local** in the guide and accept the defaults to save a fictional Aurora note. Memini retrieves the page and verifies its citation before creating your instance. No hosted account, API key, Docker or model download is required.

```sh
uv tool install --python 3.12 'memini-workbench[local]'
memini init
memini doctor --local --query Aurora
memini local ui
```

One installation includes [file readers](docs/collectors.md) for text, WhatsApp excerpts, ChatGPT exports and `.eml` messages. They start disabled. Run `memini collectors list` and choose a reader per instance. For example, `memini collectors enable mail` permits manual imports from selected files without opening an account.

Browse [connectors by source](integrations/) for prerequisites and disabled examples. Run `memini sources list` to see the profiles included in your build. An existing GitHub CLI login can read selected project boards. Google APIs and agent profiles require an [authorized instance binding](docs/sources.md#bind-a-trusted-reader). Try an example offline before granting access. No account is linked by installing the package.

Open [the local map](http://127.0.0.1:8787/) while the last command runs. Press Ctrl-C to stop the viewer. The offline writer quotes each note with its source. Keep using the same `--root` if you chose a custom directory.

[Connect an assistant](docs/standalone.md#connect-an-assistant) · [Add a note](docs/standalone.md#first-note) · [Choose a model](docs/standalone.md#choose-a-model) · [Import a file](docs/collectors.md) · [Encrypted backups](docs/backups.md) · [Classify and review exports](docs/export-policy.md) · [Customize an instance](docs/instance-extensions.md) · [Try the two-week beta](docs/beta.md)

<details>
<summary><strong>Copy a local installation prompt</strong></summary>

```text
Install a standalone instance of https://github.com/cattanisimone/memini
on this computer. Read README.md and docs/standalone.md first. Check Git,
uv, Node.js 22+, existing installations and port 8787. Preserve existing
profiles and stores. Choose a new private directory outside Git and sync
folders. Record the revision installed and use that revision's instructions.

Install memini-workbench[local] from PyPI with uv and Python 3.12.
Run memini init --local with the chosen root and port. Keep Git data
on this device. Run memini doctor --local --query Aurora with that root.
Use only fictional notes. Verify idempotent capture, offline Dreamer, local search,
fetch and the source citation in the loopback UI. Check MCP over stdio
in read-only mode. Give me the exact client configuration for this root.
Do not enable write access, models, Docker, imports or scheduled jobs
without asking me. Report the paths, test results and backup procedure.
```

</details>

### Set up a hybrid instance

Install the worker with its embedding dependencies, then generate a private configuration, SQL schema and Supabase project on this computer.

```sh
uv tool install --python 3.12 'memini-workbench[embeddings]'
memini setup --hybrid
memini doctor --hybrid
```

**Cloud provisioning is a separate step.** Continue with [private GitHub stores and workers](docs/setup.md) and [Supabase and OAuth](docs/supabase.md). Review where model requests go before using real notes. To serve remote clients from your own Mac with GitHub storage, see the [Mac-hosted guide](deploy/local/README.md).

<details>
<summary><strong>Copy a hybrid installation prompt</strong></summary>

```text
Help me install https://github.com/cattanisimone/memini with local workers
and a hosted gateway. Read README.md, docs/setup.md, docs/workers.md,
docs/supabase.md and docs/deployment.md at the revision you install.
Check for existing stores and services. Install memini-workbench[embeddings]
from PyPI with uv and Python 3.12. Run memini setup --hybrid in a new
private directory. Use memini doctor --hybrid with that root to
check staging. Keep secrets out of chat, Git and logs.

Show me costs, permissions and data flows before creating GitHub or
Supabase resources, registering OAuth, deploying or using a model.
With my approval, use dedicated private Raw and Wiki repositories,
a scoped GitHub App, a fresh Supabase project and separate database roles.
Select the model and fallback policy explicitly. Follow the first
end-to-end check with the fictional Aurora note. Verify duplicate capture,
read-only denial, Dreamer, indexing, search, fetch and the Git citation.
Leave optional collectors and schedules disabled. Report the revision,
what is staged, what is running, any blockers and recovery steps.
```

</details>

## A decision you can trace

**Why does the tidal buoy sample at dawn?** At Aurora, a fictional polar research station, the answer is spread across two projects. The Knowledge Map shows how the buoy team’s field notes connect to the weather station’s radio schedule.

![Atlas showing the projects and notes of the fictional Aurora field station](docs/screenshots/atlas.png)

The buoy page cites a field note explaining that the weather station has the only radio slot at sunset. That leaves the dawn slot for the buoy. The original observation lives in **Raw**. The explanation and its references live in the **Wiki**.

A single dawn reading and the tidal survey can each have a page. An [`instance_of` link](docs/workers.md#review-and-typed-links) lets you follow the reading to the survey or find individual readings from the survey. Atlas can also place similar notes closer together without adding a link. Open **Inspector → Island placement** to see why territories sit together. The Inspector distinguishes recorded Wiki connections from similar content and shared classifications.

<details>
<summary><strong>See the Wiki page and its original source</strong></summary>

![The Tidal buoy page, its source, revision and related decisions](docs/screenshots/evidence.png)

</details>

<details>
<summary><strong>Explore connections in the network view</strong></summary>

The same set of pages can be explored as a graph. Follow links across projects or inspect the evidence behind one page.

![Graph view of Aurora research projects](docs/screenshots/network.png)
</details>

<details>
<summary><strong>See how worker costs change over time</strong></summary>

The control room groups runs by component when you [enable run history](docs/monitoring.md#choose-monitoring-sources). Local Health checks and Dreamer receipts remain available without Grafana. These illustrative estimates use generated records and do not represent a bill or a pricing forecast.

![Cost breakdown and changes by component using synthetic run data](docs/screenshots/costs.png)
</details>

## Ideas

The optional Ideator compares related Wiki pages and proposes a next step. For Aurora, it suggests checking the two radio schedules for overlaps before each deployment. Review the sources, leave a comment or defer the decision. Accepting saves an opportunity to Raw without starting any work.

![Ideas inbox with a proposed radio schedule check and its supporting notes](docs/screenshots/ideas.png)

<details>
<summary><strong>Inspect the agent checks and defer a decision</strong></summary>

![Review history, automated checks and the Later action in light mode](docs/screenshots/idea-checks.png)

</details>

<details>
<summary><strong>Follow a proposal from the index to human review</strong></summary>

The Ideator reads related pages. The Ideas API records reviews in a private Git store. Only acceptance adds an opportunity to Raw. Both the control room and authorized MCP clients use the same review history.

</details>

[Explore Ideas and configure the review workflow](docs/ideas.md)

## Skill Curator

An [optional weekly worker](docs/skill-extractor.md) evaluates recurring decisions
and failures. Enable public discovery to compare existing skills, imports, local
adaptations and combinations against the same unaided baseline. It tracks pinned
sources and retains the current release when an update conflicts or fails its tests. The optional **Skills** view in the control room shows proposals, the local catalog,
comparisons and review settings. Personal catalogs and deployment remain under instance control.

## Architecture

Dreamer can [assemble an event page](docs/dreamer-graph.md#event-pages)
from separate daily notes. For example, a fair announcement and a venue
confirmation can become one page. A later move updates that page with
the new venue first and the earlier plan in its cited history.

The Dreamer can turn separate, cited observations into one searchable
question and a short answer with limits. It checks for contrary evidence,
keeps the original pages, and withdraws untouched syntheses when their
premises change. See [the comparison and its limits](docs/reflection.md).
Dreamer records which version wrote a page. When an editorial rule improves,
it can [recheck older pages during normal review](docs/workers.md#incremental-knowledge-review)
without a full backfill.

An **extractor** reads one source and publishes evidence to **Raw**. The framework handles retries and checkpoints. An adapter defines how to read the source. Your private configuration gives each instance an ID, source settings and schedule. [Preview two fictional readings or build an adapter](docs/extractors.md).

MCP capture and account imports also feed Raw. Dreamer reads new evidence, checks proposed edits against their sources and commits cited Markdown to the Wiki. Indexer picks up that revision on its own schedule. This is why a saved note can have a Git receipt before it appears in search.

An optional [review of isolated pages](docs/dreamer-graph.md#review-isolated-pages) can add a verified navigation link between two cited notes. It runs only on request.

[Dreamer can follow Wiki links](docs/dreamer-graph.md) to check dependent decisions before publishing an update. It can read up to two extra pages from the same context. The original evidence and validated edits stay in Git.

[Read Git projects from Dreamer](docs/project-sources.md) using local checkouts, an existing GitHub CLI login, a GitHub App or a compatible GitHub MCP server. Give each repository one route. Check access with `memini local check-project example-team/aurora` before using a model. Raw and Wiki can stay local.

Each installation decides which document sources and operations it permits. [Check how the scheduled Dreamer accesses a connector](docs/dreamer-sources.md#can-dreamer-use-my-existing-connector). The standard worker can use a [native Claude Code connector](docs/dreamer-sources.md#use-a-native-claude-code-connector) or a direct MCP endpoint to clarify a reference in Raw. [Pin a native connector](docs/dreamer-sources.md#pin-one-connector) to limit the session to one server. The Wiki keeps the original evidence and a dated document citation.

[![Memory view from the Memini control room showing agents, retrieval, Git stores, processing and ingestion](docs/screenshots/components.png)](docs/screenshots/components.png)

Open **Architecture** in the control room. **Memory** traces evidence and search. Switch to [**Ideas**](docs/screenshots/architecture-ideas.png) to follow proposal generation and review. Shared components stay in place. **Deployment** groups services by host. Open **Legend** to highlight Storage, API / MCP or Worker and see what the dots and arrows mean. On a phone, choose **Diagram** first. Open a card to follow its connections. The screenshots use a sample installation with optional collectors and synthetic status data.

[See where each component runs](docs/deployment.md#reference-topology) · [Track Cloud usage and retrieval quality](docs/monitoring.md#cloud-and-quality)

## Retrieval

Ask **“Perché la boa campiona all’alba?”** The relevant field note is in English. Hybrid search combines word matches with multilingual E5 vectors. Each result identifies the Wiki revision you can cite. Check the reported search mode when the encoder is unavailable.

| Question | Tool | What to check |
| --- | --- | --- |
| Which page explains the schedule? | `search` | Best passage per page, effective date filters and the ranking mode used |
| What does the source say? | `fetch` | Read the matching section and its evidence or the full revision from Git |
| What else is linked? | `context` | Follow one hop to related pages at the indexed revision |
| Which dated claim applies? | `explain` | Follow the evidence and optional replacement on a pinned Wiki page |
| What changed since last time? | `changes` | Inspect net file changes since a known commit and restart if the cursor is invalid |

Try the [100-question benchmark](benchmarks/README.md) in English, Italian, Spanish and Portuguese. See [MCP examples and permissions](mcp/README.md#retrieval-contract) for the read tools, capture and optional integrations. The [tool inventory](mcp/README.md#tool-effects-and-grants) maps all 17 hosted tools to their grants, effects and retry behavior.

A [topic hint](mcp/README.md#retrieval-contract) can point back to the first page when a question closely matches a passage. Search still returns its usual results when the hint is absent. Check the linked evidence before relying on a detail.

When a lexical question in English or Italian has no matches, PostgreSQL can compare word stems in a shortlist of up to 40 passages. For example, “Where can I extend the loan of a book?” can match a note about borrowed books. Check the returned passage and its citations. For an answer on a specific day, request `valid_at` on dated claims.

<details>
<summary><strong>How Memini handles stale results and forgotten evidence</strong></summary>

The gateway checks the Wiki’s current forget ledger before returning results. If the index was built under a different ledger, search returns an error until the index catches up. While a forget directive is active, the gateway also refuses historical revisions.

</details>

### Read the code

| Start here | What to look for |
| --- | --- |
| [Capture](src/secondbrain/agent_capture.py) and [imports](src/secondbrain/ingest.py) | How evidence gets a stable identity across retries |
| [Dreamer](src/secondbrain/dreamer.py) and [publisher](src/secondbrain/dreamer_publish.py) | How a proposed edit is checked against evidence before Git publication |
| [Indexer](src/secondbrain/indexer.py) and [SQL](src/secondbrain/sql/schema.sql) | How a Git revision becomes a searchable generation |
| [MCP gateway](mcp/) | How clients search, fetch and capture with separate permissions |
| [Atlas](src/secondbrain/control_relational.py) and [control room](src/secondbrain/ui/) | How relationships turn into a navigable map |
| [Ideator](docs/ideas.md) | How the optional worker proposes ideas for human review |

## Try the CLI

From a checkout with Python 3.11+ on macOS or Linux, follow one fictional observation from Raw to a cited Wiki passage.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
memini demo
```

The demo runs offline with a scripted model reply. [Connect the CLI to your instance](docs/cli.md) to search, pipe notes into Raw, inspect sources and review ideas from a terminal.

## Try a single pipeline test

On a POSIX system with Python 3.11+ and Git, run the following from the repository root.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest -q tests/test_pipeline.py
```

The [test](tests/test_pipeline.py) imports a fictional field note, uses a deterministic model response, builds a searchable passage and checks the citation against the original bytes. It runs in memory without a GitHub account, database or API key.

## Run your own installation

Start with the [deployment guide](docs/deployment.md) for the deployment view, a cost checklist and a first capture-to-search exercise. The hosted recipes below use GitHub. [Standalone instances](docs/standalone.md) keep both Git stores on this computer. Model calls may send selected content to your provider.

| Goal | Guide |
| --- | --- |
| Keep capture and search available while the worker sleeps | [Supabase gateway and index](docs/supabase.md) · [Auth0 with GitHub sign-in](docs/auth0.md) · [Optional Edge E5](docs/supabase.md#optional-edge-e5) |
| Serve remote MCP clients from a Mac | [Mac-hosted bootstrap with Keycloak and Docker Compose](deploy/local/README.md) |
| Check a document mentioned in Raw | [Can Dreamer use my existing connector?](docs/dreamer-sources.md#can-dreamer-use-my-existing-connector) |
| Use an existing model subscription | [Claude-only or Codex with quota fallback and job scheduling](docs/workers.md) |
| Inspect the graph, runs and usage | [Control room, local receipts and optional Grafana Cloud](docs/monitoring.md) |
| Connect ChatGPT to your instance | [Package the optional plugin and verify Ideas consent](integrations/chatgpt-plugin/README.md) |
| Connect a source | [Browse connectors](integrations/) · [Direct and agent access](docs/sources.md) · [Selected files](docs/collectors.md) |
| Configure an extractor | [Guide](docs/extractors.md) · [Instance templates](integrations/extractors/instances.example.yaml) · [Custom adapter](integrations/extractors/custom.py) |
| Add a source or a proposal queue | [Agent capture](integrations/README.md) · [Project sources](docs/project-sources.md) · [Ideas](docs/ideas.md) |

Supabase and Grafana Cloud both offer free tiers with usage limits. Neither is required. For hosted instances, start with [private stores and worker configuration](docs/setup.md) before connecting real data.

## Project status

Memini is a personal project shared for technical review. See the [development notes](docs/development.md) for checks and limitations. The name comes from the Latin *meminī*, “I remember.”

## Design influences

Memini draws on the following references for its memory architecture, retrieval behavior, reasoning, source handling and skill curation. Each reference is tied to a specific implementation or evaluation choice.

### Memory structure, provenance and lifecycle

[Honcho](https://github.com/plastic-labs/honcho) by Plastic Labs inspired several features. We implemented them independently on top of Git and Markdown.

- **Provenance.** Honcho distinguishes [messages cited as evidence](https://github.com/plastic-labs/honcho/blob/2d852e4734a475977b9fb6eac975f6bff3455b91/src/models.py#L1208-L1222) from [prior conclusions used as premises](https://github.com/plastic-labs/honcho/blob/2d852e4734a475977b9fb6eac975f6bff3455b91/src/models.py#L1160-L1177). The Inspector and MCP `explain` make that distinction on a pinned Wiki page. Raw stays outside the Wiki graph.
- **Attribution.** Honcho’s [message attribution rules](https://github.com/plastic-labs/honcho/blob/2d852e4734a475977b9fb6eac975f6bff3455b91/src/deriver/prompts.py#L74-L86) informed how we check who made a commitment and which messages provide context.
- **Context.** Honcho’s [selection of observations](https://github.com/plastic-labs/honcho/blob/2d852e4734a475977b9fb6eac975f6bff3455b91/src/crud/representation.py#L361-L429) inspired the way Ideator reserves space for current decisions in short excerpts.
- **Review.** We adapted Honcho’s [working notes](https://github.com/plastic-labs/honcho/blob/2d852e4734a475977b9fb6eac975f6bff3455b91/src/dreamer/working_memory.py#L461-L471) into expiring page hashes that help the Dreamer vary idle reviews.
- **Processing history.** Honcho’s [write receipts](https://github.com/plastic-labs/honcho/blob/2d852e4734a475977b9fb6eac975f6bff3455b91/src/crud/write_receipt.py#L1-L25) inspired the capture outcomes the Dreamer records alongside its Git checkpoint.

[Hindsight observations](https://hindsight.ai/oss/1.1/developer/observations)
inspired retaining the premises of a synthesis. [Supermemory](https://supermemory.ai/research/longmembench/)
distinguishes derivation from updates. [Zep](https://help.getzep.com/graph-overview)
motivated invalidating conclusions on changes. [Mem0](https://docs.mem0.ai/open-source/features/custom-instructions)
informed the intake guidance. [LongMemEval](https://arxiv.org/abs/2410.10813)
informed the split between synthesis, updates and abstention. We use our own
fixtures, Git revisions and citation checks. These are design references, with
no imported code, benchmark scores or runtime dependencies.

[Purver et al.](https://www.sri.com/publication/speech-natural-language-pubs/detecting-and-summarizing-action-items-in-multi-party-dialogue/) informed the distinction between suggesting and accepting work. [Zep](https://arxiv.org/abs/2501.13956) informed the separation of observation and effective dates. [Hindsight](https://hindsight.ai/oss/developer/observations) informed revisiting a conclusion when its evidence changes. The tests separate lookup from use of evidence following [LongMemEval](https://arxiv.org/abs/2410.10813), [StateMemBench](https://arxiv.org/abs/2608.19652) and [the obsolete facts study](https://arxiv.org/abs/2610.36308). These are design and evaluation references only.

[Hindsight mental models](https://hindsight.ai/oss/developer/mental-models) inspired standing questions with explicit scope and freshness checks. We adapted the [refresh logic](https://github.com/hindsightai/hindsight/blob/39803fb540f41e2ce3d6dde674acdf6329b504eb/hindsight-api-slim/hindsight_api/engine/mental_model_refresh.py) to assemble cited lines from one current Wiki revision on demand. No Hindsight code, service or model is required. See [setup](docs/setup.md#configure-a-mental-model) and [evaluation](benchmarks/README.md#mental-model-checks).

Hindsight's [retraction checks](https://github.com/hindsightai/hindsight/blob/39803fb540f41e2ce3d6dde674acdf6329b504eb/hindsight-api-slim/hindsight_api/engine/reflect/retractions.py) inspired a check for dated copies whose declared premise disappeared or was explicitly replaced. Its [ranking traces](https://github.com/hindsightai/hindsight/blob/39803fb540f41e2ce3d6dde674acdf6329b504eb/hindsight-api-slim/hindsight_api/engine/search/trace.py) inspired a test-only explanation of winning passages. We implemented both independently using the existing SQL ranker. No Hindsight code, service or model is required. See the [paired checks](benchmarks/README.md#derived-claims-and-ranking-traces).

### Retrieval and evidence selection

[Basic Memory](https://github.com/basicmachines-co/basic-memory) inspired the way Memini [reads individual sections](https://github.com/basicmachines-co/basic-memory/blob/8c349bcd1e7b69a2da5b16d35abeab82e0357eee/src/basic_memory/mcp/tools/read.py), [follows links for context](https://github.com/basicmachines-co/basic-memory/blob/8c349bcd1e7b69a2da5b16d35abeab82e0357eee/src/basic_memory/mcp/tools/context.py) and [revisits changes](https://github.com/basicmachines-co/basic-memory/blob/8c349bcd1e7b69a2da5b16d35abeab82e0357eee/src/basic_memory/mcp/tools/changes.py). Its [semantic quality tests](https://github.com/basicmachines-co/basic-memory/blob/8c349bcd1e7b69a2da5b16d35abeab82e0357eee/test-int/semantic/test_semantic_quality.py) also informed the retrieval benchmark. Memini implements these ideas against Git revisions, a forgetting ledger and a PostgreSQL index. Basic Memory is not required to run Memini.

[Supermemory](https://github.com/supermemoryai/supermemory) inspired three [evidence selection checks](benchmarks/README.md#evidence-selection). Its [search modes](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/apps/docs/recall/search.mdx#search-modes) distinguish facts from passages. We keep page ranking intact and prefer a matching passage over a list of links. Its [context selection](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/packages/tools/src/tools-shared.ts#L295-L320) inspired trimming source definitions only after selecting the visible text. Its [update and extension semantics](https://github.com/supermemoryai/supermemory/blob/573060dcb5f0d3683bf46cb21cb1b9f469ba6773/apps/docs/concepts/graph-memory.mdx#memory-relationships) informed how Ideator checks an explicit replacement. These are independent implementations using our existing Wiki and index. No Supermemory code, service or model is required.

[Microsoft's query rewriting guidance](https://learn.microsoft.com/en-us/azure/search/semantic-how-to-query-rewrite) informed the decision to preserve the original question and keep identifiers intact. [Bruch, Gai and Ingber](https://arxiv.org/abs/2210.11934) motivated comparing rank fusion with fixed-position insertion. The [MCP comparison](mcp/README.md#shadow-evaluation) runs with the existing search service. It adds no translation provider or external search dependency.

[@svdepasquale](https://github.com/svdepasquale)'s [lexical reproduction](https://github.com/cattanisimone/memini/issues/1) and [retrieval experiments](https://github.com/cattanisimone/memini/issues/2) prompted our [same-language questions, negative controls and changed-answer checks](benchmarks/README.md#question-recovery). We implemented these independently using PostgreSQL's built-in dictionaries and the existing index. They require no vault-engine installation.

[Silvio De Pasquale](https://github.com/cattanisimone/memini/issues/67) suggested testing semantic evidence for topic hints. [Cohen et al.](https://arxiv.org/abs/2105.04651) motivated checking the reliability of scores separately from ranking. [Kamath, Jia and Liang](https://aclanthology.org/2020.acl-main.503/) inspired measuring precision alongside how often the system abstains. The [E5 model card](https://huggingface.co/intfloat/multilingual-e5-small#faq) explains the narrow cosine range. Our [evaluation](benchmarks/README.md#topic-hints) uses a local rule for this encoder. It adds no trained calibrator, external service or borrowed code.

Silvio De Pasquale’s [first two observations about vault-engine](https://github.com/cattanisimone/memini/issues/2) motivated the [passage benchmark](benchmarks/README.md#passage-coverage). It compares conversational questions with short searches and checks whether one excerpt contains the expected evidence. Our [search contract](mcp/README.md#cited-passages) lets clients answer simple questions from a complete cited passage. Both use the existing index and require no vault-engine code or service.

[Beyond Recall](https://arxiv.org/abs/2612.18117v1) and the [AgentMemory retrieval comparison of 15 December 2026](https://github.com/rohitg00/agentmemory/blob/main/docs/benchmarks/2026-12-15-retrieval.md) inspired a separate [multi-evidence coverage experiment](benchmarks/README.md#multi-evidence-coverage-experiment). It measures whether all required fragments are available within the same result and excerpt-byte budgets, rather than only whether an expected page is present. [Beyond Source Records](https://arxiv.org/abs/2612.06827v1) informed the withdrawal control for a direct observation and its derived copy. We use only independent fictional fixtures; no external dataset, code or runtime dependency is imported.

### Ideas, people and projects

[vault-engine](https://github.com/svdepasquale/vault-engine) by [@svdepasquale](https://github.com/svdepasquale) takes a similar approach to [Ideas](#ideas). Its [dream script](https://github.com/svdepasquale/vault-engine/blob/8605a0c946ee31941b1c0a40b057d7274e11ce8d/maintenance/dream.py) pairs related Markdown pages that don’t link to each other and asks a model to propose ideas supported by both. Its [retrieval tests](https://github.com/svdepasquale/vault-engine/blob/8605a0c946ee31941b1c0a40b057d7274e11ce8d/eval/run-eval.py) check whether an updated fact ranks above the one it replaced.

[svdepasquale’s notes on vault-engine](https://github.com/cattanisimone/memini/issues/2) prompted two checks. [Idea review](docs/ideas.md#review-by-purpose) now distinguishes an invitation to reflect from a practical recommendation. A [topic hint](mcp/README.md#retrieval-contract) can reuse an existing search. Neither feature runs vault-engine or adds a model call.

[People and project review](docs/people-and-projects.md) adapts selective contact creation from [Attio](https://attio.com/help/reference/email-calendar/email-and-calendar-syncing), conservative identity resolution from [Zep](https://help.getzep.com/v4/how-graph-creation-works), connected memory pages from [Jurnie](https://jurnie.ai/help/memory-pages) and dated project updates from [Linear](https://linear.app/docs/initiative-and-project-updates). Dreamer uses cited Markdown, independent episodes and same-context links. These are design references with no shared code or runtime dependency.

### Source ingestion and tool interfaces

The [GitHub MCP Server tool definitions](https://github.com/github/github-mcp-server/tree/abadc771cdadacb4de16dc59dd8faf748ee82ab6/pkg/github) informed the optional project adapter. Memini checks the repository, pins each tree and verifies returned bytes against the blob ID. Only the GitHub MCP route needs a compatible server.

The [GitHub Projects schema](https://docs.github.com/en/graphql/reference/projects) informs the optional issue-card reader. [MCP tool discovery](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) and the [Work IQ entity model](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/work-iq/mcp/entity-model) inform checks on tool schemas and resource paths. The direct board reader and the GitHub CLI project route require `gh`. Agent clients remain under instance control.

The optional document reader uses Anthropic’s [Claude Agent SDK control protocol](https://www.npmjs.com/package/@anthropic-ai/claude-agent-sdk/v/0.3.353) to request a permission-checked tool call without a model turn. Memini selects eligible arguments from Raw. This option requires Claude Code at runtime and adds no SDK dependency.

### Personal skill curation

The [Agent Skills specification](https://agentskills.io/specification) informed the
Curator's portable text and reference layout. The [Anthropic catalog](https://github.com/anthropics/skills)
and [OpenAI plugins](https://github.com/openai/plugins) informed repository discovery.
Only opted-in instances contact external sources. No vendor plugin is bundled here.

[Agent Skills evaluations](https://agentskills.io/skill-creation/evaluating-skills) and
[OpenAI skill evaluation](https://developers.openai.com/blog/eval-skills) informed the
offline comparisons and near-miss tests in the skill worker. Neither runs in the worker.

## License

Memini is licensed under the [Apache License 2.0](LICENSE). You can use, modify and distribute the software, including commercially, subject to the license terms. Third-party dependencies and external services retain their own terms.
