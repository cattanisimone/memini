"""Opt-in pgvector generation. All database addresses come from our local Compose project."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import subprocess

import psycopg
from psycopg.types.json import Jsonb
from psycopg import sql

from .agent_capture import check_private
from .embeddings import Encoder
from .indexer import install_schema, reconcile
from .installation import _write
from .local_store import LocalStore

IMAGE = "pgvector/pgvector:0.8.7-pg17"


def config(root, *, create=False, image=None):
    path = root / "vector.json"
    if image and not re.fullmatch("pgvector/pgvector@sha256:[0-9a-f]{64}", image):
        raise ValueError("Expected a pinned pgvector image.")
    if create and not path.exists():
        data = {"project": "memini-" + secrets.token_hex(12), "image": image or IMAGE,
                "password": secrets.token_hex(32), "reader": secrets.token_hex(32)}
        _write(root, path.name, json.dumps(data).encode())
    check_private(path.lstat())
    data = json.loads(path.read_bytes())
    if (not re.fullmatch("memini-[0-9a-f]{24}", data["project"]) or
            not all(re.fullmatch("[0-9a-f]{64}", data[key]) for key in ("password", "reader")) or
            data["image"] != IMAGE and not re.fullmatch("pgvector/pgvector@sha256:[0-9a-f]{64}", data["image"]) or
            image and image != data["image"]):
        raise ValueError("Invalid local vector configuration.")
    return data


def composition(cfg):
    db = {"image": cfg["image"], "ports": ["127.0.0.1::5432"],
          "environment": {"POSTGRES_DB": "memini", "POSTGRES_PASSWORD": cfg["password"]},
          "volumes": ["data:/var/lib/postgresql/data"],
          "healthcheck": {"test": ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", "memini"],
                          "interval": "2s", "timeout": "4s", "retries": 30}}
    return {"services": {"db": db}, "volumes": {"data": {}}}


def compose(cfg, *args):
    message = "Check your local Docker daemon, Compose and the pgvector image."
    if os.getenv("DOCKER_HOST") or os.getenv("DOCKER_CONTEXT"):
        raise RuntimeError("Unset Docker overrides and select a local Unix socket context.")
    env = {k: os.environ[k] for k in ("PATH", "HOME", "DOCKER_CONFIG") if k in os.environ}
    try:
        def docker(*argv, data=""):
            return subprocess.run(["docker", *argv], input=data, capture_output=True, text=True, cwd="/",
                                  env=env, timeout=180, check=True).stdout.strip()
        host = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
        if not host.startswith("unix:///"):
            raise RuntimeError("Use a local Docker socket.")
        return docker("compose", "--env-file", os.devnull, "-p", cfg["project"], "-f", "-", *args,
                      data=json.dumps(composition(cfg)))
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(message) from None


def port(cfg):
    address = compose(cfg, "port", "db", "5432")
    match = re.fullmatch(r"127\.0\.0\.1:(\d{1,5})", address)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise RuntimeError("Expected a loopback-only database port.")
    return int(match[1])


def connect(cfg, number, *, reader):
    return psycopg.connect(host="127.0.0.1", port=number, dbname="memini",
                           user="brain_reader" if reader else "postgres",
                           password=cfg["reader" if reader else "password"],
                           connect_timeout=5, autocommit=True)


def index(root, args):
    if args.action == "stop-index":
        cfg = config(root)
        compose(cfg, "stop", "db")
        (root / "vector.active").unlink(missing_ok=True)
        return {"mode": "lexical", "volume": "retained"}
    if not importlib.util.find_spec("sentence_transformers"):
        raise RuntimeError("Install the embeddings extra before running local index.")
    cfg = config(root, create=True, image=args.image)
    compose(cfg, "up", "-d", "--wait", "db")
    try:
        with connect(cfg, port(cfg), reader=False) as db:
            with db.transaction():
                if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='brain_reader'").fetchone():
                    db.execute(sql.SQL("CREATE ROLE brain_reader LOGIN PASSWORD {}").format(sql.Literal(cfg["reader"])))
                install_schema(db)
            result = reconcile(db, LocalStore(root, "wiki"), Encoder())
    except psycopg.Error:
        raise RuntimeError("Local index update failed. Check the database and installed schema.") from None
    marker = root / "vector.active"
    if not marker.exists():
        _write(root, marker.name, b"1\n")
    return result


class VectorReader:
    def __init__(self, root):
        self.settings = config(root)
        self.encoder = Encoder()

    def query(self, op, args):
        if op == "embed":
            return {"profile": self.encoder.profile, "embedding": self.encoder.query(args)}
        try:
            with connect(self.settings, port(self.settings), reader=True) as db:
                if op == "context":
                    return db.execute("SELECT public.brain_context(%s,%s,%s,%s)",
                                      (args["p_path"], args["p_sha"], args["p_forget_hash"], args["p_limit"])).fetchone()[0]
                return db.execute("SELECT public.brain_recall(%s,%s,%s,%s,%s,%s,%s)",
                                  (args["p_query"], args["p_embedding"], args["p_limit"], args["p_context"],
                                   args["p_forget_hash"], args["p_profile"], Jsonb(args["p_filters"]))).fetchone()[0]
        except psycopg.Error:
            raise RuntimeError("Local search failed. Run memini local index.") from None
