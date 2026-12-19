"""Measure grouped review coverage and wrong links on a synthetic, multi-context Wiki."""

import json
from contextlib import redirect_stdout
from io import StringIO

from secondbrain.dreamer_entity_backfill import run
from secondbrain.dreamer_policy import markdown, render
from test_dreamer import MemoryGit


def exercise():
    files, expected = {}, {}
    for scope in ("work", "personal"):
        for i in range(3):
            slug = f"aurora-{i}"
            hub = f"{scope}-{slug}"
            for j in range(171):
                stem = slug if not j else f"task-{i}-{j}"
                path = f"wiki/projects/{scope}/{stem}.md"
                pid = hub if not j else f"{scope}-{stem}"
                key = "source-" + pid
                meta = dict(
                    id=pid,
                    type="project",
                    title=stem,
                    context=scope,
                    classification={"project": [slug]},
                    sources=[dict(id=key, resource="urn:example:" + pid, evidence_id=pid)],
                )
                files[path] = render(meta, f"Radio rollout {i} stage {j} [^{key}]")
                expected[path] = hub if j else None
    reviewed = set()

    def proposed(payload):
        assert payload["focus"] == "project" and not payload["episodes"]
        rows = payload["wiki_pages"]
        assert len(rows) <= 48 and len({row["context"] for row in rows}) == 1
        reviewed.update(r["path"] for r in rows)
        actions = []
        for hub in rows:
            if hub["title"].startswith("aurora-"):
                actions.append(
                    dict(
                        op="group",
                        overview=hub["key"],
                        members=[r["key"] for r in rows if r["key"] != hub["key"]],
                    )
                )
        return {"actions": actions}

    wiki = MemoryGit(files)
    with redirect_stdout(StringIO()):
        result = run(MemoryGit(), wiki, model=proposed, dry_run=False)
    correct = wrong = 0
    for path, target in expected.items():
        meta, body = markdown(wiki.read(path, wiki.head()))
        assert body == markdown(files[path])[1]
        links = meta.get("semantic_links", {})
        correct += bool(target and links == {target: "part_of"})
        wrong += bool(links and (not target or links != {target: "part_of"}))
    assert correct == 1020 and wrong == 0 and set(files) == reviewed
    return dict(pages=len(reviewed), overview_count=6, linked=correct, wrong=wrong, batches=result["batches"])


if __name__ == "__main__":
    print(json.dumps(exercise()))
