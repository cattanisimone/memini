"""Run paired offline memory checks. No command updates the reference in place."""
import argparse
import hashlib
import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

import memory_cases

HERE = Path(__file__).resolve().parent
BASELINE = HERE / "fixtures" / "memory_baseline.json"


def measure():
    checks, counts = defaultdict(dict), Counter()
    memory_cases.replay(checks, counts)
    suite = hashlib.sha256(Path(memory_cases.__file__).read_text(encoding="utf-8").encode()).hexdigest()
    return {"suite": suite, "checks": dict(checks), "counts": dict(counts)}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def flatten(report):
    checks = {(group, case): ok for group, cases in report["checks"].items() for case, ok in cases.items()}
    if not checks or any(type(ok) is not bool for ok in checks.values()):
        raise ValueError("Missing or non-boolean outcome")
    if any(type(n) is not int or n < 0 for n in report["counts"].values()):
        raise ValueError("Invalid resource count")
    return checks


def compare(before, after):
    old, new = flatten(before), flatten(after)
    if (before["suite"] != after["suite"] or old.keys() != new.keys()
            or before["counts"].keys() != after["counts"].keys()):
        raise ValueError("Incompatible replay. Run both revisions with the same cases and metrics.")
    gains = sorted(f"{g}/{c}" for (g, c) in old if new[g, c] and not old[g, c])
    losses = sorted(f"{g}/{c}" for (g, c) in old if old[g, c] and not new[g, c])
    return gains, losses


def summary(before, after):
    gains, losses = compare(before, after)
    lines = ["## Memory replay", "", f"Suite `{after['suite'][:12]}` · synthetic inputs, scripted model",
             "", "| Check | Reference | Current | Change |", "| --- | ---: | ---: | ---: |"]
    for group, cases in sorted(after["checks"].items()):
        old, new, n = sum(before["checks"][group].values()), sum(cases.values()), len(cases)
        lines.append(f"| {group} | {old}/{n} | {new}/{n} | {new-old:+} |")
    lines += ["", "| Resource | Reference | Current | Change |", "| --- | ---: | ---: | ---: |"]
    for name, new in sorted(after["counts"].items()):
        old = before["counts"][name]
        lines.append(f"| {name} | {old} | {new} | {new-old:+} |")
    remaining = sorted(f"{g}/{c}" for (g, c), passed in flatten(after).items() if not passed)
    for title, items in (("Gains", gains), ("Regressions", losses), ("Unmet targets", remaining)):
        lines += ["", f"**{title} ({len(items)})**", ""]
        lines.extend(f"- `{item}`" for item in items)
    return "\n".join(lines).rstrip() + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, default=BASELINE, help="another replay JSON")
    parser.add_argument("--output", type=Path, help="new report file, never overwrites")
    args = parser.parse_args()
    current = measure()
    reference = read(args.compare)
    print(summary(reference, current))
    if args.output:
        head = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=HERE.parent,
                              text=True, capture_output=True)
        current["revision"] = head.stdout.strip() if head.returncode == 0 else None
        with args.output.open("x", encoding="utf-8") as file:
            json.dump(current, file, indent=2, sort_keys=True)
            file.write("\n")
    # Passing against a weaker comparison must never bypass the committed floor.
    floor_losses = compare(read(BASELINE), current)[1]
    if floor_losses and args.compare != BASELINE:
        print("Regressions against the committed reference:", ", ".join(floor_losses))
    return int(bool(compare(reference, current)[1] or floor_losses))


if __name__ == "__main__":
    raise SystemExit(main())
