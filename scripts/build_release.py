"""Build the installed worker and matching gateway from a single Git revision."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "src/secondbrain/sql/schema.sql"
RUNTIME = (
    "LICENSE", "deno.lock", "requirements-control-ui.txt", "config/jobs.example.json", "config/capabilities.json", SCHEMA,
    "mcp/standalone.mjs", "mcp/mod.ts", "mcp/github.mjs", "mcp/handler.mjs", "mcp/ideas.mjs", "mcp/projects.mjs",
    "mcp/retrieval.mjs", "mcp/search-shadow.mjs", "mcp/service.mjs", "mcp/util.mjs",
    "deploy/local/README.md", "deploy/local/manage.py", "deploy/local/check.py",
    "deploy/local/compose.yaml", "deploy/local/database.sql", "deploy/local/serve.ts",
    "deploy/local/tunnel.example.yml", "deploy/supabase/stage.py", "deploy/supabase/config.toml",
    "deploy/supabase/functions/memini-mcp/index.ts", "deploy/supabase/functions/memini-mcp/native.ts",
    "deploy/supabase/functions/memini-e5/index.ts", "deploy/supabase/functions/memini-e5/encoder.mjs",
)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(revision, source):
    paths = [*RUNTIME, "pyproject.toml", "MANIFEST.in", "src/secondbrain", "deploy/supabase/migrations",
             "packages/mail/pyproject.toml", "packages/mail/LICENSE", "packages/mail/src"]
    with tarfile.open(fileobj=io.BytesIO(git("archive", revision, "--", *paths))) as archive:
        for member in archive:
            if member.isdir():
                continue
            path = Path(member.name)
            if not member.isfile() or path.is_absolute() or ".." in path.parts:
                raise ValueError(f"Unexpected release entry {member.name}")
            dest = source / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(archive.extractfile(member).read())


def build_wheel(source, output, epoch):
    subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--wheel", "--outdir", output],
                   cwd=source, env={**os.environ, "SOURCE_DATE_EPOCH": str(epoch)}, check=True)


def runtime(source, destination, epoch):
    migrations = (source / "deploy/supabase/migrations").glob("*.sql")
    paths = sorted([*RUNTIME, *(str(p.relative_to(source)) for p in migrations)])
    with destination.open("wb") as target, gzip.GzipFile(filename="", fileobj=target, mode="wb", mtime=epoch) as gz:
        with tarfile.open(mode="w", fileobj=gz) as archive:
            for name in paths:
                data = (source / name).read_bytes()
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mtime = epoch
                info.mode = 0o644
                archive.addfile(info, io.BytesIO(data))


def build(output):
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError("Choose a new release directory")
    revision = git("rev-parse", "HEAD").decode().strip()
    epoch = int(git("show", "-s", "--format=%ct", revision))
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        source, stage = Path(tmp) / "sources", Path(tmp) / "release"
        stage.mkdir()
        snapshot(revision, source)
        project = tomllib.loads((source / "pyproject.toml").read_text())["project"]
        version = project["version"]
        build_wheel(source, stage, epoch)
        build_wheel(source / "packages/mail", stage, epoch)
        wheel, = stage.glob("memini_workbench-*.whl")
        schema = (source / SCHEMA).read_bytes()
        with zipfile.ZipFile(wheel) as z:
            if z.read("secondbrain/sql/schema.sql") != schema:
                raise ValueError("Worker schema differs from runtime")
        runtime(source, stage / f"memini-runtime-{version}.tar.gz", epoch)
        data = {"format": 1, "revision": revision, "version": version,
                "capabilities": json.loads((source / "config/capabilities.json").read_bytes()),
                "requires_python": project["requires-python"], "schema_sha256": sha(schema),
                "artifacts": {p.name: sha(p.read_bytes()) for p in stage.iterdir()}}
        manifest = stage / "release.json"
        manifest.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        checks = {**data["artifacts"], manifest.name: sha(manifest.read_bytes())}
        (stage / "SHA256SUMS").write_text("".join(f"{h}  {n}\n" for n, h in sorted(checks.items())))
        stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)
