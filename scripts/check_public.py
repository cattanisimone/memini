"""Review staged Git objects and optionally local history. Never print matched values."""
import argparse
import hashlib
import os
import re
import subprocess
from pathlib import Path


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args])


RULES = {
    "home path": r"(?i)(?:/(?:Users|home)/|[a-z]:[\\/]+Users[\\/]+)(?!example-user(?![\w.-]))[\w.-]+",
    "email": r"(?i)[\w.+-]+@(?!\d+\.\d+\.\d+\b)(?!(?:[\w-]+\.)*(?:invalid|test|users\.noreply\.github\.com|example\.(?:org|com|net))\b)[\w-]+(?:\.[\w-]+)+",
    "credential": r"\b(?:gh[pousr]_|github_pat_|sk-(?:proj-|ant-)?|AIza|glc_|sb_secret_|ya29\.)[\w-]{20,}|-----BEGIN [\w ]*PRIVATE KEY-----\s+[A-Za-z0-9+/]{40,}",
    "tenant": r"(?i)\b[\w-]+\.(?:supabase\.co|grafana\.net|auth0\.com)\b",
}
PATTERNS = {name: re.compile(rule) for name, rule in RULES.items()}


def findings(text):
    for name, pattern in PATTERNS.items():
        if pattern.search(text):
            yield name
    if any(term.strip().casefold() in text.casefold() for term in
           os.getenv("MEMINI_PRIVATE_TERMS", "").splitlines() if term.strip()):
        yield "private term"


def inspect_tree(tree, reviewed):
    for record in git("ls-tree", "-rz", tree).split(b"\0"):
        if not record:
            continue
        meta, raw = record.split(b"\t", 1)
        mode, _, oid = meta.decode().split()
        path = raw.decode("utf8", "replace")
        label = "file " + hashlib.sha256(raw).hexdigest()[:10]
        for reason in findings(path):
            yield label, reason
        if mode not in {"100644", "100755"}:
            yield label, "link or external object"
            continue
        if oid in reviewed:
            continue
        reviewed.add(oid)
        data = git("cat-file", "blob", oid)
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            if any(k in data for k in (b"eXIf", b"tEXt", b"iTXt", b"zTXt")):
                yield label, "PNG metadata"
            continue
        try:
            text = data.decode()
        except UnicodeDecodeError:
            yield label, "unreviewed binary"
            continue
        if "\0" in text:
            yield label, "binary content"
        for reason in findings(text):
            yield label, reason


def audit(history):
    reviewed = set()
    yield from inspect_tree(git("write-tree").strip().decode(), reviewed)
    if history:
        if git("rev-parse", "--is-shallow-repository").strip() == b"true":
            yield "history", "incomplete clone"
        commits = git("rev-list", "--all").splitlines()
        if not commits:
            yield "history", "no commits"
        for commit in commits:
            oid = commit.decode()
            raw = git("cat-file", "commit", oid).decode("utf8", "replace")
            for reason in findings(raw):
                yield oid[:10], reason
            for line in raw.split("\n\n", 1)[0].splitlines():
                if line.startswith(("author ", "committer ")) and not re.search(
                    r"<[^<> ]+@(?:users\.noreply\.github\.com|example\.invalid)>", line
                ):
                    yield oid[:10], "non-neutral commit address"
            yield from inspect_tree(oid, reviewed)
        for ref in git("for-each-ref", "--format=%(refname) %(contents:subject)").splitlines():
            for reason in findings(ref.decode("utf8", "replace")):
                yield "reference", reason


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", action="store_true", help="also review all local refs and commits")
    args = parser.parse_args()
    os.chdir(Path(__file__).resolve().parents[1])
    issues = sorted(set(audit(args.history)))
    for label, reason in issues:
        print(label, reason)
    print(f"{len(issues)} finding(s). Review images, names and deployment details manually.")
    raise SystemExit(bool(issues))
