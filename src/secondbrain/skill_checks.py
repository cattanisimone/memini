"""Local SkillEvaluator adapter. Only fixed labels and counts leave the scratch area."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZipFile

import yaml

VERSION = "1.5.0"
CLIENTS = ("codex", "claude-code")
CHECKS = "schema,pii,unicode,quality,harness"


def check_frontmatter(text):
    """Reject ambiguous YAML independently of the optional scanner and its score."""
    header, boundary, _ = text.removeprefix("---\n").partition("\n---\n")
    if not text.startswith("---\n") or not boundary:
        raise ValueError("Missing skill frontmatter")
    try:
        root = yaml.compose(header, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        raise ValueError("Invalid skill YAML") from None
    if not isinstance(root, yaml.MappingNode):
        raise ValueError("Expected skill metadata")
    seen = set()

    def visit(node):
        if id(node) in seen:
            return
        seen.add(id(node))
        if isinstance(node, yaml.MappingNode):
            keys = set()
            for key, value in node.value:
                if key.tag != "tag:yaml.org,2002:str" or key.value in keys:
                    raise ValueError("Duplicate or invalid skill metadata key")
                keys.add(key.value)
                visit(value)
        elif isinstance(node, yaml.SequenceNode):
            for value in node.value:
                visit(value)

    visit(root)


def summarize(report):
    """Ignore tool prose, file paths and snippets, including on incomplete scans."""
    if (report["version"] != VERSION or report["incomplete_scans"] or not report["results"]
            or report["overall_status"] not in ("passed", "failed")):
        raise ValueError("Incomplete evaluation")
    profiles = {client: set() for client in CLIENTS}
    for rows in report["harness_compatibility"].values():
        for row in rows:
            if row["harness"] in profiles:
                profiles[row["harness"]].add(row["status"])
    precedence = ("not_loaded", "degraded", "loads")
    if any(not states or not states.issubset(precedence) for states in profiles.values()):
        raise ValueError("Missing or unknown client verdict")
    clients = {c: min(states, key=precedence.index) for c, states in profiles.items()}
    findings = [f for result in report["results"] for f in result["findings"]]
    return {"version": VERSION, "status": "advisory" if report["overall_status"] == "failed"
            or any(v != "loads" for v in clients.values()) else "passed",
            "clients": clients, "errors": int(report["total_errors"]), "warnings": int(report["total_warnings"]),
            "heading": any(f["check_name"] == "body_heading" for f in findings),
            "duplicate": any(f["check_name"] == "duplicate_key" for f in findings)}


def scan(binary, target, scratch):
    """No provider environment, inherited stdin, package installation or agent execution."""
    binary = Path(binary)
    if not binary.is_absolute() or not binary.is_file():
        raise ValueError("Missing evaluator")
    out = scratch / "report"
    env = {"HOME": str(scratch), "TMPDIR": str(scratch), "UV_OFFLINE": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"}
    command = [str(binary), "validate", str(target), "--tiers", "1", "--no-llm",
               "--checks", CHECKS, "--harness", ",".join(CLIENTS), "-r", "json", "-o", str(out)]
    if sys.platform == "darwin":
        profile = """(version 1)(allow default)(deny network*)
        (deny file-read-data (require-all (subpath "/Users") (require-not (subpath (param "ENV")))))
        (deny file-write* (require-not (subpath (param "WORK"))))"""
        command = ["/usr/bin/sandbox-exec", "-D", f"ENV={binary.parent.parent.resolve()}",
                   "-D", f"WORK={scratch.resolve()}", "-p", profile, *command]
    result = subprocess.run(command, cwd=scratch, env=env, timeout=60, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode not in (0, 1):
        raise ValueError("Evaluation unavailable")
    path, = out.glob("skillevaluator-output-*.json")
    if path.stat().st_size > 8_000_000:
        raise ValueError("Oversized report")
    return summarize(json.loads(path.read_bytes()))


def evaluate(binary, name, text, references):
    """Copy the selected candidate, never the state folder, tests, receipts or upstream metadata."""
    try:
        if not re.fullmatch("[a-z0-9][a-z0-9-]{0,63}", name):
            raise ValueError("Invalid skill name")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            target = root / "skills" / name
            target.mkdir(parents=True)
            (target / "SKILL.md").write_text(text, encoding="utf-8")
            for key, value in references.items():
                if not re.fullmatch("[a-f0-9]{64}", key):
                    raise ValueError("Invalid reference")
                (target / "references").mkdir(exist_ok=True)
                (target / "references" / (key + ".md")).write_text(value, encoding="utf-8")
            return scan(binary, target, root)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
        return {"version": VERSION, "status": "unavailable"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Portable ZIP built without a workspace mapping")
    parser.add_argument("--binary", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, ZipFile(args.archive) as archive:
        root = Path(tmp).resolve()
        target = root / "plugin"
        if ".app.json" in archive.namelist():
            raise ValueError("Use a portable package")
        skills = [n for n in archive.namelist() if n.endswith("/SKILL.md")]
        if not skills:
            raise ValueError("Empty package")
        for path in skills:
            check_frontmatter(archive.read(path).decode())
        print("Checked YAML metadata for", len(skills), "packaged skills")
        if args.binary:
            archive.extractall(target)
            results = [evaluate(args.binary, Path(p).parent.name, archive.read(p).decode(), {}) for p in skills]
            try:
                results.append(scan(args.binary, target, root))
            except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
                results.append({"status": "unavailable"})
            for index, result in enumerate(results):
                label = Path(skills[index]).parent.name if index < len(skills) else "plugin"
                print(label, json.dumps(result, sort_keys=True))
                if result["status"] != "passed":
                    print("::warning::SkillEvaluator advisory for", label, result["status"])


if __name__ == "__main__":
    main()
