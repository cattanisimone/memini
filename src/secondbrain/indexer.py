"""Reconcile an immutable wiki snapshot into PostgreSQL and publish it atomically."""

from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
import json
import os
from pathlib import Path

from .embeddings import Encoder, vector_text
from .wiki_index import CHUNKER, LEDGER_PATH, Forget, chunks, key, page_context, parse_page, visible_pages


LOCK_ID = 0x425241494E494458
BATCH = 32


def install_schema(connection) -> None:
    sql = Path(__file__).with_name("sql").joinpath("schema.sql").read_text(encoding="utf-8")
    with connection.transaction():
        connection.execute(sql)


@dataclass
class Snapshot:
    revision: str
    tree: dict
    ledger: Forget
    pages: dict
    passages: list
    reused: set[str]

    def retains(self, previous: Snapshot) -> bool:
        """Can the older snapshot still be served at this observed tip?"""
        if self.ledger.hash != previous.ledger.hash:
            return False
        for path, old in previous.pages.items():
            page = self.pages.get(path)
            if page is None:
                return False
            if path in previous.reused or path in self.reused:
                # A header cannot prove an edit additive. Compare immutable blobs
                # and the inherited context before accepting a moving branch.
                if (self.tree[path] != previous.tree[path] or
                        page_context(path, page, self.pages) != page_context(path, old, previous.pages)):
                    return False
                continue
            if (page["id"], page["title"], page["context"]) != (
                    old["id"], old["title"], old["context"]):
                return False
            if not set(old["sources"]).issubset(page["sources"]):
                return False
            if not set(old["depends_on"]).issubset(page["depends_on"]):
                return False
        # Chunk equality covers path, page ID, inherited context, heading, text
        # and vector input. A redaction inside an existing file also requires a rebase.
        return set(self.passages).issuperset(previous.passages)


def document_headers(cur, ledger):
    """No page bodies or citations cross the wire for unchanged blobs."""
    cur.execute("""SELECT path, blob_sha, parsed->>'id', parsed->>'context',
                          parsed->'depends_on', (parsed->'sources') ?| %s::text[]
                   FROM brain_index.documents""", (sorted(ledger.evidence | ledger.paths),))
    return {path: (sha, {"id": pid, "context": context, "depends_on": dependencies,
                         "sources": [], "parts": [], "blocked_source": blocked})
            for path, sha, pid, context, dependencies, blocked in cur}


def read_snapshot(git, revision, parsed, headers=None):
    tree = git.files(revision)
    ledger = Forget.parse(git.read(LEDGER_PATH, revision) if LEDGER_PATH in tree else None)
    stored = headers(ledger) if headers else {}
    reused = set()
    pages = {}
    for path, sha in sorted(tree.items()):
        if not path.startswith("wiki/") or path in ledger.paths:
            continue
        if not path.lower().endswith((".md", ".markdown")):
            raise ValueError(f"Unsupported wiki content at {revision}:{path}")
        if path in stored and stored[path][0] == sha:
            reused.add(path)
            pages[path] = stored[path][1]
            continue
        cached = parsed.get(path)
        if cached is None or cached[0] != sha:
            cached = parsed[path] = (sha, parse_page(path, git.read(path, revision)))
        pages[path] = cached[1]
    # An excluded source must still propagate through explicit page dependencies.
    excluded = {p["id"] for p in pages.values() if p.get("blocked_source")}
    policy = Forget(ledger.hash, ledger.paths, ledger.pages | excluded, ledger.evidence)
    pages = visible_pages(pages, policy)
    return Snapshot(revision, tree, ledger, pages, list(chunks(pages)), reused & pages.keys())


