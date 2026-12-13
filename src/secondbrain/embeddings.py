"""Shared, revision-pinned encoders for wiki passages and MCP queries."""

from __future__ import annotations

import argparse
import hmac
import json
import math
import os
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Sequence


DEFAULT_MODEL = "intfloat/multilingual-e5-small"
DEFAULT_REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
DIMENSIONS = 384


def vector_text(values: Sequence[float]) -> str:
    if len(values) != DIMENSIONS or not all(math.isfinite(float(x)) for x in values):
        raise ValueError(f"Expected {DIMENSIONS} finite embedding coordinates")
    if not any(float(x) != 0 for x in values):
        raise ValueError("Invalid all-zero embedding")
    return "[" + ",".join(format(float(x), ".9g") for x in values) + "]"


class Encoder:
    """Load weights only when there is uncached content to embed."""

    def __init__(self) -> None:
        self.model = os.environ.get("BRAIN_EMBEDDING_MODEL", DEFAULT_MODEL)
        self.revision = os.environ.get("BRAIN_EMBEDDING_REVISION", DEFAULT_REVISION)
        if not re.fullmatch(r"[a-fA-F0-9]{40}", self.revision):
            raise ValueError("BRAIN_EMBEDDING_REVISION must be a full immutable model commit SHA")
        # A profile changes whenever an operation affecting stored or query vectors changes.
        self.profile = f"e5-v2:{self.model}@{self.revision.lower()}:384:l2:windowed:single-item"
        self._encoder = None

    def _load(self):
        if self._encoder is None:
            from sentence_transformers import SentenceTransformer

            model = SentenceTransformer(
                self.model, revision=self.revision, trust_remote_code=False,
                device=os.environ.get("BRAIN_EMBEDDING_DEVICE", "cpu"),
            )
            dimension = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
            if dimension() != DIMENSIONS:
                raise ValueError(f"The configured model must output {DIMENSIONS} dimensions")
            self._encoder = model
        return self._encoder

    def _encode(self, texts: list[str], prefix: str) -> list[list[float]]:
        if not texts:
            return []
        import numpy as np

        encoder = self._load()
        tokenizer = encoder.tokenizer
        max_tokens = encoder.max_seq_length
        # Independently tokenize each window with its own E5 instruction, so long
        # passages and unusually dense Unicode input never silently lose their tail.
        def windows(text: str):
            if len(tokenizer(prefix + text, truncation=False, verbose=False).input_ids) <= max_tokens:
                yield prefix + text
                return
            if len(text) < 2:
                raise ValueError("The configured encoder cannot fit its instruction prefix")
            cut = len(text) // 2
            space = text.rfind(" ", cut // 2, cut + 1)
            if space > 0:
                cut = space + 1
            yield from windows(text[:cut])
            yield from windows(text[cut:])

        flattened = []
        groups = []
        for text in texts:
            start = len(flattened)
            flattened.extend(windows(text))
            groups.append((start, len(flattened)))
        # A passage can be embedded during a cold build or beside a different set
        # of cache misses. Singleton batches keep padding and model arithmetic
        # independent of those neighbors. Queries use the same execution rule.
        vectors = encoder.encode(
            flattened, batch_size=1, normalize_embeddings=True, show_progress_bar=False,
        )
        result = []
        for start, end in groups:
            vector = np.mean(vectors[start:end], axis=0)
            norm = np.linalg.norm(vector)
            if not np.isfinite(norm) or norm <= 0:
                raise ValueError("Encoder returned an invalid embedding")
            result.append((vector / norm).tolist())
        return result

    def passages(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts, "passage: ")

    def query(self, text: str) -> list[float]:
        return self._encode([text], "query: ")[0]


def serve(host: str, port: int, encoder: Encoder, token: str) -> None:
    if not token.strip():
        raise ValueError("Set BRAIN_EMBEDDING_TOKEN for the query embedding service")

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path != "/health":
                self.reply(404, {"error": "Not found"})
                return
            self.reply(200, {"status": "ok", "profile": encoder.profile})

        def do_POST(self) -> None:
            if self.path != "/embed":
                self.reply(404, {"error": "Not found"})
                return
            auth = self.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(auth, ("Bearer " + token).encode()):
                self.reply(401, {"error": "Unauthorized"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536:
                    self.reply(413, {"error": "Invalid request size"})
                    return
                self.connection.settimeout(15)
                payload = json.loads(self.rfile.read(size))
                text = payload.get("text") if isinstance(payload, dict) else None
                if not isinstance(text, str) or not text.strip() or len(text) > 4096:
                    raise ValueError("Invalid query")
            except (ValueError, UnicodeError, TimeoutError):
                self.reply(400, {"error": "Expected a query of 1 to 4096 characters"})
                return
            try:
                embedding = encoder.query(text)
                vector_text(embedding)
            except Exception:
                self.reply(503, {"error": "Embedding model unavailable"})
                return
            self.reply(200, {"profile": encoder.profile, "embedding": embedding})

        def log_message(self, fmt: str, *args) -> None:
            # Paths and query text may contain private content.
            pass

    # Serial requests bound memory use and avoid concurrently loading model weights.
    class Server(HTTPServer):
        def get_request(self):
            connection, address = super().get_request()
            connection.settimeout(15)
            return connection, address

    with Server((host, port), Handler) as server:
        server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8081)
    args = parser.parse_args()
    serve(args.host, args.port, Encoder(), os.environ.get("BRAIN_EMBEDDING_TOKEN", ""))


if __name__ == "__main__":
    main()
