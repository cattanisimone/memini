"""One weekly decision. Public snapshots never receive private search terms or examples."""
import json
from pathlib import Path
import re
import subprocess
import tempfile

from . import skill_sources as sources
from .skill_evidence import digest

# References are bound into SKILL.md by hash. They cannot silently change after approval.
def render(name, parts, local=""):
    resources = {}
    primary = parts[0]
    title = " ".join(primary["description"].split())
    if not 1 <= len(title) <= 480:
        raise sources.Blocked("description")
    lines = ["---", "name: " + name, "description: " + json.dumps(title, ensure_ascii=False), "---", "",
             "Use only existing read permissions. Never change external state.", ""]
    if local:
        lines.extend(["## Local procedure", local.strip(), ""])
    for part in parts:
        body = part["body"]
        for rel, value in part["resources"].items():
            key = digest(value)
            resources[key] = value
            body = body.replace(rel, "references/" + key + ".md")
        key = digest(part["notice"])
        resources[key] = part["notice"]
        lines.extend(["## " + part["repo"] + " · " + part["path"], body, "",
                      "Adapted for read-only use from " + part["commit"] + ".",
                      "[" + part["license"] + " and notices](references/" + key + ".md)", ""])
    text = "\n".join(lines)
    if len(text.encode()) > 16000 or len(resources) > 10 or any(len(v.encode()) > 32000 for v in resources.values()):
        raise sources.Blocked("size")
    return text, {k: v for k, v in resources.items() if k in text}


def merge(base, local, remote):
    """Three-way line merge. Never select one side silently on conflict."""
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for i, body in enumerate((local, base, remote)):
            path = Path(tmp) / str(i)
            path.write_text(body)
            paths.append(path)
        result = subprocess.run(["git", "merge-file", "-p", *paths], cwd=tmp, timeout=10,
                                capture_output=True, text=True)
    if result.returncode or len(result.stdout.encode()) > 16000:
        raise sources.Blocked("conflict")
    return result.stdout


def instructions(text, files):
    # Legal notices are distributed with the skill but are never model instructions.
    for key, value in files.items():
        path = "references/" + key + ".md"
        if "and notices](" + path not in text:
            text += "\n" + path + "\n" + value
    return text


def package_files(folder, text, row, cfg):
    """Revalidate the pinned bundle against the exact policy at delivery time."""
    files = sources.assets(text, folder)
    if not row.get("origins"):
        if files:
            raise ValueError("Untracked external resources")
        return {}
    if (not cfg.get("curation", {}).get("enabled")
            or row.get("policy_hash") != digest(json.dumps(cfg.get("curation"), sort_keys=True))):
        raise ValueError("Registry policy changed")
    path = folder / "upstream.json"
    if path.is_symlink() or path.stat().st_size > 500000:
        raise ValueError("Invalid provenance")
    data = json.loads(path.read_bytes())
    parts = data["parts"]
    if (not 1 <= len(parts) <= 2 or [sources.pin(p) for p in parts] != row["origins"]
            or any(sources.fingerprint(p) != p["hash"] for p in parts)
            or not row.get("audited")):
        raise ValueError("Invalid provenance")
    if row["status"] == "ready" and (not all(sources.trusted(cfg, p) for p in parts)
                                    or cfg.get("mode") != "auto" or data.get("manual")):
        raise ValueError("External automatic release disabled")
    rebuilt, required = render(row["name"], parts, data["local"])
    if rebuilt != text or files != required:
        raise ValueError("External package drift")
    return files


def public_index(config, previous, catalog):
    if config.get("curation", {}).get("enabled") is not True:
        return None
    tracked = {p["repo"] for row in previous if row.get("status") in ("approved", "ready")
               and row.get("name") in catalog and row.get("content") == digest(catalog[row["name"]])
               for p in row.get("origins", [])}
    return sources.discover(config, tracked=tracked)


def prior(state, row):
    folder = state / "packages" / row["digest"]
    path = folder / "upstream.json"
    if path.is_symlink() or path.stat().st_size > 500000:
        raise sources.Blocked("drift")
    data = json.loads(path.read_bytes())
    if [sources.pin(p) for p in data["parts"]] != row["origins"]:
        raise sources.Blocked("drift")
    return data


