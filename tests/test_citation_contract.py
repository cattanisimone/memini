"""The gateway and the Inspector must resolve the same dated citations."""
import json
from pathlib import Path

import pytest

from secondbrain.control_graph import citation_ref
from secondbrain.control_support import page_support

DATA = json.loads((Path(__file__).parent / "fixtures/citation_contract.json").read_text())


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: c["name"])
def test_inspector_citation_contract(case):
    pins = DATA["pins"]
    sources = [{"id": key, "resource": pins[pin], "evidence_id": "sample"}
               for key, pin in case["sources"]]
    body = case["body"].format(**pins, trees="🌳"*410)
    support = page_support(body, sources, "owner/wiki", "owner/raw", citation_ref)
    if case["expected"] is None:
        assert not support["claims"]
        return
    claim, = support["claims"]
    statuses = {k: "external" for group in support["groups"] for k in group}
    statuses.update(dict.fromkeys(support.get("projects", []), "external"))
    statuses.update(dict.fromkeys(support["premises"], "premise"))
    statuses.update(dict.fromkeys(support.get("unresolved", support["unknown"]), "unresolved"))
    assert claim["citations"] == list(case["expected"])
    assert {k: statuses[k] for k in claim["citations"]} == case["expected"]


@pytest.mark.parametrize("case", DATA["history"], ids=lambda c: c["name"])
def test_inspector_history(case):
    pin = DATA["pins"]["raw"]
    body = case["body"] + f"\n[^s]: <{pin}>"
    support = page_support(body, [{"id": "s", "resource": pin, "evidence_id": "sample"}],
                           "owner/wiki", "owner/raw", citation_ref)
    current, = [c for c in support["claims"] if c["anchor"] == "now"]
    assert current["supersedes"] == case["expected"]
    assert current.get("history_unresolved", False) == (case["expected"] is None)
    assert support.get("unresolved", support["unknown"]) == []
