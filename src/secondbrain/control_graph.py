"""Read the current, policy-filtered wiki graph without exposing source bodies."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections import Counter
from datetime import datetime, timezone
from io import BytesIO
from urllib.parse import quote, unquote, urlsplit

from .source_urls import SOURCE_URL_BASE
from .atlas_clusters import link_communities
from .control_support import page_support
from .dreamer_policy import (REDIRECTS, markdown, page_id, references, page_classification,
                             checked_classification, classification_digest, classification_owner_managed)
from .dreamer_entities import aliases
from .dreamer_publish import FACT_PREFIX, manual_body, resolve_redirect
from .gitstore import oid, valid_path
from .raw_layout import raw_path_aliases
from .wiki_index import Forget, LEDGER_PATH, chunks, parse_page, visible_pages

REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")
TYPES = {"concept", "project", "person", "decision", "playbook", "reference", "index", "todo", "event"}


def node_id(value):
    return hashlib.sha256(value.encode()).hexdigest()[:32]


def citation_ref(src):
    if not isinstance(src, dict) or not isinstance(src.get("resource"), str):
        return None
    try:
        url = urlsplit(src["resource"])
    except ValueError:
        return None
    base = urlsplit(SOURCE_URL_BASE)
    prefix = base.path + "/"
    if (url.scheme, url.netloc) != (base.scheme, base.netloc) or url.query or not url.path.startswith(prefix):
        return None
    parts = url.path[len(prefix):].strip("/").split("/", 4)
    if len(parts) != 5 or parts[2] != "blob":
        return None
    owner, repo, _, sha, encoded_path = parts
    slug = f"{owner}/{repo}"
    if not REPO.fullmatch(slug):
        return None
    try:
        path = valid_path(unquote(encoded_path))
        oid(sha)
    except ValueError:
        return None
    anchor = url.fragment
    if not re.fullmatch(r"(?:L[1-9]\d*(?:-L[1-9]\d*)?)?", anchor):
        return None
    return slug, sha, path, anchor


def source_kind(path):
    aliases = raw_path_aliases(path)
    for family in ("chatgpt", "claude", "supermemory"):
        if any(alias.startswith(f"extractors/{family}/") for alias in aliases):
            return family
    if path.startswith("mcp/"):
        return "mcp"
    return "other"


def external_sources(meta, repo, raw_repo):
    """Only pins in this visible Wiki revision, with no external reads."""
    sources = meta.get("sources") or []
    result = []
    seen = {}
    for source in sources if isinstance(sources, list) else [sources]:
        pin = citation_ref(source)
        if not pin:
            continue
        key = str(source.get("id", ""))
        if pin in seen:
            if key not in seen[pin]["keys"]:
                seen[pin]["keys"].append(key)
            continue
        slug, sha, path, anchor = pin
        if slug == repo:
            continue
        if slug == raw_repo:
            family = source_kind(path)
        elif str(source.get("id", "")).startswith("project-"):
            family = "project"
        else:
            continue
        url = f"{SOURCE_URL_BASE}/{slug}/blob/{sha}/{quote(path)}"
        result.append({"id": key, "keys": [key], "family": family, "repo": slug,
                       "path": path, "rev": sha, "anchor": anchor,
                       "url": url + ("#" + anchor if anchor else "")})
        seen[pin] = result[-1]
    return result


def build_graph(repo, raw_repo, revision, files, read, changes=None, *, layout_hashes=None):
    changes = changes or {}
    ledger = Forget.parse(read(LEDGER_PATH) if LEDGER_PATH in files else None)
    redirects = json.loads(read(REDIRECTS))["paths"] if REDIRECTS in files else {}
    pages, metadata, bodies = {}, {}, {}
    for path in sorted(files):
        if not path.startswith("wiki/") or not path.endswith(".md"):
            continue
        content = read(path)
        # Keep the original display body and the normalized indexing body distinct.
        meta, body = markdown(content, native=True)
        page = parse_page(path, content, native=True)
        if 'sources' in meta and not isinstance(meta['sources'], list):
            meta['sources'] = [meta['sources']]
        page["id"] = page_id(path, meta)
        page["sources"] = sorted(set(page["sources"]) | references(meta))
        # Legacy pins may omit the separate path field. Resolve it for
        # withdrawal checks before selecting visible pages and their dependants.
        for source in meta.get("sources") or ():
            pin = citation_ref(source)
            if pin and pin[0] == raw_repo:
                page["sources"].extend(raw_path_aliases(pin[2]))
        pages[path], metadata[path], bodies[path] = page, meta, body
    visible = visible_pages(pages, ledger)
    if layout_hashes is not None:
        # Match the Indexer's exact passage keys only after applying withdrawals.
        # Keep these keys off the nodes returned by the graph API.
        for chunk in chunks(visible):
            if not chunk.path.endswith("/index.md"):
                layout_hashes.setdefault(chunk.path, set()).add(chunk.content_hash)
    path_by_id = {page["id"]: path for path, page in visible.items()}
    active_paths = {path: node_id("page:" + page["id"]) for path, page in visible.items()}
    nodes, edges = {}, set()
    coverage = Counter({k: 0 for k in ('eligible', 'tagged', 'agent_reviewed', 'agent_tagged',
                                       'agent_empty', 'owner_managed', 'pending', 'invalid', 'excluded_indexes')})
    dimensions = Counter()
    titles = Counter((page["context"] if page["context"] in {"work", "personal", "general"} else "other",
                      " ".join(page["title"].casefold().split()))
                     for path, page in visible.items() if not path.endswith("/index.md") and page["type"] != "index")

    def add(a, b, relation):
        if a != b:
            edges.add((a, b, relation))

    def resolve(path):
        target = resolve_redirect(path, redirects)
        return active_paths.get(target) if path not in ledger.paths else None

    for path, page in visible.items():
        meta, body, key = metadata[path], bodies[path], active_paths[path]
        kind = meta.get("type")
        kind = "index" if path == "wiki/index.md" else kind if isinstance(kind, str) and kind in TYPES else "other"
        ctx = page["context"] or "other"
        if ctx not in {"work", "personal", "general"}:
            ctx = "other"
        author = "override" if meta.get("dreamer_preserve_fields") else (
            "hand" if manual_body(meta, body) else "dreamer")
        classification = page_classification(meta)
        if kind == "index" or path.endswith("/index.md"):
            coverage["excluded_indexes"] += 1
        else:
            coverage["eligible"] += 1
            if classification:
                coverage["tagged"] += 1
                dimensions.update(classification.keys())
            if "classification" in meta:
                try:
                    checked_classification(meta["classification"])
                except ValueError:
                    coverage["invalid"] += 1
                else:
                    if not classification_owner_managed(meta):
                        coverage["agent_reviewed"] += 1
                        coverage["agent_tagged" if classification else "agent_empty"] += 1
                    else:
                        coverage["owner_managed"] += 1
            elif classification_owner_managed(meta):
                coverage["owner_managed"] += 1
            else:
                coverage["pending"] += 1
        changed = changes.get(path)
        age = max(0, (datetime.now(timezone.utc) - changed).days) if changed else None
        nodes[key] = {"id": key, "kind": "hub" if kind == "index" else "page",
                      "title": page["title"], "type": kind, "ctx": ctx, "path": path,
                      "repo": repo, "rev": revision, "pid": page["id"], "age": age,
                      "when": changed.strftime("%Y-%m-%d %H:%M UTC") if changed else "Unknown",
                      "author": author, "classification": classification}
        if names := aliases(meta, body):
            nodes[key]["aliases"] = names
        if kind == "todo" and isinstance(meta.get("status"), str):
            assessment = meta.get("assessment")
            nodes[key].update(status=meta["status"], status_date=str(meta.get("status_date") or ""),
                              strength=assessment.get("strength") if isinstance(assessment, dict) else None)
        flags = set()
        if page["context"] and kind != "index" and not path.endswith("/index.md"):
            for target, relation in page["relations"].items():
                peer = path_by_id.get(target)
                if (peer and peer != path and not peer.endswith("/index.md")
                        and visible[peer]["type"] != "index" and visible[peer]["context"] == page["context"]):
                    dest = active_paths[peer]
                    nodes[key].setdefault("relations", {})[dest] = relation
                    add(key, dest, "links")
        for target in page["depends_on"]:
            destination = resolve(path_by_id.get(target, target))
            if destination:
                add(key, destination, "depends_on")
        for resolved in page["links"]:
            destination = resolve(resolved)
            if destination:
                add(key, destination, "nav" if kind == "index" else "links")
            elif resolved.startswith("wiki/") and resolved not in pages and resolved not in ledger.paths:
                flags.add("unresolved_link")
        if kind != "index" and not path.endswith("/index.md"):
            if kind == "other" and meta.get("type") != "todo":
                flags.add("check_type")
            if kind == "decision" and not re.search(r"(?m)^(?!\[\^).*\[\^[\w.:-]+\]", body):
                flags.add("check_citation")
            if sum(bool(FACT_PREFIX.match(line)) for line in body.splitlines()) > len(page["facts"]):
                flags.add("check_dates")
            if titles[ctx, " ".join(page["title"].casefold().split())] > 1:
                flags.add("same_title")
            if flags:
                nodes[key]["review"] = sorted(flags)

        for source in meta.get("sources") or ():
            pin = citation_ref(source)
            if not pin:
                continue
            if pin[0] == repo:
                destination = resolve(pin[2])
                if destination:
                    add(key, destination, "cites")
    counts = Counter(a for a, _, relation in edges if relation == "cites")
    all_nodes = sorted(nodes.values(), key=lambda n: (
        -counts[n["id"]], n["title"].casefold(), n["id"]))
    return {"revision": revision, "nodes": all_nodes, "edges": sorted(edges), "policy": ledger.hash,
            "classification_coverage": {**coverage, "without_tags": coverage["eligible"] - coverage["tagged"],
                                        "dimensions": dict(sorted(dimensions.items()))}}


class Checkout:
    """Read immutable Git objects from a local checkout, never its working tree."""
    def __init__(self, path, repo):
        self.path, self.repo = path, repo

    def git(self, *args, input_data=None):
        return subprocess.check_output(
            ["git", "--no-optional-locks", "-C", str(self.path), *args],
            input=input_data, stderr=subprocess.DEVNULL, timeout=20)

    def head(self):
        return oid(self.git("rev-parse", "HEAD").decode().strip())

    def files(self, sha):
        entries = self.git("ls-tree", "-r", "-z", oid(sha)).split(b"\0")
        result = {}
        for entry in filter(None, entries):
            meta, path = entry.split(b"\t", 1)
            mode, kind, object_id = meta.decode().split()
            if kind == "blob" and mode in {"100644", "100755"}:
                result[path.decode()] = object_id
        return result

    def last_changes(self, revision, paths):
        # A shallow boundary appears to add every path. Avoid presenting that
        # timestamp as the last author change.
        if self.git("rev-parse", "--is-shallow-repository").strip() == b"true":
            return {}
        output = self.git("log", "--format=%x00%ct", "--name-only", "-z", "--no-renames",
                          oid(revision), "--", "wiki")
        result = {}
        date = None
        for line in output.split(b"\0"):
            token = line.lstrip(b"\n")
            if token.isdigit():
                date = datetime.fromtimestamp(int(token), timezone.utc)
            elif token and date:
                path = token.decode()
                if path in paths:
                    result.setdefault(path, date)
        return result

    def read(self, path, sha):
        return self.git("show", f"{oid(sha)}:{valid_path(path)}")

    def read_blobs(self, object_ids):
        ids = sorted(oid(blob) for blob in object_ids)
        if not ids:
            return {}
        requests = ("\n".join(ids) + "\n").encode("ascii")
        response = BytesIO(self.git("cat-file", "--batch", input_data=requests))
        blobs = {}
        for blob in ids:
            header = response.readline().split()
            if len(header) != 3 or header[:2] != [blob.encode("ascii"), b"blob"] or not header[2].isdigit():
                raise ValueError("Wiki checkout is missing a required Git blob")
            length = int(header[2])
            data = response.read(length)
            if len(data) != length or response.read(1) != b"\n":
                raise ValueError("Truncated Git blob response")
            blobs[blob] = data
        return blobs


def page_excerpt(content):
    """Bounded text from the curated Wiki page, never from a raw citation."""
    meta, body = markdown(content)
    description = meta.get("summary") or meta.get("description")
    text = description if isinstance(description, str) and description.strip() else body
    text = text[:120000]
    text = re.sub(r"<!--[\s\S]*?-->", "", text)
    text = re.sub(r"(?ms)^ {0,3}(\x60{3,}|~{3,}).*?^ {0,3}\1[^\n]*", "", text)
    text = re.sub(r"(?m)^\s*\[\^[^\]]+\]:[^\n]*$", "", text)
    text = re.sub(r"\[\^[^\]]+\]", "", text)
    text = re.sub(r"!?\[([^\]\n]+)\]\([^)\n]+\)", r"\1", text)
    text = re.sub(r"(?m)^ {0,3}#{1,6}\s+.*$", "", text)
    text = re.sub(r"(?m)^\s*(?:[-*+]|\d+\.)\s+", "", text)
    text = re.sub(r"[\x60*_]", "", text)
    text = " ".join(text.split())
    if len(text) > 720:
        text = text[:717].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"
    return text


class WikiReader:
    def __init__(self, checkout, raw_repo, verified_head):
        self.checkout, self.raw_repo, self.verified_head = checkout, raw_repo, verified_head
        self.last = None
        self.blobs = {}

    def graph(self):
        # Recheck the published head and its freshness even for a cached revision.
        # A stale local snapshot may retain forgotten content after a disclosure change.
        revision = self.verified_head()
        if revision != self.checkout.head():
            raise ValueError("Wiki checkout is behind the verified policy")
        if self.last is not None and self.last["revision"] == revision:
            return self.last
        files = self.checkout.files(revision)
        active = {blob for path, blob in files.items() if path in {LEDGER_PATH, REDIRECTS}
                  or (path.startswith("wiki/") and path.endswith(".md"))}
        for stale in self.blobs.keys() - active:
            del self.blobs[stale]
        self.blobs.update(self.checkout.read_blobs(active - self.blobs.keys()))

        def read(path):
            return self.blobs[files[path]]

        changes = self.checkout.last_changes(revision, files)
        hashes = {}
        graph = build_graph(self.checkout.repo, self.raw_repo, revision, files, read, changes,
                            layout_hashes=hashes)
        graph["_layout_hashes"] = hashes
        graph["communities"] = link_communities(graph["nodes"], graph["edges"])
        if self.verified_head() != revision or self.checkout.head() != revision:
            raise ValueError("Wiki changed while assembling the graph")
        self.last = graph
        return graph

    def page_preview(self, revision, identifier, *, full=False):
        # Resolve only a page already visible under the current forget policy.
        graph = self.graph()
        if graph["revision"] != revision:
            raise ValueError("Wiki revision changed")
        node = next((n for n in graph["nodes"] if n["id"] == identifier
                     and n["kind"] in {"page", "hub"}), None)
        if node is None:
            raise ValueError("Page unavailable")
        content = self.checkout.read(node["path"], revision)
        if full:
            meta, body = markdown(content)
            sources = external_sources(meta, self.checkout.repo, self.raw_repo)
            support = page_support(body, meta.get("sources"), self.checkout.repo, self.raw_repo, citation_ref)
            body = re.sub(r"<!--[\s\S]*?-->", "", body).strip()
        else:
            excerpt = page_excerpt(content)
        if self.verified_head() != revision or self.checkout.head() != revision:
            raise ValueError("Wiki revision changed while reading page")
        if full:
            return {"revision": revision, "id": identifier, "body": body, "sources": sources, "support": support}
        return {"revision": revision, "id": identifier, "excerpt": excerpt}
