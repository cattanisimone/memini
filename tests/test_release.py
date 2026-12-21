"""Exercise the release command from a clean Git snapshot with no deployment."""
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


def test_matching_core_and_optional_mail_versions():
    core = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    mail = tomllib.loads((ROOT / "packages/mail/pyproject.toml").read_text())["project"]
    assert mail["version"] == core["version"]
    caps = json.loads((ROOT / "config/capabilities.json").read_text())
    assert caps["worker_interpreter"] == 1
    assert caps["collector_writer"] == caps["idea_profiles"] == caps["capture_exclusions"] == caps["local_components"] == 1
    assert caps["encrypted_backup"] == caps["export_policy"] == 1
    assert caps["guided_init"] == caps["local_doctor"] == caps["file_collectors"] == 1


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
    plugin, = out.glob("memini_collector_mail-*.whl")
    with zipfile.ZipFile(plugin) as z:
        assert "memini_collector_mail/__init__.py" in z.namelist()
        assert not any(n.startswith(("secondbrain/", "tests/")) for n in z.namelist())
    wheel, = out.glob("memini_workbench-*.whl")
    runtime, = out.glob("memini-runtime-*.tar.gz")
    with zipfile.ZipFile(wheel) as z:
        schema = z.read("secondbrain/sql/schema.sql")
        assert z.read("secondbrain/ui/index.html") and z.read("secondbrain/dreamer.py")
        assert not any("collector_mail" in name for name in z.namelist())
        assert z.read("secondbrain/mcp/standalone.mjs")
        assert all(z.read(f"secondbrain/{mod}.py") for mod in ("collectors", "diagnostics", "onboarding", "backup", "export_policy"))
        assert z.read("secondbrain/deploy/supabase/functions/memini-mcp/index.ts")
        assert z.read("secondbrain/config/jobs.example.json")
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
