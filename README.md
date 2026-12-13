![Memini — I remember](docs/brand/memini.svg)

Memini gives your AI assistants a shared, private Markdown wiki. Save a note in one assistant and ask about it in another. Every cited answer takes you back to a Git revision and the evidence behind it.

[Architecture](#architecture) · [Ideas](#ideas) · [Run a first test](#try-a-single-pipeline-test) · [Deployment](docs/deployment.md) · [MCP](mcp/README.md) · [Security](SECURITY.md)

## A decision you can trace

**Why does the tidal buoy sample at dawn?** At Aurora, a fictional polar research station, the answer is spread across two projects. Atlas shows how the buoy team’s field notes connect to the weather station’s radio schedule.

![Atlas showing the projects and notes of the fictional Aurora field station](docs/screenshots/atlas.png)

The buoy page cites a field note explaining that the weather station has the only radio slot at sunset. That leaves the dawn slot for the buoy. The original observation lives in **Raw**. The explanation and its references live in the **Wiki**.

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

The control room groups runs by component. These illustrative estimates use generated records and do not represent a bill or a pricing forecast.

![Cost breakdown and changes by component using synthetic run data](docs/screenshots/costs.png)
</details>

## Ideas

The optional Ideator compares related Wiki pages and proposes a next step. For Aurora, it suggests checking the two radio schedules for overlaps before each deployment. Review the sources, leave a comment or defer the decision. Accepting saves an opportunity to Raw without starting any work.

![Ideas inbox with a proposed radio schedule check and its supporting notes](docs/screenshots/ideas.png)

<details>
<summary><strong>Inspect the agent checks and defer a decision</strong></summary>

![Review history, automated checks and the Later action in dark mode](docs/screenshots/idea-checks.png)

</details>

[Explore Ideas and configure the review workflow](docs/ideas.md)

## Architecture

Follow the arrows from **Raw** on the right. Dreamer reads new evidence, checks proposed edits against their sources and commits cited Markdown to the Wiki. Indexer picks up that revision on its own schedule. This is why a saved note can have a Git receipt before it appears in search.

[![Components view from the Memini control room showing agents, retrieval, Git stores, processing and ingestion](docs/screenshots/components.png)](docs/screenshots/components.png)

The **MCP gateway** on the left gives assistants two ways to read. `search` returns ranked passages with a Wiki commit SHA and file path. `fetch` uses that pair to read a specific revision directly from Git, even when the search index is offline.

[Open the full-size view](docs/screenshots/components.png) · [See where each component runs](docs/deployment.md#reference-topology)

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

Start with the [deployment guide](docs/deployment.md) for the deployment view, a cost checklist and a first capture-to-search exercise. Both paths use private Git stores. Model calls may send selected content to your provider.

| Goal | Guide |
| --- | --- |
| Keep capture and search available while the worker sleeps | [Supabase Edge Function and PostgreSQL](docs/supabase.md) · manual recipe |
| Serve MCP and the index from a Mac | [Local bootstrap with Keycloak and Docker Compose](deploy/local/README.md) |
| Use an existing model subscription | [Local Codex login, Claude quota fallback and job scheduling](docs/workers.md) |
| Inspect the graph, runs and usage | [Control room, local receipts and optional Grafana Cloud](docs/monitoring.md) |
| Connect ChatGPT to your instance | [Package the optional plugin and verify Ideas consent](integrations/chatgpt-plugin/README.md) |
| Add a source or a proposal queue | [Agent capture](integrations/README.md) · [Project sources](docs/project-sources.md) · [Ideas](docs/ideas.md) |

Supabase and Grafana Cloud both offer free tiers with usage limits. Neither is required. Start with [private stores and worker configuration](docs/setup.md) before connecting real data.

## Project status

Memini is a personal project shared for technical review. See the [development notes](docs/development.md) for checks and limitations. The name comes from the Latin *meminī*, “I remember.”

## License

Memini is licensed under the [Apache License 2.0](LICENSE). You can use, modify and distribute the software, including commercially, subject to the license terms. Third-party dependencies and external services retain their own terms.
