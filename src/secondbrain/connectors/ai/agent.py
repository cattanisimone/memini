"""Attribute browser exports to the reported speaker and preserve partial coverage."""
from ...extractors.framework import instant
from ..core.contracts import Page, Record, require


def conversations(agent, projects, export):
    """Consume one verified read-only response. A finished export can have partial coverage."""
    def read(q):
        batch = export(q)
        require(batch.get("coverage") == "partial_unverified" and batch.get("complete") is True
                and isinstance(batch.get("items"), list))
        rows = []
        for item in batch["items"]:
            require(item["project"] == q.container)
            rows.append(Record(item["id"], instant(item["at"]), item["reference"],
                               item["text"], origin=item["role"]))
        return Page(rows, batch.get("next"))

    return agent.bind("chatgpt-browser", projects, read)
