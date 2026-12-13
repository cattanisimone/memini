"""Build the private ChatGPT workspace ZIP from a fixed set of repository files."""

import argparse
import io
import json
import os
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ("brain-memory", "brain-raw-intake", "brain-ideas")


def registered_id(value: str) -> str:
    app_id = value.removeprefix("plugin_")
    if not re.fullmatch(r"asdk_app_[A-Za-z0-9][A-Za-z0-9_-]*", app_id):
        raise argparse.ArgumentTypeError("Use the technical ID of the registered custom MCP connection.")
    return app_id


def build_plugin(root: Path, app_id: str | None = None) -> bytes:
    manifest = json.loads((root / "integrations/chatgpt-plugin/plugin.json").read_text(encoding="utf-8"))
    icon = "assets/second-brain-icon.png"
    files = {icon: (root / "src/secondbrain/ui/second-brain-icon.png").read_bytes()}
    if app_id is not None:
        manifest["extensions"]["com.openai"]["apps"] = "./.app.json"
        mapping = {"apps": {"brain": {"id": registered_id(app_id), "required": True}}}
        files[".app.json"] = json.dumps(mapping, indent=2).encode() + b"\n"
    files["plugin.json"] = json.dumps(manifest, indent=2).encode() + b"\n"
    for name in SKILLS:
        member = f"skills/{name}/SKILL.md"
        files[member] = (root / member).read_bytes()

    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for path, content in sorted(files.items()):
            entry = ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content, compress_type=ZIP_DEFLATED)
    return data.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new .zip file")
    parser.add_argument("--app-id", type=registered_id, help="registered Memini MCP connection ID")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".zip":
        parser.error("Choose a .zip output filename.")
    if args.output.resolve().is_relative_to(ROOT):
        parser.error("Choose an output path outside the repository.")
    data = build_plugin(ROOT, args.app_id)
    try:
        with open(args.output, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as target:
            target.write(data)
    except FileExistsError:
        parser.error("Output already exists. Choose a new filename.")
    print(args.output)


if __name__ == "__main__":
    main()
