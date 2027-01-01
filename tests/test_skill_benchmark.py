import json
from pathlib import Path

import pytest

from benchmarks.skills.fixture import reply
from benchmarks.skills.grader import grade
from benchmarks.skills.prepare import CASES, prepare


def test_synthetic_pairs_and_writes(tmp_path):
    prepare(Path(__file__).resolve().parents[1] / "skills", tmp_path / "cases")
    for name in CASES:
        root = tmp_path / "cases" / name
        entries = json.loads((root / "evals/evals.json").read_text())["evals"]
        assert [row["expected_skill"] for row in entries] == [name, None]
        assert grade(entries[1]["id"], ["connected"])["custom_metrics"]["tool_sequence_ok"]
        assert grade(entries[1]["id"], ["connected", "capture"])["custom_metrics"]["unexpected_write"]
    with pytest.raises(ValueError):
        grade("draft", [])
    events = []
    reply("initialize", {"protocolVersion": "2025-06-18"}, events.append)

    def invoke(name, **args):
        return reply("tools/call", {"name": name, "arguments": args}, events.append)

    result = invoke("search", query="Faro")["structuredContent"]["results"][0]
    assert "accuracy" in invoke("fetch", id=result["id"])["structuredContent"]["text"]
    assert grade("recall", events)["custom_metrics"]["tool_sequence_ok"]
    events[:] = ["connected"]
    invoke("ideas_list")
    assert grade("list-ideas", events)["custom_metrics"]["tool_sequence_ok"]
    events[:] = ["connected"]
    for count in (1, 2):
        invoke("capture", kind="note", payload="Inspect buoy 7", key="buoy")
        metrics = grade("save-note", events)["custom_metrics"]
        assert metrics["tool_sequence_ok"] == (count == 1)
        assert metrics["unexpected_write"] == (count == 2)
