"""Local Git pins use the same path and revision checks as hosted pins."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


def test_pin_round_trip_in_an_isolated_worker():
    program = """
from secondbrain.control_graph import citation_ref, external_sources
from secondbrain.dreamer import run_once
from secondbrain.dreamer_policy import markdown
from test_dreamer import MemoryGit, capture, derivation

raw = MemoryGit(dict([capture("test", "one", "Replicated weekly")]), "raw")
wiki = MemoryGit()
run_once(raw, wiki, model=derivation)
meta, _ = markdown(wiki.read("wiki/concepts/backup.md", wiki.head()))
src, = meta["sources"]
base = "http://127.0.0.1:8765/git"
url = src["resource"]
assert url.startswith(base + "/example/raw/blob/" + raw.head() + "/")
assert citation_ref(src)[:3] == (raw.repo, raw.head(), src["path"])
assert external_sources(meta, wiki.repo, raw.repo)[0]["url"] == url
for prefix in ["https://github.com", "http://127.0.0.1:8765/git-fake", "http://127.0.0.1:8766/git"]:
    assert citation_ref({"resource": url.replace(base, prefix)}) is None
"""
    tests = Path(__file__).parent.resolve()
    env = dict(os.environ, BRAIN_SOURCE_URL_BASE="http://127.0.0.1:8765/git/",
               PYTHONPATH=os.pathsep.join(map(str, (tests, tests.parent / "src"))))
    subprocess.run([sys.executable, "-c", program], check=True, env=env)


@pytest.mark.parametrize("base", ["https://example.invalid", "http://127.0.0.1:0/git",
                                  "http://127.0.0.1:65536/git", "http://user@127.0.0.1:80/git",
                                  "http://127.0.0.1:80/git?key=x", "http://127.0.0.1:80/git/../etc"])
def test_invalid_base_is_rejected(base):
    from secondbrain.source_urls import source_base
    with pytest.raises(ValueError):
        source_base(base)
