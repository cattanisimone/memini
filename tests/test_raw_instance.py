"""One immutable evidence layout per process. Never consult the operator environment."""
import os
import subprocess
import sys
import textwrap

import pytest


def probe(script, **values):
    env = {k:v for k,v in os.environ.items() if not k.startswith("BRAIN_")}
    return subprocess.run([sys.executable, "-c", textwrap.dedent(script)], env={**env, **values},
                          capture_output=True, text=True, timeout=15)


def test_paired_alias_and_profile_keep_the_original_evidence_identity():
    result = probe("""
        from secondbrain.raw_layout import raw_path_aliases, raw_write_path, legacy_raw_path, LAYOUT
        from secondbrain.ingest import ROOT, STATE
        from secondbrain.raw_monitor import source
        from secondbrain.extractors.framework import instance_id
        assert ROOT == "extractors/harbor-imports"
        for old, new, aliases in [
            (ROOT + "/chatgpt/log.md", "extractors/chatgpt/paired-export/log.md",
             {"extractors/chatgpt/daily/log.md"}),
            (STATE, "extractors/chatgpt/state.json", {"extractors/chatgpt/daily/import-state.json"}),
            ("extractors/claude-work-profile/" + "a"*64 + "/n.md",
             "extractors/claude/work/profile-2025-08-03/n.md", set())
        ]:
            assert raw_write_path(old, {}) == old
            assert raw_write_path(old, {LAYOUT:"marker"}) == new
            assert legacy_raw_path(new) == old and raw_path_aliases(new) == {old, new} | aliases
        assert source("extractors/chatgpt/paired-export/log.md") == "ChatGPT"
        assert source(new) == "Claude"
        try:
            instance_id("harbor-imports")
        except ValueError:
            pass
        else:
            raise AssertionError("an independent collector claimed the archive prefix")
    """, BRAIN_PAIRED_IMPORT_ID="harbor-imports", BRAIN_CLAUDE_PROFILE_MOVE="a"*64+"=2025-08-03")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("env", [
    {"BRAIN_PAIRED_IMPORT_ID": "chatgpt"}, {"BRAIN_PAIRED_IMPORT_ID": "../other"},
    {"BRAIN_PAIRED_IMPORT_ID": "claude-work-profile"}, {"BRAIN_PAIRED_IMPORT_ID": ""},
    {"BRAIN_CLAUDE_PROFILE_MOVE": "x=2025-01-01"},
    {"BRAIN_CLAUDE_PROFILE_MOVE": "b"*64+"=2025-02-29"},
])
def test_invalid_or_overlapping_layout_stops_before_reading_sources(env):
    result = probe("import secondbrain.raw_layout", **env)
    assert result.returncode != 0 and "ValueError" in result.stderr
