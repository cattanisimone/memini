"""Reproducible groupings for the read-only knowledge atlas."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
import os
import stat
from pathlib import Path
import re
import tempfile


TOPIC_VERSION = 1
TOPIC_FILE = "atlas-topics.json"
MIN_GROUP_SIZE = 3
NEIGHBOR_LIMIT = 3
MIN_SIMILARITY = 0.85
STRUCTURAL = {"links", "depends_on", "cites"}
STOPWORDS = set("""
and are can for from had has have how into its more new not one only out
page project reference report review run that the their this use was were what
when where which will with without you your alla alle allo anche che chi come
con cosa cui dal dai dalla dalle degli dei del della delle dello dopo due gli
nel nella nelle non ogni per più quale quando questa queste questo sono stato
sui sul sulla tra una uno verso
""".split())
WORD = re.compile(r"[^\W\d_]{3,}(?:[-_][^\W\d_]+)*", re.UNICODE)


def title_terms(title):
    return set(WORD.findall(title.casefold())) - STOPWORDS


def describe_groups(members_and_representatives, titles, stable_ids, prefix):
    terms = {path: title_terms(title) for path, title in titles.items()}
    document_frequency = Counter(term for words in terms.values() for term in words)
    groups = []
    for members, representatives in members_and_representatives:
        members = sorted(members)
        frequent = Counter(term for path in members for term in terms[path])
        ranked = sorted((term for term in frequent if frequent[term] > 1),
                        key=lambda word: (-frequent[word] / document_frequency[word], -frequent[word], word))
        keywords = ranked[:3]
        identity = "\n".join(sorted(stable_ids[path] for path in members))
        groups.append({
            "id": prefix + "-" + hashlib.sha256(identity.encode()).hexdigest()[:16],
            "label": " · ".join(keywords) if keywords else titles[representatives[0]],
            "members": members,
            "representatives": representatives[:3],
            "terms": keywords,
        })
    return sorted(groups, key=lambda group: (-len(group["members"]), group["id"]))


def link_communities(nodes, edges):
    """Use only the undirected projection of real wiki-to-wiki relationships."""
    from networkx import Graph
    from networkx.algorithms.community import greedy_modularity_communities

    pages = {node["id"]: node for node in nodes if node["kind"] == "page"}
    pairs = sorted({tuple(sorted((pages[a]["path"], pages[b]["path"])))
                    for a, b, kind in edges if kind in STRUCTURAL and a != b and a in pages and b in pages})
    if not pairs:
        return {"eligible": len(pages), "groups": []}
    graph = Graph()
    graph.add_nodes_from(sorted({path for pair in pairs for path in pair}))
    graph.add_edges_from(pairs)
    results = []
    for members in greedy_modularity_communities(graph):
        if len(members) < MIN_GROUP_SIZE:
            continue
        local = graph.subgraph(members)
        representatives = sorted(members, key=lambda path: (-local.degree(path), path))
        results.append((members, representatives))
    titles = {node["path"]: node["title"] for node in pages.values()}
    stable_ids = {node["path"]: node["pid"] for node in pages.values()}
    return {"eligible": len(pages), "groups": describe_groups(results, titles, stable_ids, "community")}


def layout_neighbors(paths, distances, cut):
    """Keep only strong reciprocal neighbors. Never force a nearest match."""
    import numpy as np

    # Distances have an infinite diagonal and sorted paths resolve exact ties.
    # Stay inside the corpus cut, with an absolute floor for sparse corpora.
    radius = min(round(1 - MIN_SIMILARITY, 8), 0.9 * cut)
    nearest = []
    for row in distances:
        candidates = np.flatnonzero(row <= radius)
        order = np.argsort(row[candidates], kind="stable")[:NEIGHBOR_LIMIT]
        nearest.append(candidates[order].tolist())
    return [[paths[i], paths[j], round(1 - float(distances[i, j]), 8)]
            for i, near in enumerate(nearest) for j in near if i < j and i in nearest[j]]


def embedding_affinity(rows):
    """Aggregate normalized passage embeddings and cluster exact cosine distances."""
    import numpy as np
    from scipy.cluster.hierarchy import fcluster, linkage
    from scipy.spatial.distance import pdist, squareform

    by_path = {}
    titles = {}
    stable_ids = {}
    for path, page_id, title, content_hash, embedding in rows:
        if path.endswith("/index.md"):
            continue
        by_path.setdefault(path, {})[content_hash] = json.loads(embedding)
        titles[path], stable_ids[path] = title, page_id

    paths, vectors = [], []
    for path in sorted(by_path):
        by_hash = by_path[path]
        vector = np.mean([by_hash[key] for key in sorted(by_hash)], axis=0, dtype=np.float64)
        norm = np.linalg.norm(vector)
        if np.isfinite(norm) and norm > 0:
            paths.append(path)
            vectors.append(vector / norm)

    if len(paths) < MIN_GROUP_SIZE:
        return {"eligible": len(paths), "groups": [], "distance_cut": None, "neighbors": []}

    distances = np.maximum(0, pdist(np.asarray(vectors), metric="cosine").round(8))
    square = squareform(distances)
    # A local neighborhood needs at least two other members. Use their
    # typical radius to select the cut on this snapshot, not an E5-wide constant.
    neighbors = square.copy()
    np.fill_diagonal(neighbors, np.inf)
    second_neighbors = np.partition(neighbors, 1, axis=1)[:, 1]
    cut = float(np.quantile(second_neighbors, 0.75).round(8))
    labels = fcluster(linkage(distances, method="average"), cut, criterion="distance")
    membership = {}
    for i, label in enumerate(labels):
        membership.setdefault(label, []).append(i)
    results = []
    for members in membership.values():
        if len(members) < MIN_GROUP_SIZE:
            continue
        mean_distances = square[np.ix_(members, members)].mean(axis=1).round(8)
        representatives = [paths[i] for _, i in sorted(zip(mean_distances, members))]
        results.append(([paths[i] for i in members], representatives))
    return {"eligible": len(paths), "groups": describe_groups(results, titles, stable_ids, "topic"),
            "distance_cut": cut, "neighbors": layout_neighbors(paths, neighbors, cut)}


def semantic_topics(rows):
    """Compatibility alias for the original affinity clustering API."""
    return embedding_affinity(rows)


def read_topic_snapshot(target: Path):
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("version") == TOPIC_VERSION else None


def current_affinity(target: Path, graph: dict, *, for_layout=False):
    snapshot = read_topic_snapshot(target)
    if (snapshot is None or snapshot.get("revision") != graph["revision"]
            or snapshot.get("policy") != graph["policy"]):
        return None
    pages = {node["path"] for node in graph["nodes"] if node["kind"] in {"page", "hub"}}
    try:
        if any(not set(group["members"]) <= pages or not set(group["representatives"]) <= set(group["members"])
               for group in snapshot["groups"]):
            return None
        result = {key: snapshot[key] for key in ("eligible", "groups", "profile", "distance_cut")}
        # Older snapshots are still usable until the Indexer refreshes its snapshot.
        pairs = snapshot.get("neighbors", [])
        if not isinstance(pairs, list) or len(pairs) > len(pages) * NEIGHBOR_LIMIT // 2:
            return None
        degrees = Counter()
        seen = set()
        for pair in pairs:
            if not isinstance(pair, list) or len(pair) != 3:
                return None
            a, b, weight = pair
            if (a not in pages or b not in pages or a >= b or (a, b) in seen
                    or type(weight) not in (int, float) or not MIN_SIMILARITY <= weight <= 1):
                return None
            degrees.update((a, b))
            seen.add((a, b))
        if max(degrees.values(), default=0) > NEIGHBOR_LIMIT:
            return None
        # The local cache can arrive after the grouping snapshot or be removed.
        # Only an opaque invalidation key leaves this process.
        stamp = None
        if graph.get("_layout_hashes"):
            try:
                info = target.with_suffix(".vectors.json").lstat()
                stamp = (info.st_ino, info.st_size, info.st_ctime_ns)
            except OSError:
                pass
        identity = (snapshot["profile"], snapshot["policy"], pairs, stamp)
        result["layout_id"] = hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:20]
        if for_layout:
            result["neighbors"] = pairs
        return result
    except (TypeError, KeyError, ValueError):
        return None


def current_topics(target: Path, graph: dict):
    return current_affinity(target, graph)


def _write_private(target, data):
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False, mode="w", encoding="utf-8") as handle:
        stage = Path(handle.name)
        try:
            json.dump(data, handle, ensure_ascii=False, sort_keys=True, allow_nan=False)
            handle.close()
            stage.replace(target)
        finally:
            stage.unlink(missing_ok=True)


def _cached_vectors(path, profile, policy):
    """Derived data only, never exposed by the UI. Ignore stale or unsafe files."""
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > 128_000_000):
            return {}
        data = json.loads(path.read_bytes())
        if (data["profile"], data["policy"]) != (profile, policy):
            return {}
        result = {}
        for key, raw in data["vectors"].items():
            if not re.fullmatch("[a-f0-9]{64}", key) or not isinstance(raw, str):
                return {}
            vector = json.loads(raw)
            if (not isinstance(vector, list) or len(vector) != 384 or
                    not all(isinstance(v, (float, int)) and math.isfinite(v) for v in vector)):
                return {}
            result[key] = raw
        return result
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return {}


def layout_vectors(target, graph, profile):
    """Reconstruct visible page vectors from the existing private cache, on a map miss."""
    import numpy as np

    hashes = graph.get("_layout_hashes", {})
    if not hashes:
        return {}
    cached = _cached_vectors(target.with_suffix(".vectors.json"), profile, graph["policy"])
    result = {}
    for path, keys in hashes.items():
        if not keys or any(key not in cached for key in keys):
            continue
        # Same deduplication and normalization as embedding_affinity.
        with np.errstate(over="ignore", invalid="ignore"):
            mean = np.mean([json.loads(cached[k]) for k in sorted(keys)], axis=0, dtype=np.float64)
            norm = np.linalg.norm(mean)
        if np.isfinite(norm) and norm > 0:
            result[path] = mean / norm
    return result


def publish_affinity(connection, generation: str, target: Path):
    """Materialize only the active generation, after the Indexer transaction."""
    previous = read_topic_snapshot(target)
    if previous is not None and previous.get("generation") == generation and "neighbors" in previous:
        return {**previous, "fetched_vectors": 0}
    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SET LOCAL statement_timeout = '30s'")
        cur.execute("""SELECT g.wiki_sha, g.profile, g.forget_hash
                       FROM brain_index.state s
                       JOIN brain_index.generations g ON g.id = s.generation
                       WHERE s.singleton AND s.generation = %s""", (generation,))
        header = cur.fetchone()
        if header is None:
            return None
        revision, profile, policy = header
        cache = target.with_suffix(".vectors.json")
        vectors = _cached_vectors(cache, profile, policy)
        cur.execute("""SELECT DISTINCT c.path, c.page_id, c.title, c.content_hash
                       FROM brain_index.chunks c
                       WHERE c.generation = %s AND c.path NOT LIKE '%%/index.md'
                       ORDER BY c.path, c.content_hash""", (generation,))
        metadata = cur.fetchall()
        active = {r[3] for r in metadata}
        missing = sorted(active - vectors.keys())
        if missing:
            cur.execute("""SELECT content_hash, embedding::text FROM brain_index.vectors
                           WHERE profile = %s AND content_hash = ANY(%s::text[])""", (profile, missing))
            vectors.update(cur.fetchall())

    # Prune withdrawn hashes before clustering, even if clustering later fails.
    current = {key: vectors[key] for key in active}
    if missing or vectors.keys() != active or not active:
        _write_private(cache, {"profile": profile, "policy": policy, "vectors": current})
    rows = [(*row, current[row[3]]) for row in metadata]
    snapshot = {"version": TOPIC_VERSION, "generation": generation, "revision": revision,
                "profile": profile, "policy": policy, **embedding_affinity(rows)}
    _write_private(target, snapshot)
    return {**snapshot, "fetched_vectors": len(missing)}


def publish_topics(connection, generation: str, target: Path):
    return publish_affinity(connection, generation, target)
