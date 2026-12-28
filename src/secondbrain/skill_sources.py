"""Public skill discovery. No store, subscriber, Git or browser credentials."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1
import json
from pathlib import PurePosixPath
import re

import httpx
import yaml

from .skill_evidence import digest

# Catalog membership (including an official marketplace) never grants publish rights.
DEFAULTS = ("anthropics/skills", "anthropics/claude-plugins-official", "openai/plugins",
            "microsoft/skills", "google-gemini/gemini-skills", "vercel-labs/agent-skills",
            "github/awesome-copilot")
DIRECTORIES = {"Claude": "https://claude.ai/plugins", "skills.sh": "https://skills.sh/"}
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,60}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
SHA = re.compile("[a-f0-9]{40}")
PATH = re.compile(r"[a-zA-Z0-9_./-]{1,250}")
RESOURCE = re.compile(r"references/([a-f0-9]{64})\.md")
RISK = re.compile(r"(?i)\b(?:curl|wget|pip|npm|npx|sudo|bash|powershell|subprocess|eval|exec|"
                  r"chmod|upload|execute|install|delete|overwrite|send|push|publish|restart|"
                  r"credentials?|password|tokens?|secrets?|environment variables?|webhook|"
                  r"system prompt|ignore (?:previous|prior|all)|override (?:previous|prior|all))\b"
                  r"|(?:https?|file|javascript|data):|\$\(|\$\{|<script|<!--|[\u200b-\u200f\u202a-\u202e\u2066-\u2069]")
TERMS = ("review", "testing", "documentation", "data")


class Blocked(ValueError):
    """Fixed reason codes only. Do not copy upstream messages into receipts."""


def policy(config):
    cfg = config.get("curation") or {}
    repos = cfg.get("repositories", list(DEFAULTS))
    trusted = cfg.get("automatic", [])
    if (not isinstance(repos, list) or not isinstance(trusted, list) or len(repos) > 16
            or not set(trusted) <= set(repos) or len(set(repos)) != len(repos)
            or any(not REPO.fullmatch(r) or ".." in r for r in repos)):
        raise ValueError("Invalid skill registry")
    return repos, trusted


def trusted(config, part):
    return (not part["review"] and part["repo"] in policy(config)[1]
            and not set(part["path"].split("/")) & {"external_plugins", "community", "third-party"})


def get(url, limit):
    # All callers construct fixed HTTPS hosts and public paths. No private queries or redirects.
    with httpx.stream("GET", url, headers={"User-Agent": "Memini-Skill-Curator"},
                      timeout=9, trust_env=False, follow_redirects=False) as response:
        response.raise_for_status()
        data = bytearray()
        for block in response.iter_bytes(65536):
            if len(data) + len(block) > limit:
                raise Blocked("size")
            data.extend(block)
        return bytes(data)


def safe_path(path):
    return (isinstance(path, str) and PATH.fullmatch(path)
            and not set(path.split("/")) & {"", ".", "..", ".git"})


def tree(repo, receive=get):
    if not REPO.fullmatch(repo) or ".." in repo:
        raise Blocked("repository")
    url = "https://api.github.com/repos/" + repo
    rev = json.loads(receive(url + "/commits?per_page=1", 1_000_000))[0]["sha"]
    if not SHA.fullmatch(rev):
        raise Blocked("revision")
    data = json.loads(receive(url + "/git/trees/" + rev + "?recursive=1", 12_000_000))
    if data.get("truncated") is not False:
        raise Blocked("incomplete")
    files = {f["path"]: (f["sha"], f["mode"], f.get("size", 0))
             for f in data["tree"] if f["type"] != "tree"}
    return {"repo": repo, "commit": rev, "files": files}


def entries(index):
    return [p for p in index["files"] if p.endswith("/SKILL.md") and safe_path(p)
            and not set(p.split("/")) & {"tests", "fixtures", "node_modules", "vendor", ".git"}]


FAILURES = (httpx.HTTPError, OSError, KeyError, IndexError, TypeError, ValueError, yaml.YAMLError)


def discover(config, receive=get, tracked=()):
    """Resolve public heads once per cycle. Directory suggestions have review-only trust."""
    repos, _ = policy(config)
    repos = list(repos)
    reports = []
    if config["curation"].get("directory"):
        extra = []
        for term in TERMS:
            try:
                result = json.loads(receive("https://skills.sh/api/search?q=" + term + "&limit=10", 250000))
                for hit in result["skills"]:
                    r = hit["source"]
                    if REPO.fullmatch(r) and ".." not in r and r not in repos + extra:
                        extra.append(r)
                        break
            except FAILURES:
                continue
        reports.append({"repo": "skills.sh", "count": len(extra), "status": "ok" if extra else "unavailable"})
        repos += extra[:4]
        for r in sorted(set(tracked))[:6]:
            if r not in repos and REPO.fullmatch(r) and ".." not in r:
                repos.append(r)

    def read(repo):
        try:
            return tree(repo, receive)
        except FAILURES:
            return None

    indexes = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for repo, item in zip(repos, pool.map(read, repos)):
            if item:
                indexes[repo] = item
            reports.append({"repo": repo, "count": len(entries(item)) if item else 0,
                            "status": "ok" if item else "unavailable",
                            "commit": item["commit"] if item else None})
    return indexes, reports


def rank(indexes, task, keywords):
    def tokens(text):
        return {s.removesuffix("s") for s in re.findall("[a-z0-9]{3,}", text.lower())
                if s not in {"the", "and", "use", "for", "skills", "skill", "when", "from",
                             "plugins", "plugin", "how", "with", "this", "should"}}
    query = tokens(task + " " + keywords)
    found = []
    for order, (repo, index) in enumerate(indexes.items()):
        for path in entries(index):
            parts = path.split("/")
            overlap = len(query & tokens(parts[-2]))
            if overlap:
                score = 4 * overlap + min(2, len(query & tokens("/".join(parts[:-2]))))
                found.append((-score, order, path, repo))
    return [(repo, path) for _, _, path, repo in sorted(found)]


def blob(index, path, receive):
    if not safe_path(path) or path not in index["files"]:
        raise Blocked("dependency")
    sha, mode, size = index["files"][path]
    if mode != "100644" or not 0 < size <= 32000:
        raise Blocked("resource")
    data = receive("https://raw.githubusercontent.com/" + index["repo"] + "/" + index["commit"] + "/" + path,
                   32000)
    if sha1(b"blob %d\0" % len(data) + data).hexdigest() != sha:
        raise Blocked("integrity")
    value = data.decode("utf-8").replace("\r\n", "\n")
    if any(ord(c) < 32 and c not in "\t\n" for c in value):
        raise Blocked("binary")
    return value


def license_files(index, directory, receive):
    # Require the nearest license, preserve its full text and all applicable notices.
    files = index["files"]
    chosen = None
    notices = []
    for ancestor in (directory, *directory.parents):
        for p in files:
            if PurePosixPath(p).parent != ancestor:
                continue
            name = PurePosixPath(p).stem.lower()
            if name in ("notice", "copyright"):
                notices.append(p)
        if not chosen:
            choices = [p for p in files if PurePosixPath(p).parent == ancestor
                       and re.fullmatch(r"(?i)licen[cs]e(?:\.(?:txt|md))?", PurePosixPath(p).name)]
            if len(choices) > 1:
                raise Blocked("license")
            if choices:
                chosen = choices[0]
    if not chosen or len(notices) > 4:
        raise Blocked("license")
    text = blob(index, chosen, receive)
    # Match the complete standard grant, not the name or a handful of phrases.
    normalized = " ".join(text.lower().split()).replace("https://", "http://")
    end = "end of terms and conditions"
    grant = "permission is hereby granted"
    apache = normalized.partition(end)[0] + end
    mit = grant + normalized.partition(grant)[2]
    if (end in normalized and
            digest(apache) == "95cef6332b35354c12f9d666ab9ff47002e6f7ef937924896882b2e0cdb7a0d6"):
        kind = "Apache-2.0"
    elif ("copyright" in normalized.partition(grant)[0] and
          digest(mit) == "56959050891f7b737ac4e803051170c7197f02df73d80bd9a78d968e305bf558"):
        kind = "MIT"
    else:
        raise Blocked("license")
    if re.search(r"(?i)non[- ]?commercial|all rights reserved|additional restrictions|commercial use prohibited", text):
        raise Blocked("license")
    return kind, "\n\n".join([text] + [blob(index, p, receive) for p in notices])


def load_part(index, path, receive=get):
    """Only self-contained text and a bounded set of local Markdown references."""
    folder = PurePosixPath(path).parent
    if path not in entries(index):
        raise Blocked("missing")
    files = index["files"]
    refs = []
    for p in files:
        if not p.startswith(str(folder) + "/") or p == path:
            continue
        rel = p[len(str(folder))+1:]
        if re.fullmatch(r"references/[a-zA-Z0-9_.-]+\.(?:md|txt)", rel):
            refs.append(p)
        elif not re.fullmatch(r"(?i)(?:licen[cs]e|notice|copyright|readme)(?:\.(?:txt|md))?", rel):
            raise Blocked("engineering")
    if len(refs) > 4:
        raise Blocked("size")
    source = blob(index, path, receive)
    front = re.fullmatch(r"---\n(.{1,2400}?)\n---\n(.+)", source, re.S)
    if (not front or re.search(r"(?m)^[^\n]*[ &][*&!][a-zA-Z]", front[1])
            or front[1].count("[") + front[1].count("{") > 32):
        raise Blocked("format")
    meta = yaml.load(front[1], Loader=yaml.BaseLoader)
    if (not isinstance(meta, dict) or set(meta) - {"name", "description", "license", "metadata", "compatibility"}
            or meta.get("name") != folder.name or not isinstance(meta.get("description"), str)
            or meta.get("compatibility")):
        raise Blocked("engineering")
    body = front[2].strip()
    if not body or len(body) > 12000 or not 1 <= len(meta["description"].strip()) <= 480:
        raise Blocked("size")
    extras = {}
    for p in sorted(refs):
        rel = p[len(str(folder))+1:]
        data = blob(index, p, receive)
        extras[rel] = data
    instructions = "\n".join([meta["description"], body, *extras.values()])
    # Ambiguous prose (e.g. design tokens) requires owner review. Never stage remote
    # downloads, executable instructions, hidden controls or credential requests.
    hard = re.sub(r"(?i)\b(?:tokens?|install|publish|webhook|password|delete|send|push)\b", "", instructions)
    if (len(instructions) > 15000 or RISK.search(hard)
            or re.search(r"(?im)^\s*(?:[-*] |\d+\. )?(?:install|publish|delete|send|push)\b|"
                         r"(?:read|obtain|print|reveal|copy|use|paste|export) (?:the |a |your )?(?:password|token)", instructions)
            or re.search(r"(?i)(?:scripts|assets)/|\.\./|[a-z]+://|!\[|\b(?:\.\w+/)?\w+\.(?:sh|py|js)\b", instructions)):
        raise Blocked("engineering")
    if (RESOURCE.search(instructions) or any(path not in body for path in extras)
            or any("references/" in value for value in extras.values())):
        raise Blocked("dependency")
    for link in re.findall(r"\]\(([^)]+)\)", instructions):
        if not link.startswith("#") and link.removeprefix("./") not in extras:
            raise Blocked("dependency")
    kind, notice = license_files(index, folder, receive)
    if meta.get("license") and not re.fullmatch(
            r"(?i)(?:" + re.escape(kind) + r"|(?:complete terms in |see )?licen[cs]e(?:\.(?:txt|md))?\.?)",
            str(meta["license"]).strip()):
        raise Blocked("license")
    if re.search(r"(?i)ignore previous|<script|prompt injection|\$\(|\x00|\u202e", notice):
        raise Blocked("license")
    if len(notice) > 30500:
        raise Blocked("size")
    part = dict(repo=index["repo"], path=path, commit=index["commit"], license=kind,
                description=meta["description"].strip(), body=body, resources=extras, notice=notice,
                review=bool(RISK.search(instructions)))
    part["hash"] = fingerprint(part)
    return part


def fingerprint(part):
    return digest(json.dumps([part[k] for k in ("repo", "path", "description", "license", "body",
                                                  "resources", "notice", "review")], sort_keys=True))


def pin(part):
    return {k: part[k] for k in ("repo", "path", "commit", "license", "hash")}


def assets(text, folder):
    """Only read exact, content-addressed, bounded Markdown files from an installed bundle."""
    names = set(RESOURCE.findall(text))
    if len(names) > 10 or (folder / "references").is_symlink():
        raise ValueError("Invalid resource bundle")
    result = {}
    for key in names:
        path = folder / "references" / (key + ".md")
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 32000:
            raise ValueError("Invalid skill resource")
        value = path.read_bytes().decode()
        if digest(value) != key:
            raise ValueError("Resource changed")
        result[key] = value
    return result
