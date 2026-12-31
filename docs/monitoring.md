# Control room and optional Grafana

For [standalone setup](standalone.md), run `memini local ui` and open the printed loopback address. Memory and Deployment describe this computer. Raw and Wiki status indicate readable Git revisions. Test actual search separately. Ideas and hosted usage panels are absent from this profile. The rest of this guide applies to managed workers and remote gateways.

[Deployment options](deployment.md) · [Worker setup](workers.md) · [Ideas](ideas.md)

Start with files on the worker. Add Grafana Cloud Free for remote troubleshooting and alerts if your workload fits the [current quotas and retention](https://grafana.com/pricing/). The core pipeline has no dependency on Grafana.

## Extractor instances and reporting time

Use the same `BRAIN_MONITOR_TIMEZONE` IANA name in the worker jobs JSON and control room JSON for reporting days and civil times. The default is UTC. Existing installations can retain their previous reporting days by setting `Europe/Rome` in both before upgrading. An instance's schedule timezone is independent. Match the reporting zone to the scheduler host for legacy local browser checks.

[Extractor runs](extractors.md) produce a receipt per attempt after acquiring the instance lock. The optional run monitor forwards the non-sensitive instance ID as `Extractor <id>`, outcome, timestamps, counts and available numeric usage. It omits record text and adapter settings. The Raw queue groups unrecognized source names under **Other extractors**. The reference browser, Mail and Portfolio jobs retain compatibility with existing receipts. Their presence in the diagram does not start any job.

## 1. Local receipts and Atlas

Set `"BRAIN_DREAM_RUN_RECEIPTS": "1"` in the active private worker JSON. Run Dreamer and look for a new JSON receipt under the configured `BRAIN_STATE_DIR/receipts`. These files record timings, phase outcomes and available usage. Protect them and set a retention policy.

[Document checks](dreamer-sources.md#publication-and-cost) appear in the Dreamer inspector and individual runs. The latest scheduled receipt distinguishes configured sources from actual reads. Claude Code entries report strict or profile discovery settings. A missing scope on an older receipt cannot establish isolation. A search with candidates alone supplies no citable document. Raw material and worker settings stay out of the dashboard.

For Atlas, give the worker read access to a **separate, private Wiki clone**. The example assumes a Git credential helper with access to that store. Replace the login. Run the clone only once, then refresh it and the backlog together. Activate the worker environment and use the correct jobs file for your deployment.

```sh
python -m pip install -r requirements-control-ui.txt
UI="$HOME/Library/Application Support/Memini/control-ui"
JOBS="$HOME/.config/memini/jobs.json"
install -d -m 700 "$UI"
git clone https://github.com/YOUR_GITHUB_LOGIN/memini-wiki.git "$UI/wiki"
git -C "$UI/wiki" pull --ff-only
python -m secondbrain.processing_lag --config "$JOBS" --output "$UI/backlog.json"
```

Create `$HOME/.config/memini/control-ui.json` with mode 0600. Set `BRAIN_WIKI_REPO`, `BRAIN_RAW_REPO`, `BRAIN_STATE_DIR` and `BRAIN_UI_BACKLOG_FILE` to match the instance. Use the expanded absolute path of `$UI/backlog.json`. If you need a custom Indexer log, set `BRAIN_UI_INDEXER_LOG`. Leave database and service health settings unset until you have separate read access.

```sh
python -m secondbrain.control_ui --config "$HOME/.config/memini/control-ui.json" \
  --wiki-checkout "$UI/wiki"
```

Open [the loopback UI](http://127.0.0.1:8787). Keep it private. Schedule the pull and observation together, for example every five minutes. Atlas checks that the observation is fresh and matches the clone's HEAD. If it refuses to load, compare `git -C "$UI/wiki" rev-parse HEAD` with `wiki_sha` and refresh both. The [Ideas browser bridge](ideas.md) has additional identity requirements.

Atlas serves only Wiki pages and hubs. Only Wiki citations count toward size, relevance and citation colors. Raw and project files never become nodes, edges, search hits or community members. Opening a page requests its external references from `/api/page-body` at the verified Wiki revision after withdrawal checks. The Inspector opens immutable GitHub links with your existing GitHub access. The service reads no external file for this view. The graph and hover response omit the source list.

**Citation support.** In the Inspector, check the footnote keys attached to each dated decision or preference, its validity interval and any explicit predecessor. External pins cited in the body appear first. Other references are collapsed and remain available for withdrawal checks. The group numbers apply only to this page at this revision. Shared evidence IDs, fingerprints and explicit origins join passages. A summary requires one same-export parent present in the direct citations. An unresolved key has no unique matching citation. Links for that key stay under other page references. A valid Raw link with no reliable episode stays visible as “origin unknown” and contributes no group. Wiki premises are separate. A predecessor must be unique, start earlier and have no reciprocal link. A failed history check keeps the statement and its evidence visible. A group counts neither votes nor independent events. The view reads existing Wiki metadata on demand without changing the index, retrieval, Raw access, confidence or the forget ledger.

**Reading a page.** The Inspector keeps the close button (×) at the top as you scroll. Press Escape to close it. Expand **Island placement** to see why neighboring islands are nearby. This section starts open for territories and closed for individual pages. The map and its selection stay in place when you expand the section.

A numbered note in the text moves focus to the matching pinned link under **Citation support**. Follow the link there to open the source. Note numbers are local to the page and separate from evidence group numbers. Unknown origins, unresolved references and keys without a matching direct link retain their original markers.

**Territory selection.** Select a page in Relational cartography to frame its whole territory alongside the Inspector. A thin border follows the polygon as you zoom. Keyboard focus adds a dashed line. On phones, close the Inspector to see the selected area on the full map.

**Island placement.** In Relational cartography, find **Islands** next to **Group layout** below the search field. On phones, open **Map settings**. **Islands → Relations** automatically positions whole islands near the territories they are most connected to. An island with ties to two others can sit between them. **Islands → Size** restores the compact packing. Both views use the same boundaries, pages and relative areas. **Size by** controls area independently. Switching islands reuses the loaded map and fits it to the viewport.

Atlas first follows explicit Wiki links, dependencies and citations between islands. It then uses reciprocal page matches, distinctive mutual matches between entire territories and shared projects. Specific subdomains and a common parent domain can place otherwise disconnected islands. The parent must identify 2–8 islands in the same context. A single incidental page on a mixed island is ignored when there are alternatives. External references, index navigation and context alone provide no attraction. Unmatched islands use stable positions in open water. If the entire map lacks cross-island signals, the view stays compact and hides the switch.

Select a territory and open **Inspector → Island placement**, or open a page directly. Each row names the two territories and the signal used to position their islands. Select the row to visit its counterpart. Unmatched islands show whether the island contains only index pages, the vectors are unavailable or the comparisons were inconclusive. The distance between coastlines is approximate. Only explicit Wiki connections draw lines. Above 200% zoom, focus a territory to see its lines. The counter reports visible lines.

The control room matches the Indexer's local vector cache to passage hashes from the visible Wiki at the verified revision and policy. It averages unique passages per page, normalizes each page and compares territory averages within a context. A reciprocal match must stand out from the five nearest alternatives on each side. Missing, unsafe or incompatible caches disable this comparison. The map can still use explicit connections, valid page pairs and tags. The browser receives placement reasons, never vectors, hashes of passages or similarity scores. This uses the existing local cache with no extra database queries, model requests, permissions or scheduled jobs.

If placement looks stale, compare the snapshot revision and forgetting policy with the Wiki. Older snapshots still provide groups until the Indexer refreshes them. The control room uses the local pairs for layout and returns a layout identifier to invalidate cached maps. It does not expose the pair list through the graph response.

## Choose monitoring sources

Raw, Quality, local Health checks and [Dreamer history](http://127.0.0.1:8787/#runs) work independently of Grafana and the Supabase sampler. Dreamer history includes usage estimates from receipts. Architecture describes the reference deployment and only links to enabled views.

Set the following strings in the private control UI JSON and restart the service. When upgrading an existing deployment with the capacity sampler, add its switch explicitly.

| Setting | Effect |
| --- | --- |
| `BRAIN_UI_RUN_MONITOR_ENABLED` | `"1"` enables Costs and run history in Health and Architecture. `"0"` disables them. If omitted, the standard worker directory uses the presence of the standard `grafana-read.env` configuration. The UI never reads its contents. Set this switch explicitly for other paths. |
| `BRAIN_UI_SUPABASE_USAGE_ENABLED` | Set to `"1"` when you configure the capacity sampler. Cloud and quota alerts are off by default. |
| `BRAIN_UI_GRAFANA_URL` | Optional HTTPS dashboard URL for Open Grafana. Omit credentials, query and fragment. This link is independent of historical data. |

These settings describe the installed readers. They start no jobs and grant no service access. OTLP export and the database probe have their own settings. Keep all service tokens with the workers.

The control room exposes the same `monitoring` flags in `/api/runs` and `/api/status`. Missing or stale snapshots, failed reads and timeouts leave configured views visible. A saved link to a disabled view opens Raw. A temporary failure to load configuration preserves the link for retry.

## Cloud and Quality

Open **Architecture → Memory → Search index** and choose **Capacity sampler** or **Benchmark** under **Related operations**. Follow the connections to each local history and its control room view. The [deployment diagram](deployment.md#reference-topology) shows the hosts for the source services. The example schedules require separate setup.

**Monitoring → Cloud** reads `supabase-usage.json` next to the configured backlog file. To populate it, run the optional sampler in a private worker process with `SUPABASE_PROJECT_REF` and `SUPABASE_ACCESS_TOKEN` set for the target project. The token must allow the read-only database query and analytics endpoints. Keep it out of the browser, Edge secrets and the control room process. Use a separate directory for each project.

```sh
MEMINI_CONTROL_DIR="$UI" python -m secondbrain.control_usage
```

A six-hour interval is a reasonable starting point. The sampler reads project totals, function traffic and available Indexer measurements from `indexer.log` in the parent directory. The local file contains aggregate counters, timestamps and a hash that prevents mixing projects. Missing data can leave gaps. Readings older than 12 hours are flagged. The display uses 70% and 90% thresholds against [reference limits](../src/secondbrain/control_usage.py). Verify your plan and billing window separately. The 30-day traffic and invocation projections depend on observed hours and cover only part of organization usage.

**Monitoring → Quality** reads `retrieval-quality.json` in the same directory. [Run the benchmark](../benchmarks/README.md) with questions and expected paths from your own Wiki. Check the sample size, missing references and control cases before comparing rankings. Run it manually first and schedule it only if the database cost is acceptable. A healthy gateway can still return a poorly ranked page.

## 2. Add OTLP export

Install the extra in the **same virtual environment** the scheduler uses.

```sh
python -m pip install -e '.[telemetry]'
```

In Grafana Cloud create a stack, open the [OpenTelemetry connection instructions](https://grafana.com/docs/grafana-cloud/send-data/otlp/send-data-otlp/) and generate write credentials for the signals you enable. Merge the following keys into the private job JSON. Replace both samples with the supplied OTLP/HTTP base endpoint and encoded header. Never put the actual values in Git or the browser.

```json
{
  "BRAIN_OTEL_ENABLED": "1",
  "OTEL_EXPORTER_OTLP_ENDPOINT": "https://collector.example.invalid/otlp",
  "OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Basic%20REPLACE_ENCODED_CREDENTIAL"
}
```

Use the base URL without a signal suffix. For a local OpenTelemetry Collector use its own receiver, for example `http://127.0.0.1:4318`, and omit cloud headers on that hop. OTLP export also enables local Dreamer receipts. To return to local-only operation remove the export settings, keep the receipt switch and stop any separate forwarding job.

## 3. Verify in Explore

Run both workers once. Select a time range that covers those runs. Build panels from observed fields. The following are starting points, not a dashboard import.

| Signal | Where to look | Useful panel or alert |
| --- | --- | --- |
| Dreamer traces | Tempo TraceQL `{ resource.service.name = "brain-dreamer" && name = "dreamer.run" }` | Duration and failed phases. Compare model time with publication time. |
| Indexer logs | Loki LogQL `{service_name="brain-indexer"}` | Check the last outcome and new vectors. |
| Indexer metrics | Search for `brain.indexer.run.success`, `brain.indexer.run.duration` and `brain.indexer.run.completed.timestamp`. Prometheus may normalize dots and append units. | Alert on failure or a missing completion after two expected intervals. |

Check the last local receipt before assuming a missing trace means a failed job. Check export credentials, endpoint paths, signal permissions, sampling and the time range. Avoid high-cardinality labels such as file paths and run IDs. Usage-derived costs are estimates and can differ from a subscription bill.

## 4. Optional Costs and Health history

A red dot beside **Health** and on the mobile menu indicates an active
failure. Its tooltip names the affected checks. The dot clears on recovery,
even while failed runs remain in the selected history. Filtering the chart
does not hide active failures.

ChatGPT data freshness follows the published Raw window. Once local worker
receipts exist, only a new worker result can clear a failed execution.
A manual publication still appears in the inspector and advances freshness.
Failed receipts can include a fixed reason code for exhausted credits, usage
limits, billing, authentication or browser connectivity. A zero token count
alone cannot identify a cause. Unknown codes and provider text stay out of Health.

Mail uses the most recent collector receipt for **Latest result** and its
current check. Only a `setup-required` receipt reports missing setup. An
absent receipt leaves the result unknown. Credential files are never used as
a health probe. The success percentage excludes setup attempts.

The included [run monitor](../src/secondbrain/run_monitor.py) is a separate Grafana Cloud integration. It forwards bounded run summaries to Loki and reads recent history for the UI. It requires the standard `$HOME/.config/memini/jobs.json` with OTLP log-write settings, even if your supervisor uses a different config. Align its receipt directory and instance. Use a separate **logs-read** credential in `$HOME/.config/memini/grafana-read.env` (owned by you, mode 0600, no symlink).

```dotenv
GRAFANA_LOKI_URL=REPLACE_WITH_STACK_HTTPS_LOKI_ORIGIN
GRAFANA_LOKI_USER=REPLACE_WITH_LOKI_INSTANCE_ID
GRAFANA_READ_TOKEN=REPLACE_WITH_READ_ONLY_TOKEN
```

Run `python -m secondbrain.run_monitor` once. Check the printed export and read statuses, pending count and `monitoring.json` alongside the standard backlog file. Look for `{service_name="brain-runs"}` in Loki. Schedule it separately if wanted. The bridge validates Grafana Cloud hostnames. A self-hosted Loki installation needs an adaptation even when ordinary OTLP export works.

![Illustrative worker costs from fictional run records](screenshots/costs.png)
