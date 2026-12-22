"""Bounded, in-process exploration of the already filtered Dreamer snapshot."""
from __future__ import annotations

from collections import Counter, defaultdict
from functools import cached_property
import json
import os

from .dreamer_entities import is_owner
from .dreamer_inputs import normalized_words, page_rows
from .dreamer_policy import KEY, page_id, page_relations
from .dreamer_publish import DEFINITION, ProposalRejected
from .wiki_index import resolved_links

MAX_HOPS = 2
MAX_FETCHES = 2
MAX_BYTES = 24_000
MAX_HITS = 8

GUIDANCE = """
Wiki exploration is optional. When an update could change an earlier conclusion,
check incoming required_by links via wiki_neighbors. The initial IDs in
has_dependents have unseen dependents. Revisit affected decisions when
a premise changes. Follow a useful parent to find sibling notes.
If a relevant page may be missing, search with distinctive terms. Skip lookups
when the supplied evidence suffices. Return actions=[] and wiki_lookups with
one or two requests, sharing the project and document budget. Examples:
{"tool":"wiki_neighbors","id":"visible-id"}
{"tool":"wiki_neighbors","id":"visible-id","direction":"in"}
{"tool":"wiki_search","id":"initial-id","query":"calibration rule"}
{"tool":"wiki_fetch","id":"matched-id"}
Use an initial page ID to scope search to its context. Neighbors follow one
hop (direction in, out or both) from an initial ID or a match up to two hops.
The relation type refers to the original direction. Matches are navigation
hints only. Fetch only IDs from previous matches missing from wiki_pages.
Fetched pages join wiki_pages. Check editable, cited content and exceptions
before editing or linking. Never use titles or proximity as proof. Results
are partial. If a page is unavailable or the budget is spent, finish with
supported actions only. Never mix lookups and edits or repeat a request.
"""


def invalid():
    raise ProposalRejected("invalid_wiki_lookup", "Use a visible seed or a previous match within the Wiki budget")


def eligible(path, meta):
    return (not path.endswith("/index.md") and meta.get("type") not in ("index", "profile")
            and not is_owner(path, meta) and not meta.get("reflection_topic") and not meta.get("reflection_stamp"))


def size(value):
    return len(json.dumps(value, ensure_ascii=False, default=str).encode())