def reconcile(connection, git, encoder, rebuild: bool = False) -> dict:
    """Publish one immutable Wiki generation under the existing writer lock."""
    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SET LOCAL search_path = pg_catalog, extensions, public")
        cur.execute("SELECT pg_try_advisory_xact_lock(%s::bigint)", (LOCK_ID,))
        if not cur.fetchone()[0]:
            return {"status": "busy"}

        revision = git.head()
        profile = encoder.profile
        cur.execute("""SELECT g.id, g.chunker, g.profile FROM brain_index.state s
                       JOIN brain_index.generations g ON g.id = s.generation WHERE s.singleton""")
        previous = cur.fetchone()
        target = key(revision, profile, CHUNKER)
        if previous and previous[0] == target and not rebuild:
            return {"status": "current", "wiki_sha": revision, "generation": target}
        parsed = {}
        base = previous[0] if previous and previous[1:] == (CHUNKER, profile) and not rebuild else None
        header_cache = {}

        def headers(ledger):
            if not base:
                return {}
            if ledger.hash not in header_cache:
                header_cache.clear()
                header_cache[ledger.hash] = document_headers(cur, ledger)
            return header_cache[ledger.hash]

        candidate = read_snapshot(git, revision, parsed, headers)
        cur.execute("DELETE FROM brain_index.state")
        generated = rebases = 0
        while True:
            target = key(candidate.revision, profile, CHUNKER)
            if target == base:
                # The branch returned to the already published revision.
                cur.execute("SELECT count(*) FROM brain_index.chunks WHERE generation=%s", (base,))
                copied = cur.fetchone()[0]
                break
            # A rebuild of an identical revision can reuse the same generation ID.
            cur.execute("DELETE FROM brain_index.generations WHERE id = %s", (target,))
            new_vectors, copied = stage_generation(cur, target, candidate, encoder, base)
            generated += new_vectors
            observed = git.head()
            if observed == candidate.revision:
                break
            latest = read_snapshot(git, observed, parsed, headers)
            if latest.retains(candidate) and git.is_ancestor(candidate.revision, observed):
                break
            # Retire the provisional chunks but keep their vectors within the
            # writer transaction. A removal can then catch up by encoding only its delta.
            cur.execute("DELETE FROM brain_index.generations WHERE id = %s", (target,))
            candidate = latest
            rebases += 1

        # Keep the original documents and generation paired until the winning
        # snapshot is known, including across retries with a new forget ledger.
        publish_documents(cur, candidate)
        cur.execute("DELETE FROM brain_index.generations WHERE id <> %s", (target,))
        cur.execute("""DELETE FROM brain_index.vectors v WHERE NOT EXISTS (
                           SELECT 1 FROM brain_index.chunks c
                           WHERE c.profile = v.profile AND c.content_hash = v.content_hash)""")
        cur.execute("UPDATE brain_index.generations SET published_at = clock_timestamp() WHERE id = %s", (target,))
        cur.execute("INSERT INTO brain_index.state(singleton, generation) VALUES (true, %s)", (target,))
        return {"status": "published", "wiki_sha": candidate.revision, "generation": target,
                "observed_wiki_sha": observed, "rebases": rebases,
                "pages": len(candidate.pages), "chunks": copied + len(candidate.passages), "new_vectors": generated,
                "reused_pages": len(candidate.reused), "copied_chunks": copied}


def reconcile_latest(connection, git, encoder, rebuild=False):
    """Compatibility entry point for callers of the scheduler reconciliation API."""
    return reconcile(connection, git, encoder, rebuild)


def publish_documents(cur, snapshot):
    from psycopg.types.json import Jsonb

    cur.execute("DELETE FROM brain_index.documents WHERE NOT (path = ANY(%s::text[]))",
                (list(snapshot.pages),))
    updated = [(path, snapshot.tree[path], Jsonb(page)) for path, page in snapshot.pages.items()
               if path not in snapshot.reused]
    if updated:
        cur.executemany("""INSERT INTO brain_index.documents (path,blob_sha,parsed)
            VALUES (%s,%s,%s) ON CONFLICT (path) DO UPDATE SET
            blob_sha = excluded.blob_sha, parsed = excluded.parsed""", updated)


def stage_generation(cur, target, snapshot, encoder, base):
    cur.execute("""INSERT INTO brain_index.generations
                   (id, wiki_sha, profile, chunker, forget_hash) VALUES (%s,%s,%s,%s,%s)""",
                (target, snapshot.revision, encoder.profile, CHUNKER, snapshot.ledger.hash))
    copied = 0
    if snapshot.reused:
        paths = sorted(snapshot.reused)
        contexts = [page_context(p, snapshot.pages[p], snapshot.pages) for p in paths]
        cur.execute("""INSERT INTO brain_index.chunks
            (generation,chunk_id,page_id,path,anchor,title,excerpt,context,profile,content_hash)
            SELECT %s,c.chunk_id,c.page_id,c.path,c.anchor,c.title,c.excerpt,x.ctx,c.profile,c.content_hash
            FROM brain_index.chunks c
            JOIN unnest(%s::text[], %s::text[]) x(path,ctx) ON x.path=c.path
            WHERE c.generation=%s""", (target, paths, contexts, base))
        copied = cur.rowcount
    generated = 0
    for start in range(0, len(snapshot.passages), BATCH):
        generated += write_batch(cur, target, encoder, snapshot.passages[start:start + BATCH])
    return generated, copied


