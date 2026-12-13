"""Read-only semantic candidate discovery over the existing Wiki vector index.

The index is derived and can lag Git. Only paths whose indexed blob and page ID
match the policy-filtered, pinned Wiki tree become candidates. All actual page
content and citations still come from Git through the regular Dreamer context.
"""
from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import time
from itertools import zip_longest
from pathlib import Path

import httpx
import psycopg

from .dreamer_policy import NAV, TODO_INDEX, page_id
from .embeddings import vector_text


QUERY_LIMIT = 4
HIT_LIMIT = 32
MAX_QUERY_CHARS = 4096
ENCODER_URL = "http://127.0.0.1:8081/embed"


def nearest(db, generation, profile, vector, exclude=""):
    """Return one ranked hit per page, never passages or private index text."""
    return db.execute("""
        SELECT c.path, c.page_id, d.blob_sha,
               min(v.embedding <=> %s::vector(384)) AS distance
        FROM brain_index.chunks c
        JOIN brain_index.vectors v
          ON (v.profile,v.content_hash)=(c.profile,c.content_hash)
        JOIN brain_index.documents d ON d.path=c.path
        WHERE c.generation=%s AND c.profile=%s AND c.path<>%s
          AND c.path NOT LIKE '%%/index.md'
        GROUP BY c.path,c.page_id,d.blob_sha
        ORDER BY distance, c.path LIMIT %s
    """, (vector, generation, profile, exclude, HIT_LIMIT)).fetchall()


def seed_vector(db, generation, profile, path, pid, blob):
    """Reuse the current page's stored vectors for review without encoding it."""
    row = db.execute("""
        SELECT avg(v.embedding)::text
        FROM brain_index.chunks c
        JOIN brain_index.vectors v
          ON (v.profile,v.content_hash)=(c.profile,c.content_hash)
        JOIN brain_index.documents d ON d.path=c.path
        WHERE c.generation=%s AND c.profile=%s AND c.path=%s
          AND c.page_id=%s AND d.blob_sha=%s
    """, (generation, profile, path, pid, blob)).fetchone()
    if not row or row[0] is None:
        return None
    try:
        return vector_text(json.loads(row[0]))
    except (ValueError, TypeError):
        return None


def current_candidates(rows, eligible):
    return list(dict.fromkeys(path for path, pid, blob, _ in rows
                              if eligible.get(path) == (pid, blob)))


def query_text(row):
    # Keep both ends of a long chunk, plus the same-episode context; never
    # expand the evidence citation or search another conversation's text.
    text = row["text"]
    if len(text) > 3072:
        text = text[:1536] + "\n" + text[-1535:]
    return "\n".join(filter(None, (row.get("context_before", "")[-500:],
                                   text, row.get("context_after", "")[:500])))[:MAX_QUERY_CHARS]


LOCAL_WORKER = """
import json, sys
from secondbrain.embeddings import Encoder, vector_text
encoder = Encoder()
for line in sys.stdin:
    try:
        text = json.loads(line)["text"]
        if not isinstance(text, str) or not text.strip() or len(text) > 4096:
            raise ValueError("invalid query")
        embedding = encoder.query(text)
        vector_text(embedding)
        print(json.dumps({"profile": encoder.profile, "embedding": embedding}, allow_nan=False), flush=True)
    except Exception:
        print('{"error":"unavailable"}', flush=True)
"""


