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

Follow the [shared instructions](../AGENTS.md) when a change affects a workflow. Check the single Components diagram and the single Deployment diagram in both directions, including node details and the phone layout. Update the illustrative screenshots when the reference installation changes. Use [the Aurora fixture](../benchmarks/README.md) for a disposable database and real multilingual weights. See [the Edge build](supabase.md#optional-edge-e5) for encoder parity checks.

## Scope of the preview

- Available for inspection: Python ingestion and workers, Git storage, SQL schema, MCP server, Atlas, Ideas, monitoring UI, retrieval benchmark, local deployment and optional Supabase Edge packages.
- Requires independent setup: OAuth, access to model providers, GitHub App installations, embeddings, telemetry backends and periodic jobs.
- External adapters illustrated by the architecture panel, including mailbox, browser and portfolio collectors, are examples of possible sources. This edition does not install them.
- Screenshot data is synthetic. No sample server, production jobs, operational logs or personal archive is distributed.

## Review a snapshot before sharing

Run `python3 scripts/check_public.py` after staging changes. It scans the Git index. Add `--history` to include commits reachable from local refs in a complete clone. Supply extra private terms as newline-separated values in the local environment variable `MEMINI_PRIVATE_TERMS`. Never commit the list. File identifiers in reports are the first ten hexadecimal digits of SHA-256 of the repository-relative path.

The check catches common home paths, email addresses, token formats and PNG metadata. Inspect names, screenshots, embedded assets, logs, branch names and release descriptions separately. Review the rendered README with synthetic data. A clean scan cannot establish that all personal information is absent.

For a first release from a private workspace, run `bash scripts/clean_snapshot.sh ../memini-preview` from a clean checkout. This creates a separate local repository with one neutral commit and the same tracked files. Check the result with `git -C ../memini-preview log --all --format=fuller`. It has no remote. The original workspace and its history remain private. Preserve all licenses, attribution and notices when preparing a release.