class WikiLookups:
    def __init__(self, pages, payload, wiki, body_limit):
        self.pages = pages
        self.wiki = wiki
        self.sha = payload["wiki_commit"]
        self.limit = body_limit
        self.results = []
        self.rows = []
        self.sources = {}
        self.remaining = MAX_BYTES
        self.seen = set()
        self.depth = {row["id"]: 0 for row in payload["wiki_pages"]
                      if eligible(row["path"], pages[row["path"]][0])}
        self.enabled = bool(self.depth) and os.getenv("BRAIN_DREAM_GRAPH", "1") == "1"

    @cached_property
    def paths(self):
        # A duplicated ID must never let a lookup jump into another context.
        counts = Counter(page_id(p, m) for p, (m, _) in self.pages.items())
        return {pid: p for p, (m, _) in self.pages.items()
                if eligible(p, m) and counts[pid := page_id(p, m)] == 1
                and len(pid) <= 160 and KEY.fullmatch(pid)
                and isinstance(m.get("context", "general"), str) and m.get("context", "general")}

    def scope(self, pid):
        return self.pages[self.paths[pid]][0].get("context", "general")

    @cached_property
    def has_dependents(self):
        # Hint at reverse edges without parsing Markdown or sending any hidden titles.
        seeds = {pid: pid for pid, depth in self.depth.items() if not depth and pid in self.paths}
        seeds.update({self.paths[k]: k for k in tuple(seeds)})
        affected = set()
        for other, path in self.paths.items():
            if other in self.depth:
                continue
            for ref in self.pages[path][0].get("depends_on", []):
                if ref in seeds and self.scope(other) == self.scope(seeds[ref]):
                    affected.add(seeds[ref])
        return sorted(affected)

    @cached_property
    def edges(self):
        # Dependencies precede typed navigation, then ordinary Markdown links.
        paths = {p: k for k, p in self.paths.items()}
        graph = defaultdict(dict)

        def connect(target, kind, relation=None):
            if target == pid or target not in self.paths or self.scope(pid) != self.scope(target):
                return
            outgoing, incoming = (("depends_on", "required_by") if kind == "dependency"
                                  else ("links_to", "linked_from"))
            for a, b, direction, reason in ((pid, target, "out", outgoing), (target, pid, "in", incoming)):
                edge = {"direction": direction, "reason": reason}
                if relation:
                    edge["relation"] = relation
                graph[a].setdefault((b, direction), edge)

        for pid, path in self.paths.items():
            meta, body = self.pages[path]
            for ref in meta.get("depends_on", []):
                connect(paths.get(ref, ref), "dependency")
            for ref, relation in page_relations(meta).items():
                connect(ref, "link", relation)
            for link in resolved_links(path, body):
                connect(paths.get(link), "link")
        return graph

    def neighbors(self, pid, direction):
        if direction not in ("in", "out", "both") or self.depth[pid] >= MAX_HOPS:
            invalid()

        def priority(item):
            (other, side), edge = item
            rank = ("required_by", "depends_on", "linked_from", "links_to").index(edge["reason"])
            return other in self.depth, rank, "relation" not in edge, other, side

        for (other, side), edge in sorted(self.edges[pid].items(), key=priority):
            if direction in ("both", side):
                yield other, edge

    def search(self, pid, query):
        if self.depth[pid] or not isinstance(query, str) or len(query) > 160:
            invalid()
        words = set(normalized_words(query))
        if not 1 <= len(words) <= 12:
            invalid()
        matches = []
        for other, path in self.paths.items():
            if other == pid or self.scope(other) != self.scope(pid):
                continue
            meta, body = self.pages[path]
            title = set(normalized_words(str(meta.get("title", ""))))
            terms = title | set(normalized_words(DEFINITION.sub("", body[:4000])))
            if words <= terms:
                matches.append((-len(words & title), other in self.depth, other))
        for _, _, other in sorted(matches):
            yield other, {"reason": "lexical"}

    def fetch(self, pid, sources):
        if self.depth[pid] == 0 or len(self.rows) >= MAX_FETCHES or any(r["id"] == pid for r in self.rows):
            invalid()
        rows, _, new = page_rows([self.paths[pid]], self.pages, self.sha, self.wiki, self.limit,
                                 blocked=True, history=False)
        row, = rows
        cost = size(row)
        if not row["editable"] or cost > self.remaining:
            return {"status": "oversize"}
        if (any(k in known and known[k] != v for known in (sources, self.sources) for k, v in new.items())
                or new[row["source_key"]].get("wiki_page_id") != pid):
            return {"status": "source_conflict"}
        self.rows.append(row)
        self.sources.update(new)
        self.remaining -= cost
        return {"status": "loaded"}

    def lookup(self, requests, sources):
        # Discoveries become usable only on a subsequent model turn.
        depths = dict(self.depth)
        for request in requests:
            if not isinstance(request, dict):
                invalid()
            tool, pid = request.get("tool"), request.get("id")
            if not isinstance(pid, str) or pid not in self.depth or pid not in self.paths:
                invalid()
            if tool == "wiki_fetch" and set(request) == {"tool", "id"}:
                result = self.fetch(pid, sources)
            else:
                if tool == "wiki_neighbors" and request.keys() <= {"tool", "id", "direction"}:
                    items = self.neighbors(pid, request.get("direction", "both"))
                elif tool == "wiki_search" and set(request) == {"tool", "id", "query"}:
                    items = self.search(pid, request["query"])
                else:
                    invalid()
                hits = []
                for other, edge in items:
                    title = str(self.pages[self.paths[other]][0].get("title") or "")[:160]
                    hits.append({"id": other, "title": title, **edge})
                    depths[other] = min(depths.get(other, MAX_HOPS), self.depth[pid] + 1)
                    if len(hits) == MAX_HITS:
                        break
                result = {"matches": hits}
            signature = json.dumps(request, sort_keys=True)
            if signature in self.seen:
                invalid()
            self.seen.add(signature)
            self.results.append({**request, **result})
        self.depth = depths

    def access(self):
        return {"results": list(self.results), "has_dependents": self.has_dependents,
                "remaining_pages": MAX_FETCHES - len(self.rows),
                "remaining_bytes": self.remaining}
