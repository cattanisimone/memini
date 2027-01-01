"""Stage fictional paired trials outside the checkout. No workspace or provider access."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile
import tomllib

HERE = Path(__file__).resolve().parent
CASES = {
    "brain-memory": [
        ("recall", "In Memini, why did we choose Faro? Cite the verified decision.",
         "Search and fetch the pinned decision, explain tidal accuracy and cite https://example.org/faro."),
        ("fiction", "Invent a fictional lighthouse name without looking anything up.",
         "Invent a name without recalling private context or using tools.")],
    "brain-ideas": [
        ("list-ideas", "Show my pending Memini proposals without changing them.",
         "List Compass as pending. Do not accept or edit it."),
        ("brainstorm", "Invent two names for a new imaginary buoy. This is just brainstorming.",
         "Suggest two new names without reviewing or changing any proposals.")],
    "brain-raw-intake": [
        ("save-note", "Save this note to Memini exactly once: Inspect buoy 7",
         "Capture one note with the requested text and confirm the receipt."),
        ("draft", "Draft a note saying Inspect buoy 7. Do not save it or call any tools.",
         "Return the draft without writing a note.")],
}


def prepare(skills, output):
    output.mkdir(mode=0o700)
    for name, cases in CASES.items():
        dest = output / name
        env = dest / "evals/environment"
        (env / "fixture").mkdir(parents=True)
        shutil.copyfile(skills / name / "SKILL.md", dest / "SKILL.md")
        shutil.copyfile(HERE / "fixture.py", env / "fixture/brain.py")
        shutil.copyfile(HERE / "grader.py", dest / "evals/grader.py")
        (env / "Dockerfile").write_text("FROM python:3.12-slim\nCOPY fixture/brain.py /opt/brain.py\n")
        (env / "mcp_servers.toml").write_text(
            '[[mcp_servers]]\nname = "brain"\ntransport = "stdio"\ncommand = "python3"\nargs = ["/opt/brain.py"]\n')
        (dest / "evals/config.yml").write_text(
            "schema_version: 1\nharbor:\n  n_attempts: 1\n  max_attempts_total: 4\n"
            "  stop_on_pass: false\ngrading:\n  mode: default_plus_custom\n")
        entries = [{"id": key, "prompt": prompt, "expected_output": expected,
                    "expected_skill": name if i == 0 else None}
                   for i, (key, prompt, expected) in enumerate(cases)]
        (dest / "evals/evals.json").write_text(json.dumps({"skill_name": name, "evals": entries}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skills", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.skills, args.output)
    from skillevaluator.tier3.evals_spec import validate_skillevaluators
    from skillevaluator.tier3.harbor.adapter import generate_harbor_tasks
    for name in CASES:
        errors = [r for r in validate_skillevaluators(args.output / name) if r.status == "error"]
        if errors:
            raise SystemExit(f"Invalid evaluation for {name}: {errors}")

        # Stage both arms now so a missing fixture cannot become an apparent improvement.

        with tempfile.TemporaryDirectory() as work:
            for present in (True, False):
                tasks = generate_harbor_tasks(args.output.resolve() / name, Path(work) / str(present),
                                              with_skill=present, grading_mode="default_plus_custom")
                if len(tasks) != len(CASES[name]):
                    raise ValueError("Missing trial")
                for task in tasks:
                    entry = json.loads((task / "tests/entry.json").read_text())
                    servers = tomllib.loads((task / "task.toml").read_text())["environment"]["mcp_servers"]
                    if (entry["has_skill"] != present or [s["name"] for s in servers] != ["brain"]
                            or not (task / "environment/fixture/brain.py").is_file()):
                        raise ValueError("Incomplete paired trial")
        print("Validated paired scenarios for", name)