class LocalEncoder:
    """One lazy, short-lived helper per run using the already installed encoder."""

    def __init__(self, executable):
        self.executable = executable
        self.process = None
        self.buffer = b""

    def query(self, text):
        first = self.process is None
        if first:
            # Offline weights are shared with the Indexer. No GitHub, database
            # or model-provider credentials are inherited by the helper.
            names = ("HOME","PATH","USER","LOGNAME","LANG","LC_ALL","TMPDIR",
                     "XDG_CACHE_HOME","HF_HOME","HF_HUB_CACHE","TRANSFORMERS_CACHE",
                     "BRAIN_EMBEDDING_MODEL","BRAIN_EMBEDDING_REVISION","BRAIN_EMBEDDING_DEVICE")
            env = {k:os.environ[k] for k in names if k in os.environ}
            env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
            self.process = subprocess.Popen(
                [self.executable, "-I", "-u", "-c", LOCAL_WORKER], env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                bufsize=0)
        deadline = time.monotonic() + (55 if first else 15)
        def remaining():
            return max(0, deadline-time.monotonic())
        request = (json.dumps({"text": text}, ensure_ascii=False)+"\n").encode()
        out_fd, in_fd = self.process.stdout.fileno(), self.process.stdin.fileno()
        while request:
            if not select.select([], [in_fd], [], remaining())[1]:
                raise TimeoutError("encoder input timeout")
            sent = os.write(in_fd, request[:4096])
            request = request[sent:]
        while b"\n" not in self.buffer:
            if not select.select([out_fd], [], [], remaining())[0]:
                raise TimeoutError("encoder response timeout")
            block = os.read(out_fd, 8192)
            if not block or len(self.buffer)+len(block) > 65536:
                raise ValueError("encoder response missing or too large")
            self.buffer += block
        line, self.buffer = self.buffer.split(b"\n",1)
        return json.loads(line)

    def close(self):
        if self.process is not None:
            proc, self.process = self.process, None
            self.buffer = b""
            try:
                proc.stdin.close()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
                proc.wait(timeout=5)
            finally:
                proc.stdout.close()


def installed_settings():
    """Use only the private reader config of this exact Wiki installation."""
    from .supervisor import private_settings
    path = Path.home() / ".config" / "memini" / "semantic-reader.json"
    if not path.is_file():
        return {}
    try:
        settings = private_settings(path)
        repo = os.getenv("BRAIN_WIKI_REPO", "").casefold()
        branch = os.getenv("BRAIN_WIKI_BRANCH", os.getenv("BRAIN_GIT_BRANCH", "main"))
        if repo and settings.get("BRAIN_WIKI_REPO", "").casefold() == repo and settings.get("BRAIN_WIKI_BRANCH") == branch:
            return settings
    except (OSError, ValueError):
        pass
    return {}


class SemanticCandidates:
    def __init__(self, dsn, token=None, local_python=None):
        self.dsn = dsn
        self.token = token
        self.local_encoder = LocalEncoder(local_python) if local_python else None
        self.encoder_unavailable = False
        self.database_unavailable = False
        self._encoder_reported = False

    @classmethod
    def from_env(cls):
        if os.getenv("BRAIN_DREAM_SEMANTIC", "1") == "0":
            return None
        # The existing worker DSN is already configured for the Wiki index.
        # An independently restricted reader DSN may be supplied instead.
        settings = installed_settings()
        dsn = (os.getenv("BRAIN_DREAM_SEMANTIC_DSN") or os.getenv("BRAIN_DATABASE_URL")
               or settings.get("BRAIN_DREAM_SEMANTIC_DSN"))
        python = os.getenv("BRAIN_DREAM_EMBEDDING_PYTHON") or settings.get("BRAIN_DREAM_EMBEDDING_PYTHON")
        return cls(dsn, os.getenv("BRAIN_EMBEDDING_TOKEN"), python) if dsn else None

    def close(self):
        if self.local_encoder is not None:
            self.local_encoder.close()

    def encode(self, text, profile):
        if self.encoder_unavailable or not text.strip():
            return None
        result = None
        if self.token:
            try:
                with httpx.Client(timeout=5, follow_redirects=False, trust_env=False) as client:
                    response = client.post(ENCODER_URL, headers={"Authorization": "Bearer " + self.token},
                                           json={"text": text})
                    response.raise_for_status()
                    result = response.json()
                if result["profile"] == profile:
                    return vector_text(result["embedding"])
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
                pass
            self.token = None
        if self.local_encoder is not None:
            try:
                result = self.local_encoder.query(text)
                if result["profile"] != profile:
                    raise ValueError("embedding profile mismatch")
                return vector_text(result["embedding"])
            except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
                self.local_encoder.close()
        self.encoder_unavailable = True
        if not self._encoder_reported:
            print("Dreamer semantic retrieval: query encoder unavailable or incompatible; "
                  "using stored page vectors and lexical context", file=sys.stderr)
            self._encoder_reported = True
        return None

    def candidates(self, pages, files, forget_hash, episodes, seeds):
        if self.database_unavailable:
            return []
        eligible = {path: (page_id(path, meta), files[path])
                    for path, (meta, _) in pages.items()
                    if path in files and path not in {NAV, TODO_INDEX}
                    and meta.get("type") != "index" and not path.endswith("/index.md")}
        if not eligible:
            return []
        groups = []
        try:
            with psycopg.connect(self.dsn, connect_timeout=3) as db:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                db.execute("SET LOCAL statement_timeout = '4s'")
                db.execute("SET LOCAL lock_timeout = '1s'")
                db.execute("SET LOCAL search_path = pg_catalog, extensions, public")
                active = db.execute("""
                    SELECT g.id,g.profile FROM brain_index.state s
                    JOIN brain_index.generations g ON g.id=s.generation
                    WHERE s.singleton AND g.forget_hash=%s
                """, (forget_hash,)).fetchone()
                if not active:
                    # Do not use any index result across a forget-policy change.
                    return []
                generation, profile = active
                # Bound work per pass, even for unusually large capture batches.
                for row in episodes[:QUERY_LIMIT]:
                    vector = self.encode(query_text(row), profile)
                    if vector is not None:
                        groups.append(current_candidates(nearest(db, generation, profile, vector), eligible))
                # Include one rotating review seed. This also works when the
                # encoder is offline, and brings distant duplicate pages together.
                for seed in seeds:
                    if seed not in eligible:
                        continue
                    vector = seed_vector(db, generation, profile, seed, *eligible[seed])
                    if vector is None:
                        continue
                    groups.append(current_candidates(nearest(db, generation, profile, vector, seed), eligible))
                    break
        except (psycopg.Error, OSError, ValueError):
            self.database_unavailable = True
            print("Dreamer semantic retrieval: index unavailable; using lexical context", file=sys.stderr)
            # Failure of this optional path must not stall normal publication.
            return []
        # Interleave rankings so the first episode does not consume every slot.
        return list(dict.fromkeys(path for row in zip_longest(*groups)
                                  for path in row if path is not None))[:HIT_LIMIT]


