"""Private, discardable hints to diversify optional idle review slots."""
import hashlib
import json
import os
import re
import tempfile
import time

from .dreamer_policy import NAV, STATE, TODO_INDEX, digest


def scope(raw, raw_sha, wiki, files, page_limit, body_limit, writers):
    # The checkpoint moves the cursor every pass. Navigation is regenerated
    # and is never part of a review window. Invalidate on any other edit.
    blobs = sorted((p, b) for p, b in files.items() if p not in {NAV, TODO_INDEX, STATE})
    inputs = [1, raw.repo, raw_sha, wiki.repo, blobs, page_limit, body_limit, sorted(writers),
              os.getenv("BRAIN_PROJECT_EXCLUDE_REPOS"), os.getenv("BRAIN_PROJECT_GITHUB_APP_ID")]
    return hashlib.sha256(json.dumps(inputs, separators=(",", ":")).encode()).hexdigest()


def read(path, key):
    """Cold start on expired, foreign, malformed or unreadable notes."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
            return []
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or data.get("scope") != key:
            return []
        batches = data.get("covered")
        if not isinstance(batches, list) or len(batches) > 3:
            return []
        recent = []
        for batch in batches:
            if not isinstance(batch, dict) or type(batch.get("at")) is not int:
                return []
            seen = batch.get("pages")
            if not isinstance(seen, list) or len(seen) > 16 or not all(
                    isinstance(p, str) and re.fullmatch("[0-9a-f]{64}", p) for p in seen):
                return []
            if 0 <= time.time() - batch["at"] < 7 * 86400:
                recent.append({"at": batch["at"], "pages": seen})
        return recent
    except (OSError, ValueError, RecursionError):
        return []


def save(path, key, batches, rows):
    """Only call after a successful pass. A cache miss must never retry a publication."""
    tmp = None
    try:
        if not rows:
            path.unlink(missing_ok=True)
            return
        batch = {"at": int(time.time()), "pages": [digest(row["path"]) for row in rows if row["editable"]]}
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as handle:
            tmp = handle.name
            json.dump({"scope": key, "covered": [*batches[-2:], batch]}, handle)
        os.replace(tmp, path)
    except OSError:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
