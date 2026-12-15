"""Page-scoped provenance. Nothing here opens a source repository."""
import pytest

from test_control_ui import atlas_reader, SHA, PIN, WIKI


def ref(key, episode, parent=None, *, line=2, **extra):
    ids = [episode] + ([parent] if parent else [])
    return {"id": key, "resource": PIN.split("#")[0] + f"#L{line}",
            "evidence_id": episode, "evidence_ids": ids, **extra}


def inspect(sources, text):
    reader = atlas_reader(sources, body=text)
    page = next(n for n in reader.graph()["nodes"] if n["pid"] == "a")
    assert "support" not in str(reader.graph())
    assert "support" not in reader.page_preview(SHA, page["id"])
    return reader.page_preview(SHA, page["id"], full=True)


def test_one_dated_choice_has_one_direct_reference_despite_inheritance():
    sources = [ref("a", "mcp/x/a"), ref("b", "mcp/x/b", line=3)]
    sources += [ref(f"unused{i}", f"mcp/x/{i}", line=5+i) for i in range(22)]
    data = inspect(sources, "# A\n- [decision] @valid[2025-03-01,) Book.[^a]\nOther.[^b]\n"
                   "[^a]: <" + sources[0]["resource"] + ">\n[^b]: <" + sources[1]["resource"] + ">")
    assert len(data["sources"]) == 24
    support = data["support"]
    assert support["direct"] == ["a", "b"]
    assert support["claims"] == [{"kind": "decision", "start": "2025-03-01", "end": None,
                                  "anchor": "a", "supersedes": None, "citations": ["a"]}]


def test_two_fragments_remain_separately_citable():
    data = inspect([ref("a", "doc"), ref("b", "doc", line=3)], "First.[^a] Second.[^b]")
    assert len(data["sources"]) == 2
    assert data["support"]["groups"] == [["a", "b"]]


def test_explicit_parent_resolves_once_even_with_two_distinct_claims():
    data = inspect([ref("a", "batch#C03"), ref("b", "batch#M02", "batch#C03", line=3),
                    ref("c", "batch#M03", "batch#C03", line=4), ref("d", "batch#C04", line=5)],
                   "Conversation.[^a] Choice.[^b] Deadline.[^c] Other.[^d]")
    assert data["support"]["groups"] == [["a", "b", "c"], ["d"]]
    assert data["support"]["unknown"] == []


@pytest.mark.parametrize("parents", [[], ["batch#C99"], ["other#C03"], ["batch#C03", "batch#C04"],
                                     ["batch#M01"], ["batch#C03bogus"]])
def test_unresolved_retellings_do_not_count_as_independent(parents):
    data = inspect([ref("a", "batch#C03"), ref("b", "batch#M01", line=3, evidence_ids=parents)],
                   "Original.[^a] Other.[^b]")
    assert data["support"]["groups"] == [["a"]]
    assert data["support"]["unknown"] == ["b"]


def test_same_origin_and_repeated_fingerprint_are_not_extra_votes():
    sources = [ref("a", "batch#C01", origin_ids=["chat-one"]),
               ref("b", "batch#C02", line=3, origin_ids=["chat-one"], fingerprint="content-test"),
               ref("c", "next#C13", line=4, fingerprint="content-test")]
    assert inspect(sources, "A.[^a][^b][^c]")["support"]["groups"] == [["a", "b", "c"]]


def test_wiki_premise_and_hidden_references_are_not_raw_support():
    wiki = {"id": "p", "resource": f"https://github.com/{WIKI}/blob/{SHA}/wiki/b.md"}
    data = inspect([wiki, ref("a", "mcp/x/a")], "See.[^p]\n<!-- [^a] -->\n"
                   "~~~\nExample.[^a]\n~~~\n    [^a]\n`[^a]`\n[^a]: <" + PIN + ">")
    assert data["support"]["direct"] == ["p"]
    assert data["support"]["groups"] == []
    assert data["support"]["premises"] == ["p"]


def test_conflicting_keys_and_mismatched_definition_are_not_resolved():
    sources = [ref("a", "mcp/x/a"), ref("a", "mcp/x/b", line=3), ref("c", "mcp/x/c", line=4)]
    support = inspect(sources, "Choice.[^a][^c][^missing]\n[^c]: <" + PIN + ">")["support"]
    assert support["groups"] == []
    assert support["unknown"] == ["a", "c", "missing"]


def test_conflicting_parent_or_cycle_cannot_confirm_a_summary():
    for parent in (ref("a", "batch#C03", "batch#M01"),
                   ref("a", "batch#C03", origin_ids=["chat-x", "chat-y"])):
        sources = [parent, ref("b", "batch#M01", "batch#C03", line=3)]
        data = inspect(sources, "Original.[^a] Summary.[^b]")
        assert data["support"]["unknown"] == ["a", "b"]
        assert not data["support"]["groups"]


def test_repeated_pin_keeps_both_labels_without_duplicate_link():
    data = inspect([ref("a", "doc"), ref("b", "doc")], "One.[^a] Two.[^b]")
    pin, = data["sources"]
    assert pin["keys"] == ["a", "b"]
    assert data["support"]["groups"] == [["a", "b"]]


def test_missing_origin_keeps_a_valid_pin_but_no_vote():
    pin = {"id": "missing", "resource": PIN}
    support = inspect([pin], "- [decision] @valid[2025-03-01,) Wait.[^missing][^bad]\n"
                      f"[^missing]: <{PIN}>")["support"]
    assert support["unknown"] == ["missing", "bad"]
    assert support["unresolved"] == ["bad"]
    assert support["groups"] == []
