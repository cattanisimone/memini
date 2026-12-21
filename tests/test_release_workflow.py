"""Publishing requires manual selection of a reviewed tag and a separate identity."""
import os
from pathlib import Path
import subprocess

import yaml


ROOT = Path(__file__).resolve().parents[1]


def workflow():
    # Keep GitHub's "on" key and default values as written.
    return yaml.load((ROOT / ".github/workflows/release-check.yml").read_text(), Loader=yaml.BaseLoader)


def test_publisher_is_opt_in_and_receives_only_the_two_python_distributions():
    spec = workflow()
    assert spec["on"]["workflow_dispatch"]["inputs"]["publish"]["default"] == "false"
    assert spec["permissions"] == {"contents": "read"}
    build, publish = spec["jobs"]["verify"], spec["jobs"]["publish"]
    assert "permissions" not in build
    assert publish["needs"] == "verify"
    assert publish["environment"] == "pypi"
    assert publish["permissions"] == {"id-token": "write"}
    assert "github.event_name == 'workflow_dispatch'" in publish["if"]
    assert "inputs.publish" in publish["if"] and "github.ref_type == 'tag'" in publish["if"]
    download, upload = publish["steps"]
    assert download["uses"].startswith("actions/download-artifact@")
    assert upload["uses"].startswith("pypa/gh-action-pypi-publish@")
    transfer, = [s for s in build["steps"] if s.get("uses", "").startswith("actions/upload-artifact@")]
    assert transfer["with"]["name"] == download["with"]["name"]
    assert transfer["with"]["path"].splitlines() == [
        "${{ runner.temp }}/artifacts/memini_workbench-*.whl",
        "${{ runner.temp }}/artifacts/memini_workbench-*.tar.gz",
    ]


def test_tag_guard_rejects_branches_other_versions_and_unmerged_commits(tmp_path):
    steps = workflow()["jobs"]["verify"]["steps"]
    guard, = [s for s in steps if s.get("id") == "release_tag"]
    assert guard["if"] == "github.event_name == 'workflow_dispatch' && inputs.publish"
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.2.3"\n')

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "--quiet")
    def commit():
        git("-c", "user.name=Station", "-c", "user.email=station@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm", "example")
        return git("rev-parse", "HEAD")

    def allowed(ref, sha):
        env = {**os.environ, "GITHUB_REF": ref, "GITHUB_SHA": sha}
        return subprocess.run(["bash", "-e", "-c", guard["run"]], env=env, cwd=tmp_path).returncode == 0

    reviewed = commit()
    git("update-ref", "refs/remotes/origin/main", reviewed)
    assert allowed("refs/tags/v1.2.3", reviewed)
    assert not allowed("refs/heads/v1.2.3", reviewed)
    assert not allowed("refs/tags/v1.2.4", reviewed)
    assert not allowed("refs/tags/v1.2.3", commit())
