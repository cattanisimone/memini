"""Resolve stable raw evidence paths after the provider directory migration."""

import re

LAYOUT = "sources/path-layout.json"
CHATGPT_DAILY = "extractors/chatgpt/daily/"
CHATGPT_PAIRED = "extractors/chatgpt/paired-export/"
CHATGPT_IMPORT_STATE = CHATGPT_DAILY + "import-state.json"
CHATGPT_PRIOR_STATE = "extractors/chatgpt/state.json"
# The paired importer uses the first 32 hex digits of its batch fingerprint.
# The scheduled extractor uses timestamp IDs in the same dated tree.
IMPORTED_BATCH = re.compile(r"\d{4}/\d{2}/\d{2}/[0-9a-f]{32}/")
# Importer manifests and receipts retain their original logical paths. Their
# bytes must compare equal when an owner retries an already published export.
MOVED_PATHS = (
    ("extractors/memini-imports/chatgpt/",
     CHATGPT_PAIRED),
    ("extractors/memini-imports/state.json",
     CHATGPT_PRIOR_STATE),
    ("extractors/account-dumps/chatgpt/",
     "extractors/chatgpt/account-export/"),
    ("extractors/chatgpt-manual/",
     "extractors/chatgpt/manual/"),
    ("extractors/account-dumps/claude/",
     "extractors/claude/personal/account-export/"),
    ("extractors/claude/account-export/",
     "extractors/claude/personal/account-export/"),
    ("extractors/claude-ai/",
     "extractors/claude/conversation-export/"),
)


def _translated(path, source_index):
    for pair in MOVED_PATHS:
        source, target = pair[source_index], pair[1 - source_index]
        if path == source or (source.endswith("/") and path.startswith(source)):
            return target + path[len(source):]
    return path


def _consolidated_chatgpt_path(path):
    if path == CHATGPT_PRIOR_STATE:
        return CHATGPT_IMPORT_STATE
    if path.startswith(CHATGPT_PAIRED):
        return CHATGPT_DAILY + path.removeprefix(CHATGPT_PAIRED)
    return path


def _prior_layout_path(path):
    if path == CHATGPT_IMPORT_STATE:
        return CHATGPT_PRIOR_STATE
    if path.startswith(CHATGPT_DAILY):
        relative = path.removeprefix(CHATGPT_DAILY)
        if IMPORTED_BATCH.match(relative):
            return CHATGPT_PAIRED + relative
    return path


def legacy_raw_path(path):
    return _translated(_translated(_prior_layout_path(path), 0), 1)


def raw_path_aliases(path):
    prior = _translated(_prior_layout_path(path), 0)
    return {path, prior, _consolidated_chatgpt_path(prior)} | {
        old + prior[len(new):]
        for old, new in MOVED_PATHS
        if prior == new or (new.endswith("/") and prior.startswith(new))
    }


def raw_write_path(path, files):
    # Each migration marker is committed with the moved tree. Older revisions
    # still accept writes at the paths they already contain.
    routed = _translated(path, 0) if LAYOUT in files else path
    return _consolidated_chatgpt_path(routed) if CHATGPT_IMPORT_STATE in files else routed
