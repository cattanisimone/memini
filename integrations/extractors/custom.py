"""Fictional, offline adapter. Register trusted Python here, outside instance YAML."""
from secondbrain.extractors.framework import Evidence, instant
from secondbrain.extractors.runner import main


def read_station(spec, start, end, old):
    if spec.options != {"station": "north"}:
        raise ValueError("Unknown station")
    # Replace the fixture with a read-only client. Use start/end for incremental sources.
    revision = "v1"
    if old.get("revision") == revision:
        return [], {"revision": revision}
    row = Evidence("north-1", revision, instant("2026-03-07T06:00:00Z"),
                   "survey:station/north", "status", "The northern station is ready.")
    return [row], {"revision": revision}


if __name__ == "__main__":
    raise SystemExit(main(adapters={"station": ("custom", read_station)}))