def write_batch(cur, target, encoder, batch: list) -> int:
    payloads = {chunk.content_hash: chunk.payload for chunk in batch}
    cur.execute("""SELECT content_hash FROM brain_index.vectors
                   WHERE profile = %s AND content_hash = ANY(%s::text[])""",
                (encoder.profile, list(payloads)))
    for (cached,) in cur:
        del payloads[cached]
    if payloads:
        embeddings = encoder.passages(list(payloads.values()))
        vectors = [(encoder.profile, content_hash, vector_text(vector))
                   for content_hash, vector in zip(payloads, embeddings, strict=True)]
        cur.executemany("""INSERT INTO brain_index.vectors (profile, content_hash, embedding)
                           VALUES (%s, %s, %s::vector)""", vectors)
    cur.executemany("""INSERT INTO brain_index.chunks
        (generation,chunk_id,page_id,path,anchor,title,excerpt,context,profile,content_hash)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        [(target, c.chunk_id, c.page_id, c.path, c.anchor, c.title, c.excerpt,
          c.context, encoder.profile, c.content_hash) for c in batch])
    return len(payloads)


def refresh_passage_pins(connection, mirror: Path):
    """Optional one-time metadata upgrade from an existing, read-only local Wiki."""
    from .gitstore import git_blob_id

    root = mirror.resolve(strict=True)
    with connection.transaction(), connection.cursor() as cur:
        cur.execute("""SELECT path, blob_sha FROM brain_index.documents
                       WHERE NOT parsed ? 'answer_pins' AND jsonb_array_length(parsed->'parts')=1
                       AND pg_column_size(parsed) <= 8192 ORDER BY path LIMIT 2000""")
        candidates = cur.fetchall()
    updates = []
    for path, sha in candidates:
        try:
            file = (root / path).resolve(strict=True)
            if not file.is_relative_to(root) or not file.is_file():
                continue
            with file.open("rb") as handle:
                raw = handle.read(65537)
            if len(raw) > 65536 or git_blob_id(raw) != sha:
                continue
            page = parse_page(path, raw)
        except (ValueError, OSError, RuntimeError):
            continue
        if page.get("answer_pins"):
            updates.append((json.dumps(page["answer_pins"]), path, sha, json.dumps(page["sources"])))
    if not updates:
        return 0
    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_xact_lock(%s::bigint)", (LOCK_ID,))
        if not cur.fetchone()[0]:
            return 0
        # A generation may have advanced during file reads. Never change its content or vectors.
        cur.executemany("""UPDATE brain_index.documents SET parsed=jsonb_set(parsed,'{answer_pins}',%s::jsonb)
                           WHERE path=%s AND blob_sha=%s AND parsed->'sources'=%s::jsonb
                           AND NOT parsed ? 'answer_pins'""", updates)
        return cur.rowcount


def main() -> None:
    import psycopg

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--init-db", action="store_true", help="Install the database schema and exit")
    parser.add_argument("--rebuild", action="store_true", help="Reparse every wiki document at HEAD")
    parser.add_argument("--refresh-pins", type=Path, help="Reuse exact blobs from an existing local Wiki checkout")
    args = parser.parse_args()
    dsn = os.getenv("BRAIN_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not dsn:
        parser.error("Set BRAIN_DATABASE_URL or DATABASE_URL")
    if args.refresh_pins:
        with psycopg.connect(dsn, autocommit=True) as db:
            print("Updated passage citations", refresh_passage_pins(db, args.refresh_pins))
        return
    if args.init_db:
        with psycopg.connect(dsn, autocommit=True) as db:
            install_schema(db)
        return

    from time import monotonic, time

    class MeteredCursor(psycopg.Cursor):
        # Total returned field payload only. No SQL, field values or identifiers
        # are logged. Wire framing and server-side copies are excluded.
        received = 0

        def execute(self, *args, **kwargs):
            result = super().execute(*args, **kwargs)
            data = self.pgresult
            if data is not None and data.ntuples:
                MeteredCursor.received += sum(
                    len(data.get_value(i, j) or b"")
                    for i in range(data.ntuples) for j in range(data.nfields))
            return result


    from .atlas_clusters import publish_affinity
    from .gitstore import GitStore
    from .indexer_telemetry import report_run

    started = monotonic()
    try:
        with psycopg.connect(dsn, autocommit=True, cursor_factory=MeteredCursor) as db, closing(GitStore.from_env("wiki", read_only=True)) as wiki:
            result = reconcile(db, wiki, Encoder(), args.rebuild)
            topics_file = os.environ.get("BRAIN_ATLAS_TOPICS_FILE")
            if topics_file and "generation" in result:
                try:
                    snapshot = publish_affinity(db, result["generation"], Path(topics_file))
                    if snapshot is not None:
                        result["affinity"] = result["topics"] = {
                            "groups": len(snapshot["groups"]), "eligible": snapshot["eligible"],
                            "fetched_vectors": snapshot["fetched_vectors"],
                            "grouped": sum(len(group["members"]) for group in snapshot["groups"]),
                        }
                except Exception as exc:
                    # An optional visualization cannot undo a published index generation.
                    result["affinity"] = result["topics"] = {"error": type(exc).__name__}
    except Exception as exc:
        report_run(started, {}, error=exc)
        raise
    result.update(read_at=int(time()), read_bytes=MeteredCursor.received)
    print(json.dumps(result, sort_keys=True))
    report_run(started, result)


if __name__ == "__main__":
    main()
