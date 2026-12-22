"""The Control room may accelerate YAML scanning without granting new read access."""
from unittest.mock import patch

import pytest
import yaml

from secondbrain.control_graph import build_graph
from secondbrain.dreamer_policy import load_metadata, markdown
from secondbrain.wiki_index import parse_page


def snapshot():
    wiki = {
        "wiki/base.md": b"---\nid: base\ntitle: Base\ncontext: work\n---\n# Base\nA cited procedure.\n",
        "wiki/leaf.md": (
            "\ufeff---\r\nid: leaf\r\ntitle: 'Caffè'\r\ncontext: work\r\n"
            "depends_on: [base]\r\nclassification: {domain: [field]}\r\n"
            "semantic_links: {base: related_to}\r\nnotes: |\r\n  a\r\n  b\r\n---\r\n\r\n"
            "[Base](base.md)\r\n"
        ).encode(),
        "wiki/hidden.md": b"---\nid: private\nsources: [{id: src-hidden, evidence_id: withdrawn}]\n---\nHidden",
        "wiki/child.md": b"---\nid: child\ndepends_on: [private]\n---\nChild",
        ".brain/forget.json": b'{"version":1,"entries":[{"id":"f","evidence_ids":["withdrawn"]}]}',
    }
    hashes = {}
    graph = build_graph("example/wiki", "example/raw", "a" * 40, wiki, wiki.__getitem__, layout_hashes=hashes)
    return graph, hashes


def test_native_graph_matches_portable_visibility_links_and_passage_hashes(monkeypatch):
    actual, hashes = snapshot()
    assert {node["pid"] for node in actual["nodes"]} == {"base", "leaf"}
    assert set(hashes) == {"wiki/base.md", "wiki/leaf.md"}
    assert any(edge[2] == "depends_on" for edge in actual["edges"])
    monkeypatch.delattr(yaml, "CSafeLoader", raising=False)
    assert snapshot() == (actual, hashes)


def test_native_loader_is_opt_in_and_worker_keeps_python_reader(monkeypatch):
    class RejectNative(yaml.SafeLoader):
        def __init__(self, stream):
            raise yaml.YAMLError("test parser limitation")

    monkeypatch.setattr(yaml, "CSafeLoader", RejectNative, raising=False)
    raw = b"---\nid: fixture\n---\n# Title"
    with patch.object(yaml, "safe_load", wraps=yaml.safe_load) as fallback:
        assert load_metadata("value: 42", native=True) == {"value": 42}
        assert fallback.call_count == 1
        monkeypatch.setattr(yaml, "CSafeLoader", None)
        assert markdown(raw)[0]["id"] == parse_page("wiki/f.md", raw)["id"] == "fixture"
        assert fallback.call_count == 3


def test_fast_graph_reader_rejects_object_construction_and_malformed_mappings():
    for value in ("!!python/object:builtins.object {}", "[invalid"):
        with pytest.raises(yaml.YAMLError):
            load_metadata(value, native=True)
    with pytest.raises(ValueError):
        markdown(b"---\n- a\n---\nBody", native=True)
