"""Exercise the release command from a clean Git snapshot with no deployment."""
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tomllib
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("contents", [None, b"wrong reader"])
def test_release_rejects_missing_or_mismatched_family_modules(tmp_path, contents):
    from scripts.build_release import verify_connectors

    name = "secondbrain/connectors/chat/slack.py"
    reader = tmp_path / "src" / name
    reader.parent.mkdir(parents=True)
    reader.write_bytes(b"fixture")
    with zipfile.ZipFile(tmp_path / "candidate.whl", "w") as archive:
        if contents is not None:
            archive.writestr(name, contents)
    with zipfile.ZipFile(tmp_path / "candidate.whl") as archive:
        with pytest.raises(ValueError, match="slack.py"):
            verify_connectors(tmp_path, archive)


def test_single_distribution_with_bundled_readers():
    core = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert core["name"] == "memini-workbench"
    assert not (ROOT / "packages/mail/pyproject.toml").exists()
    caps = json.loads((ROOT / "config/capabilities.json").read_text())
    assert caps["dreamer_graph"] == caps["dreamer_project_providers"] == 1
    assert caps["source_connectors"] == 1
    assert caps["worker_interpreter"] == caps["bundled_collectors"] == 1
    assert caps["collector_writer"] == caps["idea_profiles"] == caps["capture_exclusions"] == caps["local_components"] == 1
    assert caps["encrypted_backup"] == caps["export_policy"] == 1
    assert caps["guided_init"] == caps["local_doctor"] == caps["file_collectors"] == 1


def test_local_map_dependency_matches_the_runtime_on_each_python():
    from packaging.requirements import Requirement

    extras = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["optional-dependencies"]
    runtime = (ROOT / "requirements-control-ui.txt").read_text().splitlines()
    for version in ("3.11", "3.12", "3.13", "3.14", "3.15"):
        for sources in (runtime, extras["local"], extras["test"]):
            pins = [Requirement(s) for s in sources if s.startswith("shapely")]
            chosen, = [str(dep.specifier) for dep in pins
                       if not dep.marker or dep.marker.evaluate({"python_version": version})]
            assert chosen == ("==2.2.0" if version == "3.15" else "==2.1.2")


def test_release_is_pinned_repeatable_and_installable(tmp_path):
    pytest.importorskip("build")
    if not (ROOT / ".git").exists():
        pytest.skip("release requires a checkout")
    script = ROOT / "scripts/build_release.py"
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    out = tmp_path / "output"
    command = [sys.executable, str(script)]
    subprocess.run([*command, out], cwd=tmp_path, check=True)
    data = json.loads((out / "release.json").read_text())
    assert data["revision"] == revision and data["format"] == 1
    assert data["capabilities"]["local_git_links"] == 1
    assert data["capabilities"]["dreamer_profile"] == 1
    assert data["capabilities"]["claude_json_fence"] == 1
    assert data["artifacts"] == {p.name: digest(p) for p in out.iterdir()
                                 if p.name not in {"SHA256SUMS", "release.json"}}
    checks = (out / "SHA256SUMS").read_text().splitlines()
    assert sorted(checks) == sorted(f"{digest(p)}  {p.name}" for p in out.iterdir() if p.name != "SHA256SUMS")
    assert data["capabilities"]["bundled_collectors"] == 1
    version = data["version"]
    wheel, = out.glob("*.whl")
    assert wheel.name == f"memini_workbench-{version}-py3-none-any.whl"
    sdist = out / f"memini_workbench-{version}.tar.gz"
    runtime = out / f"memini-runtime-{version}.tar.gz"
    assert set(data["artifacts"]) == {wheel.name, sdist.name, runtime.name}
    with tarfile.open(sdist) as src:
        prefix = f"memini_workbench-{version}"
        assert all((m.isdir() or m.isfile()) and Path(m.name).parts[0] == prefix
                   and ".." not in Path(m.name).parts for m in src)
        assert all(src.extractfile(f"{prefix}/{name}").read() for name in (
            "PKG-INFO", "pyproject.toml", "LICENSE", "src/memini_collector_mail/__init__.py",
            "src/secondbrain/collectors.py", "config/capabilities.json", "mcp/mod.ts"))
        assert not any(".env" in name or "packages/mail/" in name for name in src.getnames())
    with zipfile.ZipFile(wheel) as z:
        schema = z.read("secondbrain/sql/schema.sql")
        assert z.read("secondbrain/ui/index.html") and z.read("secondbrain/dreamer.py")
        assert z.read("memini_collector_mail/__init__.py")
        meta = BytesParser().parsebytes(z.read(f"memini_workbench-{version}.dist-info/METADATA"))
        assert meta["Name"] == "memini-workbench" and meta["Version"] == version
        assert meta["Description-Content-Type"] == "text/markdown" and meta.get_payload()
        assert not any("memini-collector-mail" in dep for dep in meta.get_all("Requires-Dist", []))
        assert z.read("secondbrain/ui/favicon.svg") and z.read("secondbrain/ui/wiki-atlas.js")
        assert z.read("secondbrain/mcp/standalone.mjs")
        assert all(z.read(f"secondbrain/{mod}.py") for mod in (
            "dreamer_graph", "collectors", "diagnostics", "onboarding", "backup", "export_policy",
            "project_reader", "project_commands", "project_providers", "project_mcp"))
        assert z.read("secondbrain/deploy/supabase/functions/memini-mcp/index.ts")
        assert z.read("secondbrain/config/jobs.example.json")
        for module in ("source_catalog", "sources", "source_github", "source_google", "source_agents"):
            assert z.read(f"secondbrain/extractors/{module}.py")
        for module in ("catalog", "core/collection", "providers/google", "providers/microsoft",
                       "ai/agent", "calendar/google", "chat/slack", "mail/gmail", "meetings/agent",
                       "projects/github_gh", "files/imports"):
            assert z.read(f"secondbrain/connectors/{module}.py")
    with tarfile.open(runtime) as bundle:
        assert all(m.isfile() and not m.name.startswith("/") and ".." not in Path(m.name).parts
                   for m in bundle.getmembers())
        assert bundle.extractfile("src/secondbrain/sql/schema.sql").read() == schema
        assert {"mcp/mod.ts", "mcp/handler.mjs", "deno.lock", "deploy/local/serve.ts",
                "deploy/supabase/stage.py", "config/jobs.example.json"} <= set(bundle.getnames())
        assert not any("test." in p or ".env" in p or "node_modules" in p for p in bundle.getnames())
    assert data["schema_sha256"] == hashlib.sha256(schema).hexdigest()
    assert subprocess.run([*command, out], cwd=tmp_path).returncode != 0
    again = tmp_path / "again"
    subprocess.run([*command, again], cwd=tmp_path, check=True)
    assert (again / "SHA256SUMS").read_text().splitlines() == checks