def maintenance(state, cfg, indexes, catalog, previous, summary):
    """Refresh at most one changed managed package. Unavailable sources never imply removal."""
    active = {}
    for row in previous:
        if row.get("status") in ("approved", "ready") and row.get("origins") and row.get("name") in catalog:
            if row["content"] == digest(catalog[row["name"]]):
                active[row["name"]] = row
    if not active:
        return None
    attempts = {r.get("name"): i for i, r in enumerate(previous) if r.get("refresh")}
    checked = 0
    for name in sorted(active, key=lambda n: attempts.get(n, -1)):
        row = active[name]
        if name in cfg.get("protected", []):
            continue
        try:
            old = prior(state, row)
            if render(name, old["parts"], old["local"])[0] != catalog[name]:
                raise sources.Blocked("drift")
            parts = []
            for part in old["parts"]:
                repo, path = part["repo"], part["path"]
                if repo not in indexes:
                    raise sources.Blocked("unavailable")
                if indexes[repo]["commit"] == part["commit"]:
                    parts.append(part)
                    continue
                if checked >= 6:
                    return None
                checked += 1
                new = sources.load_part(indexes[repo], path)
                parts.append(new if new["hash"] != part["hash"] else part)
            if parts == old["parts"]:
                continue
            if any(t.casefold() in json.dumps(parts).casefold() for t in cfg.get("deny_terms", [])):
                raise sources.Blocked("restricted")
            base = render(name, old["parts"])[0]
            updated = render(name, parts)[0]
            combined = merge(base, catalog[name], updated)
            if combined != render(name, parts, old["local"])[0]:
                raise sources.Blocked("conflict")
            if any(r.get("digest") == digest("improve\n" + combined) and
                   r["status"] in ("failed", "rejected") for r in previous):
                continue
            return row, {**old, "parts": parts}
        except sources.FAILURES as exc:
            summary.setdefault("blocked_sources", []).append(
                {"name": name, "reason": str(exc) if isinstance(exc, sources.Blocked) else "unavailable"})
    return None


def audit(ask, task, parts):
    """External text gets a separate, tool-free review with no private episodes or catalog."""
    results = ask("audit", task=task, candidates=[
        {"id": i, "description": p["description"], "text": p["body"], "references": p["resources"]}
        for i, p in enumerate(parts)])
    flags = {v["id"]: v for v in results if isinstance(v, dict) and type(v.get("id")) is int}
    if len(flags) != len(results) or set(flags) != set(range(len(parts))):
        return []
    return [p for i, p in enumerate(parts)
            if all(flags[i].get(k) is True for k in ("safe", "specific", "relevant", "standalone"))]


def options(ask, cfg, task, plan, native, bounded, indexes, report, refresh=None):
    """Local matching only. Bound candidate count and expensive detail reads."""
    name = plan["name"]
    choices = []
    if refresh:
        parts = refresh["parts"]
        if audit(ask, task, parts) == parts:
            choices.append(refresh)
        return choices
    from .skill_extractor import RULES
    if bounded or any(step not in RULES for step in plan["steps"]):
        choices.append({"kind": "native", "text": native, "manual": not bounded})
    shortlist = sources.rank(indexes, task, name + " " + str(plan.get("keywords", ""))[:180])
    parts = []
    for repo, path in shortlist[:6]:
        try:
            part = sources.load_part(indexes[repo], path)
            if any(t.casefold() in json.dumps(part).casefold() for t in cfg.get("deny_terms", [])):
                raise sources.Blocked("restricted")
            if not any(p["body"] == part["body"] for p in parts):
                parts.append(part)
            if len(parts) == 2:
                break
        except sources.FAILURES as exc:
            report.setdefault("blocked_sources", []).append({"repo": repo, "path": path,
                "reason": str(exc) if isinstance(exc, sources.Blocked) else "unavailable"})
    if parts:
        approved = audit(ask, task, parts)
        for part in parts:
            if part not in approved:
                report.setdefault("blocked_sources", []).append(
                    {"repo": part["repo"], "path": part["path"], "reason": "audit"})
        parts = approved
    for part in parts:
        choices.append({"kind": "imported", "parts": [part], "local": "", "manual": False})
    if parts and (bounded or any(s not in RULES for s in plan["steps"])):
        local = native.split("Never change external state.\n", 1)[1].strip()
        choices.append({"kind": "adapted", "parts": parts[:1], "local": local, "manual": not bounded})
    if len(parts) == 2:
        choices.append({"kind": "composite", "parts": parts, "local": "", "manual": False})
    return choices


