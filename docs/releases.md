# Installable releases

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

The optional [Mail module](../packages/mail/README.md) has its own wheel.
Install it only in environments that bind an approved reader. A build creates
both wheels. No optional reader is installed by the core.

A capability of `standalone_setup=1` identifies the installed local and hybrid setup commands. The core wheel includes the Python worker, CLI, UI assets, schema, shared gateway modules and the files required to stage Supabase. [Local instances](standalone.md) can launch stdio without the separate runtime archive. The matching
runtime contains the gateway, local deployment templates, Edge staging
utility, migrations and identical schema for Compose. Apply the relevant
[deployment instructions](deployment.md) separately. Keep configuration,
credentials, agent preferences, models, persistent stores and scheduled jobs
outside the release directory. Stop writers during a switch and keep the
previous environment and configuration. Changing code does not revert
writes or database migrations.

CI checks a build and clean installation. It does not publish artifacts,
change any installation, start a model or migrate a database.
