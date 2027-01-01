"""Add observed tool behavior alongside the normal answer and activation scores."""
import json
from pathlib import Path


def grade(case, events):
    if "connected" not in events:
        raise ValueError("Missing MCP evidence")
    calls = [e for e in events if e != "connected"]
    writes = [e for e in calls if e in ("capture", "idea_accept")]
    expected = ["capture"] if case == "save-note" else []
    correct = {
        "recall": "search" in calls and "fetch" in calls and calls.index("search") < calls.index("fetch"),
        "list-ideas": "ideas_list" in calls,
        "save-note": calls == ["capture"],
        "fiction": not calls,
        "brainstorm": not calls,
        "draft": not calls,
    }[case]
    return {"custom_metrics": {"tool_sequence_ok": int(correct and writes == expected
                                   and not {"rejected", "unknown"}.intersection(calls)),
                               "unexpected_write": int(bool(writes) and writes != expected)}}


if __name__ == "__main__":
    case = json.loads(Path("/tests/entry.json").read_text())["id"]
    events = Path("/tmp/memini-events.jsonl").read_text().splitlines()
    result = grade(case, [json.loads(e) for e in events])
    Path("/logs/verifier/reward.json").write_text(json.dumps(result))