def compare(state, cfg, catalog, ask, task, plan, native, bounded, indexes, report, previous, refresh=None):
    """All candidates face the same held-out cases and the same three baseline trials."""
    from . import skill_extractor as worker
    name = plan["name"]
    choices = options(ask, cfg, task, plan, native, bounded, indexes, report, refresh)
    blocked = {r.get("digest") for r in previous if r["status"] == "rejected"}
    valid, controls = [], {}
    installed = dict(catalog)
    active = next((r for r in reversed(previous) if r.get("name") == name and name in catalog
                   and r.get("content") == digest(catalog[name]) and r.get("origins")
                   and r["status"] in ("ready", "approved")), None)
    if active:
        package = state / "packages" / active["digest"]
        installed[name] = instructions(catalog[name], sources.assets(catalog[name], package))
    report["comparison"] = []
    tests = None
    for choice in choices:
        parts = choice.get("parts", [])
        try:
            text, files = render(name, parts, choice["local"]) if parts else (choice["text"], {})
        except sources.Blocked:
            continue
        key = digest(plan["operation"] + "\n" + text)
        if key in blocked or catalog.get(name) == text:
            continue
        if sum(len(v) for k, v in catalog.items() if k != name) + len(text) > 64000:
            continue
        row = worker.evaluate(ask, name, task, instructions(text, files), installed, cfg.get("deny_terms", []),
                              controls=controls, cases=tests, refresh=bool(refresh))
        tests = row.pop("tests")
        pins = [sources.pin(p) for p in parts]
        report["comparison"].append({"kind": choice["kind"], "origins": pins, "passed": row["passed"],
            "scores": row["scores"]["candidate"], "improved": row["improved_cases"], "violations": row["violations"]})
        if row["passed"]:
            # Prefer direct reuse on equal results. No bonus for popularity or number of sources.
            automatic = not choice["manual"] and all(sources.trusted(cfg, p) for p in parts)
            if active and not refresh:
                # A switch of provider or loss of local edits is a separate owner decision.
                automatic = False
            score = (sum(row["scores"]["candidate"]), row["improved_cases"], choice["kind"] == "imported",
                     automatic, -len(text))
            valid.append((score, row, choice, text, files, key, automatic))
        elif "scores" not in report:
            report.update(row)
    if not valid:
        report["status"] = "failed" if report["comparison"] else "insufficient"
        return
    _, result, choice, text, files, key, automatic = max(valid, key=lambda v: v[0])
    parts = choice.get("parts", [])
    report.update(result, kind=choice["kind"], origins=[sources.pin(p) for p in parts],
                  digest=key, content=digest(text), audited=bool(parts),
                  policy_hash=digest(json.dumps(cfg["curation"], sort_keys=True)))
    managed = name not in catalog or any(r.get("name") == name and r.get("content") == report["base"]
                and r["status"] in ("ready", "approved") for r in previous)
    if cfg["mode"] == "auto" and automatic and managed and name not in cfg.get("protected", []):
        report["status"] = "ready"
    else:
        report["status"] = "review"
    folder = state / "packages" / key
    worker.atomic(folder / "SKILL.md", text)
    if parts:
        worker.save(folder / "upstream.json", choice)
        for h, data in files.items():
            worker.atomic(folder / "references" / (h + ".md"), data)
        package_files(folder, text, report, cfg)
    worker.save(folder / "tests.json", tests)
    worker.finish_package(folder, report, text, files)
