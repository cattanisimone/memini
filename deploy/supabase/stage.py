"""Prepare an isolated CLI project with runtime modules only."""
import argparse
from pathlib import Path
from shutil import copyfile

SOURCE = Path(__file__).resolve().parent
REPO = SOURCE.parents[1]


def stage(destination: Path):
    root = destination.resolve() / "supabase"
    if root.is_relative_to(REPO):
        raise ValueError("Choose a staging folder outside the checkout")
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    copyfile(SOURCE / "config.toml", root / "config.toml")
    shared = root / "functions/_shared/memini"
    shared.mkdir(parents=True)
    for name in ("mod.ts", "handler.mjs", "github.mjs", "ideas.mjs", "projects.mjs",
                 "retrieval.mjs", "search-shadow.mjs", "service.mjs", "util.mjs"):
        copyfile(REPO / "mcp" / name, shared / name)
    for name in ("memini-mcp/index.ts", "memini-mcp/native.ts",
                 "memini-e5/index.ts", "memini-e5/encoder.mjs"):
        target = root / "functions" / name
        target.parent.mkdir(exist_ok=True)
        text = (SOURCE / "functions" / name).read_text(encoding="utf-8")
        target.write_text(text.replace("../../../../mcp/mod.ts", "../_shared/memini/mod.ts"),
                          encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    stage(parser.parse_args().destination)
