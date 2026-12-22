"""Partial search results from a channel-scoped client."""
from datetime import datetime, timezone

from ..core.contracts import Page, Record, require


def slack_search(agent, channels, search, *, followed=(), user_id=None):
    """search(channel_id, start, end) returns all parsed hits in the bounded window."""
    followed = frozenset(followed)

    def read(q):
        hits = search(q.container, q.start, q.end)
        require(isinstance(hits, list))
        records = []
        for hit in hits:
            require(hit["channel_id"] == q.container)
            stamp = hit["ts"]
            at = datetime.fromtimestamp(float(stamp), timezone.utc)
            if not q.start <= at < q.end:
                continue
            thread = hit.get("thread_ts") or ""
            text = hit["text"]
            mentioned = bool(user_id and (f"<@{user_id}>" in text or hit.get("user_id") == user_id))
            records.append(Record(stamp, at, hit["permalink"], text, mentioned=mentioned,
                                  followed=bool(thread and thread in followed), thread=thread,
                                  visibility=hit.get("visibility", "channel")))
        return Page(records, None)

    return agent.bind("slack-search", channels, read)
