"""Create or resume the two private Git stores. Use gh authenticated as their owner."""
import argparse
import base64
import json
import re
import subprocess
import sys
from urllib.parse import quote

RAW_NOTE = """# Raw evidence

MCP captures and independent extractors publish here. Each writer owns its own
prefix. Store references to attachments, never the originals. Do not copy
credentials into evidence. This repository is private.
"""
WIKI_PAGE = """---
id: wiki-index
title: Memini
type: index
sources: []
---
# Memini

The Dreamer maintains the pages and navigation in this wiki.
"""
STORES = {
    "memini-raw": {"mcp/README.md": RAW_NOTE},
    "memini-wiki": {"wiki/index.md": WIKI_PAGE,
                         ".brain/forget.json": '{"version":1,"entries":[]}\n'},
}


class GithubFailure(RuntimeError):
    def __init__(self, process):
        self.not_found = "(HTTP 404)" in process.stderr
        super().__init__(process.stderr.strip() or "GitHub request failed")


def api(endpoint, *, method="GET", body=None):
    args = ["gh", "api", "--method", method, endpoint]
    if body is not None:
        args += ["--input", "-"]
    result = subprocess.run(args, input=json.dumps(body) if body is not None else None,
                            text=True, capture_output=True, check=False)
    if result.returncode:
        raise GithubFailure(result)
    return json.loads(result.stdout) if result.stdout else None


def lookup(endpoint):
    try:
        return api(endpoint)
    except GithubFailure as error:
        if error.not_found:
            return None
        raise


def bootstrap(owner, *, raw_name="memini-raw", wiki_name="memini-wiki"):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", owner):
        raise ValueError("invalid GitHub user login")
    names = (raw_name, wiki_name)
    if any(not re.fullmatch(r"[a-zA-Z0-9._-]{1,100}", name) or name in (".", "..") for name in names):
        raise ValueError("invalid GitHub repository name")
    if raw_name.casefold() == wiki_name.casefold():
        raise ValueError("Raw and Wiki must use different repositories")
    if api("user")["login"].casefold() != owner.casefold():
        raise ValueError("sign in with gh as the specified repository owner")
    stores = {raw_name: STORES["memini-raw"], wiki_name: STORES["memini-wiki"]}
    for name, seeds in stores.items():
        repo = f"repos/{owner}/{name}"
        metadata = lookup(repo)
        created = metadata is None
        if created:
            metadata = api("user/repos", method="POST",
                           body={"name": name, "private": True, "auto_init": True,
                                 "has_wiki": False, "has_projects": False})
        if not metadata["private"] or metadata["owner"]["login"].casefold() != owner.casefold():
            raise ValueError(f"{name} must be a private repository owned by {owner}")
        if created and metadata["default_branch"] != "main":
            old_branch = quote(metadata["default_branch"], safe="")
            api(f"{repo}/branches/{old_branch}/rename", method="POST", body={"new_name": "main"})
            metadata = api(repo)
        if metadata["default_branch"] != "main":
            raise ValueError(f"{name} uses {metadata['default_branch']!r}; expected main")
        for path, content in seeds.items():
            endpoint = f"{repo}/contents/{quote(path)}"
            if lookup(endpoint + "?ref=main") is not None:
                continue
            api(endpoint, method="PUT", body={
                "branch": "main", "message": f"Initialize {path}",
                "content": base64.b64encode(content.encode()).decode("ascii"),
            })
        print(f"https://github.com/{owner}/{name} (private, main)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", required=True)
    try:
        bootstrap(parser.parse_args().owner)
    except (OSError, RuntimeError, ValueError) as exc:
        sys.exit(str(exc))