def runtime_probe():
    """Report only readiness booleans from a policy-current production index."""
    import hashlib
    from contextlib import closing
    from .dreamer_policy import FORGET
    from .gitstore import GitStore

    reader = SemanticCandidates.from_env()
    if reader is None:
        return {"configured": False, "index": "disabled", "encoder": False}
    result = {"configured": True, "index": "unavailable", "encoder": False}
    try:
        with closing(GitStore.from_env("wiki", read_only=True)) as wiki:
            revision = wiki.head()
            files = wiki.files(revision)
            ledger = hashlib.sha256(wiki.read(FORGET, revision) if FORGET in files else b"").hexdigest()
        with psycopg.connect(reader.dsn, connect_timeout=3) as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL statement_timeout = '4s'")
            db.execute("SET LOCAL lock_timeout = '1s'")
            db.execute("SET LOCAL search_path = pg_catalog, extensions, public")
            active = db.execute("""
                SELECT g.id,g.profile FROM brain_index.state s
                JOIN brain_index.generations g ON g.id=s.generation
                WHERE s.singleton AND g.forget_hash=%s
            """, (ledger,)).fetchone()
            if not active:
                result["index"] = "policy-or-generation-pending"
                return result
            generation, profile = active
            seeds = db.execute("""
                SELECT DISTINCT c.path,c.page_id,d.blob_sha
                FROM brain_index.chunks c
                JOIN brain_index.documents d ON d.path=c.path
                WHERE c.generation=%s AND c.path NOT LIKE '%%/index.md'
                ORDER BY c.path LIMIT 64
            """, (generation,)).fetchall()
            for path, pid, blob in seeds:
                if files.get(path) != blob:
                    continue
                vector = seed_vector(db, generation, profile, path, pid, blob)
                if vector is not None:
                    hits = nearest(db, generation, profile, vector, path)
                    result["index"] = ("ready" if any(files.get(p) == b for p, _, b, _ in hits)
                                       else "no-current-neighbors")
                    break
            else:
                result["index"] = "no-current-seed"
            # This fixed synthetic query carries no private evidence.
            query = reader.encode("Memini semantic retrieval diagnostic", profile)
            if query is not None:
                nearest(db, generation, profile, query)
                result["encoder"] = True
    except Exception:
        # Never surface credentials, local paths, private text or SQL errors
        # through release diagnostics. This retrieval is optional.
        result["index"] = "unavailable"
        result["encoder"] = False
    finally:
        reader.close()
    return result
