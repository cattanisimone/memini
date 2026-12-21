"""Synthetic exports, one explicit source per invocation."""
import json

from test_first_run import call


def test_catalog_is_per_instance_and_inert(call, tmp_path):
    root, other = tmp_path / "folder", tmp_path / "other"
    for folder in (root, other):
        call("setup", "--local", "--root", folder)
    cmd = ("collectors", "--root", root)
    states = call(*cmd, "list")["collectors"]
    assert {item["name"] for item in states} == {"text", "mail", "chatgpt", "whatsapp"}
    assert all(item["installed"] for item in states)
    assert not any(item["enabled"] for item in states)
    source = tmp_path / "selected.txt"
    source.write_text("Station Greenfinch")
    before = call("local", "--root", root, "status")
    call(*cmd, "run", "text", source, expected=1)
    call(*cmd, "enable", "text")
    assert not call(*cmd, "enable", "text")["changed"]
    preview = call(*cmd, "preview", "text", source)
    assert preview["characters"] > 0 and "Greenfinch" not in json.dumps(preview)
    assert call("local", "--root", root, "status") == before
    assert call(*cmd, "run", "text", source)["created"]
    assert not call(*cmd, "run", "text", source)["created"]
    assert call("local", "--root", root, "status")["wiki_sha"] == before["wiki_sha"]
    call("collectors", "--root", other, "run", "text", source, expected=1)
    assert call(*cmd, "disable", "text")["changed"]
    call(*cmd, "run", "text", source, expected=1)
    assert call("local", "--root", root, "dream")["episodes_examined"] == 1
    assert call("local", "--root", root, "search", "Greenfinch")["results"]


def test_bundled_mail_needs_explicit_activation_per_root(call, tmp_path):
    root, other = tmp_path / "station", tmp_path / "harbor"
    for folder in (root, other):
        call("setup", "--local", "--root", folder)
    cmd = ("collectors", "--root", root)
    local = ("local", "--root", root)
    message = tmp_path / "one.eml"
    message.write_text("Subject: Unpublished\nContent-Type: text/plain\n\nGoldfinch")
    before = call(*local, "status")
    call(*cmd, "run", "mail", message, expected=1)
    assert call(*cmd, "enable", "mail")["enabled"]
    states = call(*cmd, "list")["collectors"]
    assert [s["name"] for s in states if s["enabled"]] == ["mail"]
    preview = call(*cmd, "preview", "mail", message)
    assert not preview["saved"] and "Goldfinch" not in json.dumps(preview)
    call("collectors", "--root", other, "preview", "mail", message, expected=1)
    assert call(*local, "status") == before
    assert call(*cmd, "run", "mail", message)["created"]
    assert not call(*cmd, "run", "mail", message)["created"]
    call(*cmd, "disable", "mail")
    call(*cmd, "run", "mail", message, expected=1)
    assert call(*local, "dream")["episodes_examined"] == 1
    hit, = call(*local, "search", "Goldfinch")["results"]
    assert "Unpublished" not in call(*local, "fetch", hit["id"])["text"]


def test_selected_messages_only(call, tmp_path):
    root = tmp_path / "example"
    call("setup", "--local", "--root", root)
    cmd = ("collectors", "--root", root)
    def row(role, text, parent=None):
        return {"message": {"author": {"role": role}, "content": {"content_type": "text", "parts": [text]}},
                "parent": parent}
    nodes = {"a": row("user", "Goldfish"),
             "b": row("assistant", "Seahorse", "a"),
             "c": row("user", "Puffin", "b"),
             "d": row("user", "Unselected", "a")}
    nodes["e"] = row("user", "HiddenSystemContext", "c")
    nodes["e"]["message"]["metadata"] = {"is_visually_hidden_from_conversation": True}
    doc = {"mapping": nodes, "current_node": "e"}
    file = tmp_path / "one.json"
    call(*cmd, "enable", "chatgpt")
    for data in ([doc, doc], {"mapping": {"a": row("user", "cycle", "a")}, "current_node": "a"}):
        file.write_text(json.dumps(data))
        call(*cmd, "run", "chatgpt", file, expected=1)
    file.write_text(json.dumps(doc))
    assert call(*cmd, "run", "chatgpt", file)["created"]
    local = ("local", "--root", root)
    assert call(*local, "dream")["episodes_examined"] == 1
    hit, = call(*local, "search", "Goldfish")["results"]
    page = call(*local, "fetch", hit["id"])
    assert "Puffin" in page["text"] and "Seahorse" not in page["text"] and "Unselected" not in page["text"]
    assert "HiddenSystemContext" not in page["text"]


def test_only_regular_bounded_files_and_valid_flags(call, tmp_path):
    root = tmp_path / "notes"
    call("setup", "--local", "--root", root)
    cmd = ("collectors", "--root", root)
    before = call("local", "--root", root, "status")
    source = tmp_path / "chat.txt"
    source.write_text("X" * 12001)
    call(*cmd, "enable", "whatsapp")
    call(*cmd, "run", "whatsapp", source, expected=1)
    link = tmp_path / "alias.txt"
    link.symlink_to(source)
    source.write_text("A short excerpt")
    call(*cmd, "run", "whatsapp", link, expected=1)
    assert call("local", "--root", root, "status") == before
    assert call(*cmd, "run", "whatsapp", source)["created"]
    outside = tmp_path / "other"
    outside.write_text("keep")
    (root / "collector-text.json").symlink_to(outside)
    call(*cmd, "enable", "text", expected=1)
    call(*cmd, "disable", "text", expected=1)
    assert outside.read_text() == "keep"
    status = call("doctor", "--root", root, expected=1)
    assert status["checks"]["collectors"]["state"] == "fail"
