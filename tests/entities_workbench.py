"""Offline selection benchmark. Supply the desired checkout's src on PYTHONPATH."""

import json
import random
from types import SimpleNamespace

from secondbrain.dreamer_inputs import context_pages
from secondbrain.dreamer_policy import digest


def exercise():
    wiki = SimpleNamespace(repo="example/wiki", history=lambda *a, **k: [])
    cases = {}
    for count in (1, 2, 8, 46):
        mentions = set(random.Random(27).sample(range(604), count))
        pages = {}
        for i in range(604):
            meta = {
                "id": f"note-{i}",
                "title": f"Topic {i:04d}",
                "context": "work",
                "type": "concept",
                "classification": {"domain": ["technology"]},
                "sources": [{"id": f"s-{i}", "resource": f"urn:example:{i}", "evidence_id": f"e{i}"}],
            }
            body = f"Alex Lind leads task {i} [^s-{i}]" if i in mentions else f"Other event {i} [^s-{i}]"
            pages[f"wiki/notes/item-{i:04d}.md"] = meta, body
        state, recent, covered, paired = {}, [], set(), set()
        for _ in range(202):
            rows, _, _ = context_pages(
                pages, "pinned", wiki, state, [], 6, 16000, covered=set().union(*recent[-3:])
            )
            assert len(rows) == 6
            covered.update(r["path"] for r in rows[:3])
            recent.append({digest(r["path"]) for r in rows})
            visible = [r for r in rows if "Alex Lind" in r["body"]]
            if len(visible) > 1:
                paired.update(r["path"] for r in visible)
        assert len(covered) == 604
        cases[str(count)] = len(paired)
    return cases


if __name__ == "__main__":
    print(json.dumps(exercise()))
