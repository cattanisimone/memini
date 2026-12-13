# Control room and optional Grafana

[Deployment options](deployment.md) · [Worker setup](workers.md) · [Ideas](ideas.md)

Start with files on the worker. Add Grafana Cloud Free for remote troubleshooting and alerts if your workload fits the [current quotas and retention](https://grafana.com/pricing/). The core pipeline has no dependency on Grafana.

## 1. Local receipts and Atlas

Set `"BRAIN_DREAM_RUN_RECEIPTS": "1"` in the active private worker JSON. Run Dreamer and look for a new JSON receipt under the configured `BRAIN_STATE_DIR/receipts`. These files record timings, phase outcomes and available usage. Protect them and set a retention policy.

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

The included [run monitor](../src/secondbrain/run_monitor.py) is a separate Grafana Cloud integration. It forwards bounded run summaries to Loki and reads recent history for the UI. It requires the standard `$HOME/.config/memini/jobs.json` with OTLP log-write settings, even if your supervisor uses a different config. Align its receipt directory and instance. Use a separate **logs-read** credential in `$HOME/.config/memini/grafana-read.env` (owned by you, mode 0600, no symlink).

```dotenv
GRAFANA_LOKI_URL=REPLACE_WITH_STACK_HTTPS_LOKI_ORIGIN
GRAFANA_LOKI_USER=REPLACE_WITH_LOKI_INSTANCE_ID
GRAFANA_READ_TOKEN=REPLACE_WITH_READ_ONLY_TOKEN
```

Run `python -m secondbrain.run_monitor` once. Check the printed export and read statuses, pending count and `monitoring.json` alongside the standard backlog file. Look for `{service_name="brain-runs"}` in Loki. Schedule it separately if wanted. The bridge validates Grafana Cloud hostnames. A self-hosted Loki installation needs an adaptation even when ordinary OTLP export works.

![Illustrative worker costs from fictional run records](screenshots/costs.png)
