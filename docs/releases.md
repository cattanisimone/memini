# Installable releases

The source build adds [current task review](dreamer-graph.md#current-task-state) with bounded recall, cited assessments and inactive reminder labels. Read the rollback notes before switching writers.

[Purver et al.](https://www.sri.com/publication/speech-natural-language-pubs/detecting-and-summarizing-action-items-in-multi-party-dialogue/) informed the distinction between suggesting and accepting work. [Zep](https://arxiv.org/abs/2501.13956) informed the separation of observation and effective dates. [Hindsight](https://hindsight.ai/oss/developer/observations) informed revisiting a conclusion when its evidence changes. The tests separate lookup from use of evidence following [LongMemEval](https://arxiv.org/abs/2410.10813), [StateMemBench](https://arxiv.org/abs/2608.19652) and [the obsolete facts study](https://arxiv.org/abs/2610.36308). These are design and evaluation references only.

## Upgrade or roll back with uv

The source build includes [Dreamer project access](project-sources.md) (`dreamer_project_providers=1`). Existing App settings continue to work. A private providers file can map selected repositories to local Git, GitHub CLI, an App or GitHub MCP. The optional MCP route follows the [GitHub MCP Server read contracts](https://github.com/github/github-mcp-server/tree/abadc771cdadacb4de16dc59dd8faf748ee82ab6/pkg/github) and checks returned blobs against a pinned Git tree. No store migration is required.

The 0.6.2 source build adds [direct and agent source profiles](sources.md) (`source_connectors=1`). The [GitHub Projects schema](https://docs.github.com/en/graphql/reference/projects) supplies the direct card fields. [MCP schemas](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) and [Work IQ paths](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/work-iq/mcp/entity-model) guide optional host checks. No new dependency, account, schedule, gateway permission or automatic import is added. Pin the reviewed Git revision until a corresponding package is published. Stop source jobs before rolling back and retain their state. The previous file readers and combined Mail adapter are unchanged.

The [connector layout](../src/secondbrain/connectors/) on main groups readers by source. Existing launcher imports, disabled defaults, file receipts and checkpoints are unchanged. No configuration migration is required. See the [integration directory](../integrations/) for working offline examples.

Version `v0.6.1` speeds up the Control room’s initial graph read with the safe native PyYAML reader where available. Worker parsing and Dreamer 1.1.0 stay unchanged.

Version `v0.6.0` adds [on-demand Wiki exploration](dreamer-graph.md) during ingestion and periodic review (`dreamer_graph=1`). Dreamer 1.1.0 can check dependent decisions before submitting edits. This can add model calls within the shared lookup budget. Set `BRAIN_DREAM_GRAPH=0` to opt out. Page revisions, storage formats, MCP tools and database schema are unchanged.

Version `v0.5.0` includes four [file readers](collectors.md) in one Python distribution. Existing choices and import receipts stay in the instance. New instances start with all readers disabled. The `memini_collector_mail` Python import remains available to account adapters. The local map uses Shapely 2.2.0 on Python 3.15 and keeps 2.1.2 on earlier Python versions. Use Python 3.12 for the embedding and development extras.

Version `v0.4.0` adds [instance extensions](instance-extensions.md) for writers, process descriptions, project exclusions, agent preferences and worker selection. Keep affected jobs stopped if rolling back to a version that lacks their settings.

Version `v0.3.0` adds [reviewed exports](export-policy.md) and optional provider restrictions (`export_policy=1`). Stop model-backed writers before rolling back to a version that ignores the policy.

Version `v0.2.0` adds [opt-in encrypted backups](backups.md) and verified restore (`encrypted_backup=1`). Disable any new backup job before reverting to a release that lacks this command.

Install the CLI with [uv tools](https://docs.astral.sh/uv/guides/tools/) from [PyPI](https://pypi.org/project/memini-workbench/) starting with 0.5.0. Older releases are available from Git tags. Version `v0.1.1` adds guided setup, diagnostics and per-instance file imports. It keeps existing Raw and Wiki formats. No cloud migration or automatic update runs.

1. Run `uv tool list --show-paths` and `memini --version`. Record the previous PyPI version, tag or full commit and all extras and optional packages. Several older commits share version 0.1.0. Use the actual installed revision for rollback.
2. Stop clients, viewers and writers. Make a [private backup](standalone.md#backup-and-recovery). Check which executable is on PATH. Only replace a uv tool you own.
3. Reinstall the selected version with the same extras. This example assumes a local installation. Use `[local,embeddings]` if applicable. For 0.5 or later omit the old `--with memini-collector-mail` option. Use a fresh environment when upgrading with pip. The old Mail distribution has a conflicting dependency and owns the same import path.

```sh
uv tool install --reinstall --python 3.12 'memini-workbench[local]==0.6.1'
memini --version
memini doctor --local
memini local status
```

Verify a known search, fetch and citation, then reconnect clients. Use the same `--root` as before. To roll back, reinstall the version and extras you recorded. For a PyPI install, replace `0.6.1` with the previous published version. For a Git install, use the original tag or commit. For example, the following commands restore the previous tagged CLI for a local installation without optional packages.

```sh
previous=v0.6.0
uv tool install --reinstall --python 3.12 "memini-workbench[local] @ git+https://github.com/cattanisimone/memini.git@$previous"
memini local status
```

If Mail was installed separately, restore it during rollback with `--with "memini-collector-mail @ git+https://github.com/cattanisimone/memini.git@$previous#subdirectory=packages/mail"` on the 0.4 installation command.

Switching versions preserves your instance directory, including new notes. Keep the backup for data recovery. For a virtual environment managed separately, keep the previous environment and switch back to it. Hybrid services follow [their own upgrade steps](deployment.md#upgrading-an-existing-index).

## Build and verify artifacts

Build from a reviewed commit in a full checkout. The command reads Git HEAD,
including the dependency lock, and ignores local files and uncommitted edits.
Run the public checks in [development](development.md) before publishing.
Use the same Python and build tools when comparing artifact hashes.

```sh
python -m pip install 'setuptools>=77.0.3' wheel build
python scripts/build_release.py ../release
cd ../release
shasum -a 256 -c SHA256SUMS
python -m venv ../installed
../installed/bin/python -m pip install ./memini_workbench-*.whl
../installed/bin/memini demo
mkdir ../runtime
tar -xzf memini-runtime-*.tar.gz -C ../runtime
cd ../runtime
deno cache --frozen --lock=deno.lock mcp/mod.ts
python deploy/supabase/stage.py ../edge
```

Choose new directories. Python 3.11+ is required. Install Deno 2 with v5
lockfile support to prepare the MCP gateway. The demo uses a temporary
fixture. Staging prepares files locally and starts no services.

Keep the version, full commit ID and artifact digests from `release.json` in
your installation. Compare them with your separately reviewed lock before
installing. The checksums shipped next to a download only detect changes
relative to that list. Pin transitive Python dependencies separately for
your OS and enabled extras. Use a new environment on every upgrade.
A build from the same unreleased version can still have a different commit.
Never select a candidate by wheel filename alone.

The source archive, runtime and manifest carry the same
`config/capabilities.json` map (the manifest uses the `capabilities` field).
Version 1 of `local_git_links`, `dreamer_profile` and `claude_json_fence`
means those options are available. An absent key means the installation
must keep its old adapter or stop before switching. Inspect capabilities
from the pinned revision before applying patches. None enable a feature.

With `bundled_collectors=1`, a build produces one `memini_workbench` wheel and its Python source distribution (`.tar.gz`). The [Mail adapter](mail.md) requires a separate binding for live access. Only the wheel and Python source distribution belong on PyPI. The `memini-runtime` gateway archive, `release.json` and `SHA256SUMS` stay with the deployment artifacts.

The flags `guided_init=1`, `local_doctor=1` and `file_collectors=1` identify the additional commands. Check the per-instance catalog separately for installed readers.

A capability of `standalone_setup=1` identifies the installed local and hybrid setup commands. The core wheel includes the Python worker, CLI, UI assets, schema, shared gateway modules and the files required to stage Supabase. [Local instances](standalone.md) can launch stdio without the separate runtime archive. The matching
runtime contains the gateway, local deployment templates, Edge staging
utility, migrations and identical schema for Compose. Apply the relevant
[deployment instructions](deployment.md) separately. Keep configuration,
credentials, agent preferences, models, persistent stores and scheduled jobs
outside the release directory. Stop writers during a switch and keep the
previous environment and configuration. Changing code does not revert
writes or database migrations.

## Publish the Python package

[Trusted Publishing](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/) ties uploads to GitHub Actions. Configure the GitHub environment `pypi` with release tag protection and review before the first upload. Register a pending GitHub publisher on PyPI for the first release.

| Setting | Value |
| --- | --- |
| PyPI project | `memini-workbench` |
| Owner | `cattanisimone` |
| Repository | `memini` |
| Workflow filename | `release-check.yml` |
| Environment | `pypi` |

A pending publisher does not reserve the project name. After the first upload, check the publisher in the project's settings. No long-lived PyPI token is required.

1. Review the change, run the checks above and merge the approved commit. Tag the exact reviewed revision on main with `v` followed by the version in `pyproject.toml`. Verify the tag remotely.
2. Run the workflow manually on the tag without the publish option first. Check the version, hashes, installed CLI, source build and test results. A pull request, push or tag alone cannot upload to PyPI.
3. Only after release approval, run the same workflow on the same tag with the publish option. For example, to publish 0.6.1 use `gh workflow run release-check.yml --ref v0.6.1 -f publish=true`. The verification job builds and tests both files again. A separate job receives only the checked wheel and Python source archive and uses the environment's publishing identity.
4. Verify the two filenames and SHA-256 digests on PyPI against the publishing run. In a clean environment run `uvx --from 'memini-workbench==0.6.1' memini demo`. Keep the old tag and installation available. Use a new version for any replacement.


## Skill worker capability

The optional [skill extractor](skill-extractor.md) uses the paired comparison described by
[Agent Skills](https://agentskills.io/skill-creation/evaluating-skills) and the trigger tests
described by [OpenAI](https://developers.openai.com/blog/eval-skills). This design adds no
model calls until enabled. Keep the timer and any publishing credentials outside the package.
