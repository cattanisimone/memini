"""Replay tests for the publication boundary. Uses no hosted model or network."""
import hashlib
import json
import unittest
from contextlib import nullcontext, redirect_stdout
from io import StringIO
from unittest.mock import patch
from types import SimpleNamespace

from secondbrain import dreamer
from secondbrain.dreamer import run_once, run_pending
from secondbrain.dreamer_model import call_model, call_subscription
from secondbrain.dreamer_policy import FORGET, NAV, REDIRECTS, STATE, TODO_INDEX, markdown, packed, render
from secondbrain.gitstore import Conflict


class MemoryGit:
    def __init__(self, content=None, name="wiki"):
        self.repo = "example/" + name
        self.snapshots = [dict(content or {})]
        self.conflict = False
        self.histories = {}

    def head(self):
        return f"{len(self.snapshots):040x}"

    def snapshot(self, sha):
        return self.snapshots[int(sha, 16) - 1]

    def read(self, path, sha):
        return self.snapshot(sha)[path]

    def files(self, sha):
        return {p: hashlib.sha1(data).hexdigest() for p, data in self.snapshot(sha).items()}

    def history(self, path, limit=3, *, sha=None):
        return self.histories.get(path, [])[:limit]

    def commit(self, base, changes, message):
        if self.conflict or self.head() != base:
            raise Conflict("stale revision")
        snapshot = dict(self.snapshot(base))
        for path, data in changes.items():
            if data is None:
                snapshot.pop(path)
            else:
                snapshot[path] = data
        self.snapshots.append(snapshot)
        return self.head()


def capture(writer, key, payload, kind="note"):
    path = f"mcp/{writer}/{key}"
    return path + "/capture.json", packed({"version": 1, "kind": kind, "writer": writer,
                                           "payload": payload, "evidence_id": path})


def write(source, path="wiki/concepts/backup.md", pid="backup"):
    return {"op": "write", "path": path, "id": pid, "title": "Backup", "type": "concept",
            "body": "## Evidence\n\nReplicated weekly [^" + source + "].", "source_keys": [source]}


def derivation(payload):
    key = payload["episodes"][0]["source"]["id"]
    return {"actions": [write(key)]}


class DreamerTests(unittest.TestCase):
    def setUp(self):
        self.raw = MemoryGit(dict([capture("test", "one", "Replicated weekly")]), "raw")
        self.wiki = MemoryGit()

    def test_todo_status_keeps_one_page_and_refreshes_the_index(self):
        path = "wiki/todos/verify-backup.md"
        request = capture("owner", "task", "I want to verify the backup.")
        raw = MemoryGit(dict([request]), "raw")

        def propose(status, event_date):
            def model(payload):
                source = payload["episodes"][0]["source"]["id"]
                action = write(source, path, "todo-verify-backup")
                action.update(title="Verify the backup", type="todo", status=status,
                              status_date=event_date, body=f"## Status\n\n{status} [^{source}].")
                if payload["wiki_pages"]:
                    page = next(row for row in payload["wiki_pages"] if row["path"] == path)
                    self.assertTrue(page["editable"])
                    if status == "done":
                        self.assertEqual(page["status"], "open")
                        original = page["sources"][0]["id"]
                        action["source_keys"].append(original)
                        action["body"] += f"\n\nOriginal request [^{original}]."
                return {"actions": [action]}
            return model

        run_once(raw, self.wiki, model=propose("open", "2026-12-06"))
        _, first = markdown(self.wiki.read(TODO_INDEX, self.wiki.head()))
        self.assertIn("## Da fare\n\n- [Verify the backup](verify-backup.md)", first)
        _, nav = markdown(self.wiki.read(NAV, self.wiki.head()))
        self.assertIn("[Todo](todos/index.md)", nav)
        self.assertNotIn("Verify the backup", nav)

        completed = capture("owner", "done", "I verified the backup today.")
        raw.commit(raw.head(), dict([completed]), "completion")
        run_once(raw, self.wiki, model=propose("done", "2026-12-08"))
        completed_head = self.wiki.head()
        meta, _ = markdown(self.wiki.read(path, completed_head))
        self.assertEqual((meta["id"], meta["status"]), ("todo-verify-backup", "done"))
        self.assertEqual(len(meta["sources"]), 2)
        _, second = markdown(self.wiki.read(TODO_INDEX, completed_head))
        self.assertIn("## Completati\n\n- [Verify the backup](verify-backup.md)", second)
        self.assertIn("## Da fare\n\nNessuna voce.", second)

        older = capture("owner", "old-export", "Previous note: I plan to verify our backup.")
        raw.commit(raw.head(), dict([older]), "older evidence")
        with self.assertRaisesRegex(ValueError, "newer evidence"):
            run_once(raw, self.wiki, model=propose("open", "2026-12-07"))
        self.assertEqual(self.wiki.head(), completed_head)

        forget = capture("owner", "forget-task", {"paths": [path]}, kind="forget")
        raw.commit(raw.head(), dict([forget]), "forget")
        run_once(raw, self.wiki, writers={"owner"}, model=lambda _: self.fail("unexpected model call"))
        self.assertNotIn(path, self.wiki.files(self.wiki.head()))
        _, index = markdown(self.wiki.read(TODO_INDEX, self.wiki.head()))
        self.assertNotIn("Verify the backup", index)

    def test_classification_metadata_and_owner_override(self):
        path = "wiki/concepts/backup.md"
        expected = {"domain": ["technology/data-engineering", "technology/storage"],
                    "project": ["recovery"]}
        def create(payload):
            self.assertEqual(payload["classification_catalog"], {})
            action = write(payload["episodes"][0]["source"]["id"])
            action["classification"] = expected
            return {"actions": [action]}
        run_once(self.raw, self.wiki, model=create)
        meta, original = markdown(self.wiki.read(path, self.wiki.head()))
        self.assertEqual(meta["classification"], expected)
        self.assertIn("dreamer_classification_sha256", meta)
        changed = {"domain": ["technology/storage"], "purpose": ["reference"]}
        def reclassify(payload):
            page = next(row for row in payload["wiki_pages"] if row["path"] == path)
            self.assertEqual(page["classification"], expected)
            self.assertIn("technology/data-engineering", payload["classification_catalog"]["domain"])
            self.assertFalse(page["classification_owner_managed"])
            return {"actions": [{"op": "classify", "path": path, "id": "backup",
                                 "classification": changed}]}
        run_once(self.raw, self.wiki, model=reclassify)
        meta2, body = markdown(self.wiki.read(path, self.wiki.head()))
        self.assertEqual(meta2["classification"], changed)
        self.assertEqual(body, original)
        self.assertEqual(meta2["sources"], meta["sources"])
        self.assertEqual(meta2["dreamer_body_sha256"], meta["dreamer_body_sha256"])
        owner = {"domain": ["owner-category"]}
        meta2["classification"] = owner
        self.wiki.commit(self.wiki.head(), {path: render(meta2, body)}, "owner classification")
        def attempt_override(payload):
            page = next(row for row in payload["wiki_pages"] if row["path"] == path)
            self.assertTrue(page["classification_owner_managed"])
            return {"actions": [{"op": "classify", "path": path, "id": "backup",
                                 "classification": expected}]}
        run_once(self.raw, self.wiki, model=attempt_override)
        self.assertEqual(markdown(self.wiki.read(path, self.wiki.head()))[0]["classification"], owner)

    def test_classification_rejects_bad_values_and_unknown_pages(self):
        run_once(self.raw, self.wiki, model=derivation)
        path = "wiki/concepts/backup.md"
        base = self.wiki.head()
        for value in ({"domain": ["../secret"]}, {"domain": "technology"}, {"x": ["a//b"]}):
            with self.assertRaisesRegex(ValueError, "classification"):
                run_once(self.raw, self.wiki, model=lambda _: {"actions": [
                    {"op": "classify", "path": path, "id": "backup", "classification": value}]})
            self.assertEqual(self.wiki.head(), base)
        with self.assertRaisesRegex(ValueError, "classification"):
            run_once(self.raw, self.wiki, model=lambda _: {"actions": [
                {"op": "classify", "path": "wiki/missing.md", "id": "missing", "classification": {}}]})
        self.assertEqual(self.wiki.head(), base)

    def test_classify_existing_page_without_raw_citations(self):
        path = "wiki/concepts/manual.md"
        wiki = MemoryGit({path: render({"id": "manual"}, "# Manual notes")})
        raw = MemoryGit({}, "raw")
        run_once(raw, wiki, model=lambda _: {"actions": [
            {"op": "classify", "path": path, "id": "manual",
             "classification": {"domain": ["technology"]}}]})
        meta, body = markdown(wiki.read(path, wiki.head()))
        self.assertEqual(meta["classification"], {"domain": ["technology"]})
        self.assertEqual(body.strip(), "# Manual notes")
        self.assertNotIn("sources", meta)

    def test_snapshot_reuses_only_current_immutable_blobs(self):
        wiki = MemoryGit({"wiki/a.md": b"first", "wiki/b.md": b"second"})
        blobs = {}
        with patch.object(wiki, "read", wraps=wiki.read) as read:
            first = wiki.head()
            dreamer.wiki_snapshot(wiki, first, wiki.files(first), blobs)
            second = wiki.commit(first, {"wiki/a.md": None, "wiki/b.md": b"changed",
                                        "wiki/moved.md": b"first"}, "change")
            pages = dreamer.wiki_snapshot(wiki, second, wiki.files(second), blobs)
            self.assertEqual(read.call_count, 3)
            self.assertEqual(pages, {"wiki/b.md": ({}, "changed"), "wiki/moved.md": ({}, "first")})
            self.assertEqual(set(blobs.values()), {b"first", b"changed"})

    def test_publication_allows_concurrent_new_notes_but_rechecks_controls_and_edits(self):
        initial = self.raw.head()
        original = self.raw.files(initial)
        note, data = capture("trusted", "two", "Concurrent note")
        self.raw.commit(initial, {note: data}, "append")
        dreamer.pin_inputs(self.raw, initial, original, {"trusted"})
        control, data = capture("trusted", "forget", {}, kind="forget")
        self.raw.commit(self.raw.head(), {control: data}, "forget")
        with self.assertRaises(Conflict):
            dreamer.pin_inputs(self.raw, initial, original, {"trusted"})
        self.raw.commit(self.raw.head(), {control: None, next(iter(original)): b"changed"}, "edit")
        with self.assertRaises(Conflict):
            dreamer.pin_inputs(self.raw, initial, original, {"trusted"})

    def test_retry_supplies_a_requested_existing_page_in_full(self):
        target = "wiki/concepts/z.md"
        pages = {f"wiki/concepts/{name}.md": render({"id": name}, "# Existing")
                 for name in ("a", "b", "z")}
        wiki = MemoryGit(pages)
        attempts = []

        def propose(payload):
            offered = {p["path"] for p in payload["wiki_pages"] if p["editable"]}
            attempts.append(offered)
            return {"actions": [write(payload["episodes"][0]["source"]["id"], target, "z")]}

        run_pending(self.raw, wiki, page_limit=2, model=propose)
        self.assertNotIn(target, attempts[0])
        self.assertIn(target, attempts[1])
        self.assertEqual(len(attempts), 2)

    def test_retry_distinguishes_missing_source_from_occupied_destination(self):
        existing = "wiki/concepts/a.md"
        occupied = "wiki/concepts/z.md"
        missing = "wiki/concepts/missing.md"
        fresh = "wiki/concepts/fresh.md"
        for reason, source, destination in (
            ("missing_source", missing, fresh),
            ("occupied_destination", existing, occupied),
        ):
            with self.subTest(reason=reason):
                wiki = MemoryGit({
                    existing: render({"id": "a"}, "# Existing source"),
                    "wiki/concepts/b.md": render({"id": "b"}, "# Other page"),
                    occupied: render({"id": "z"}, "# Existing destination"),
                })
                base = wiki.head()
                attempts = []

                def propose(payload):
                    key = payload["episodes"][0]["source"]["id"]
                    attempts.append(key)
                    self.assertEqual(wiki.head(), base)
                    if len(attempts) == 1:
                        self.assertNotIn(occupied, {page["path"] for page in payload["wiki_pages"]})
                        return {"actions": [{**write(key, destination, "a"), "from": source}]}
                    feedback, = payload["validation_feedback"]
                    self.assertEqual(feedback["rule"], "invalid_move")
                    self.assertEqual(feedback["reason"], reason)
                    self.assertEqual(feedback["source_path"], source)
                    self.assertEqual(feedback["path"], destination)
                    return {"actions": [write(key, fresh, "fresh")]}

                result = run_pending(self.raw, wiki, page_limit=2, model=propose)
                self.assertEqual(result["episodes_examined"], 1)
                self.assertEqual(len(attempts), 2)
                self.assertEqual(attempts[0], attempts[1])
                self.assertEqual(wiki.read(existing, wiki.head()), wiki.read(existing, base))
                self.assertEqual(wiki.read(occupied, wiki.head()), wiki.read(occupied, base))
                self.assertIn(fresh, wiki.files(wiki.head()))

    def test_derivation_atomic_checkpoint_and_dry_run(self):
        result = run_once(self.raw, self.wiki, model=derivation, dry_run=True)
        self.assertIn("wiki/concepts/backup.md", result["changes"])
        self.assertEqual(len(self.wiki.snapshots), 1)
        result = run_once(self.raw, self.wiki, model=derivation)
        published = self.wiki.snapshot(result["wiki_sha"])
        meta, text = markdown(published["wiki/concepts/backup.md"])
        self.assertEqual(meta["sources"][0]["evidence_id"], "mcp/test/one")
        self.assertEqual(meta["sources"][0]["sha"], self.raw.head())
        self.assertIn("/blob/", text)
        self.assertIn("concepts/backup.md", published[NAV].decode())
        self.assertEqual(json.loads(published[STATE])["last_raw_sha"], self.raw.head())

    def test_live_captures_and_imports_take_turns_across_committed_passes(self):
        path = "extractors/archive/long.md"
        raw = MemoryGit({path: b"a" * 600}, "raw")
        observed = []

        def observe(payload):
            row = payload["episodes"][0]
            observed.append((row["source"]["path"], row["source"]["span"]))
            return {"actions": []}

        def step():
            run_once(raw, self.wiki, model=observe, batch_size=1, chunk_chars=256)

        step()  # Legacy checkpoint: only an extractor is pending.
        captures = dict(capture("owner", key, key) for key in ("first", "second"))
        raw.commit(raw.head(), captures, "new captures")
        for _ in range(4):
            step()
        first, second = sorted(captures)
        self.assertEqual([x[0] for x in observed], [path, first, path, second, path])
        self.assertEqual([span for p, span in observed if p == path], [[0, 256], [256, 512], [512, 600]])
        state = json.loads(self.wiki.read(STATE, self.wiki.head()))
        self.assertTrue(all(state["processed"][p]["offset"] == -1 for p in (path, first, second)))

    def test_scheduled_batch_size_counts_only_current_unfinished_files(self):
        raw = MemoryGit(dict(capture("owner", str(i), str(i)) for i in range(8)), "raw")
        capfiles = raw.files(raw.head())
        version = next(iter(capfiles.values())) + ":"
        first = next(iter(capfiles))
        processed = {first: {"version": version, "offset": -1}}
        self.assertEqual(4, dreamer.scheduled_batch_size(capfiles, {"processed": processed}))
        processed[first]["offset"] = 20
        self.assertEqual(8, dreamer.scheduled_batch_size(capfiles, {"processed": processed}))
        capfiles["extractors/example/file.md"] = "blob"
        self.assertEqual(4, dreamer.scheduled_batch_size(capfiles, {}))
        processed["extractors/example/file.md"] = {"version": "blob:", "offset": -1}
        self.assertEqual(8, dreamer.scheduled_batch_size(capfiles, {"processed": processed}))
        capfiles["extractors/example/manifest.json"] = "newmanifest"
        self.assertEqual(4, dreamer.scheduled_batch_size(capfiles, {"processed": processed}))

    def test_scheduled_cli_drains_more_than_one_model_batch(self):
        raw = MemoryGit(dict(capture("test", f"{i:02}", f"Evidence {i}") for i in range(20)), "raw")
        wiki = MemoryGit({"wiki/manual.md": b"# Manual\n\nOwner notes.\n"})
        calls = []

        def no_edits(_model, payload, _projects, _sources, _entries, *, graph):
            self.assertEqual(graph.sha, payload["wiki_commit"])
            calls.append([row["source"]["evidence_id"] for row in payload["episodes"]])
            return {"actions": []}, False

        output = StringIO()
        with (patch.object(dreamer.GitStore, "from_env", side_effect=[raw, wiki]),
              patch.object(dreamer.ProjectReader, "from_env", return_value=None),
              patch.object(dreamer, "model_actions", side_effect=no_edits),
              patch.object(dreamer, "local_lock", return_value=nullcontext()),
              redirect_stdout(output)):
            dreamer.main([])
        state = json.loads(wiki.read(STATE, wiki.head()))
        self.assertEqual([len(batch) for batch in calls], [8, 8, 4])
        self.assertEqual([item for batch in calls for item in batch],
                         [f"mcp/test/{i:02}" for i in range(20)])
        self.assertEqual(len(state["processed"]), 20)
        report = json.loads(output.getvalue())
        self.assertEqual(report["episodes_examined"], 20)
        self.assertEqual(report["wiki_sha"], wiki.head())
        self.assertEqual(report["mode"], "ingest")

    def test_drain_retries_read_only_edits_from_the_unchanged_checkpoint(self):
        read_only_path = "wiki/concepts/long.md"
        original = b"# Existing note\n\n" + b"x" * 800
        wiki = MemoryGit({read_only_path: original})
        discarded = "wiki/concepts/discarded.md"
        examined = []

        def propose(payload):
            examined.append(payload["episodes"][0]["source"]["id"])
            self.assertEqual(len(wiki.snapshots), 1)
            key = examined[-1]
            if len(examined) == 1:
                self.assertFalse(payload["wiki_pages"][0]["editable"])
                self.assertNotIn("validation_feedback", payload)
                return {"actions": [write(key, discarded, "discarded"),
                                    write(key, read_only_path, "long")]}
            feedback, = payload["validation_feedback"]
            self.assertEqual(feedback["rule"], "page_not_editable")
            self.assertEqual(feedback["path"], read_only_path)
            return {"actions": [write(key)]}

        result = run_pending(self.raw, wiki, model=propose, body_limit=256)
        self.assertEqual(len(examined), 2)
        self.assertEqual(examined[0], examined[1])
        self.assertEqual(result["episodes_examined"], 1)
        self.assertEqual(len(wiki.snapshots), 2)
        snapshot = wiki.snapshot(wiki.head())
        self.assertEqual(snapshot[read_only_path], original)
        self.assertNotIn(discarded, snapshot)
        self.assertIn("wiki/concepts/backup.md", snapshot)

    def test_dependencies_use_existing_ids_and_follow_cited_wiki_redirects(self):
        old = "wiki/concepts/retired.md"
        target = "wiki/concepts/current.md"
        history = {"id": "wiki-historical", "wiki_page_id": "retired", "path": old,
                   "resource": "https://github.com/example/wiki/blob/" + "a" * 40 + "/" + old}
        wiki = MemoryGit({
            REDIRECTS: packed({"version": 1, "paths": {old: target}}),
            target: render({"id": "current"}, "# Current page"),
            "wiki/concepts/notes.md": render({"id": "notes", "sources": [history]}, "# Notes"),
        })

        def propose(_payload):
            action = write(history["id"])
            action["depends_on"] = ["guess", "notes"]
            return {"actions": [action]}

        run_once(self.raw, wiki, model=propose)
        meta, body = markdown(wiki.read("wiki/concepts/backup.md", wiki.head()))
        self.assertEqual(meta["depends_on"], ["current", "notes"])
        self.assertIn(history["resource"], body)

    def test_draining_resumes_from_last_published_pass_after_a_provider_error(self):
        raw = MemoryGit(dict(capture("test", str(i), f"Evidence {i}") for i in range(6)), "raw")

        def fail_on_second_pass(payload):
            if payload["episodes"][0]["source"]["evidence_id"] == "mcp/test/4":
                raise RuntimeError("model unavailable")
            return {"actions": []}

        with self.assertRaisesRegex(RuntimeError, "model unavailable"):
            run_pending(raw, self.wiki, model=fail_on_second_pass)
        state = json.loads(self.wiki.read(STATE, self.wiki.head()))
        self.assertEqual(len(state["processed"]), 4)

        resumed = []
        def no_edits(payload):
            resumed.extend(row["source"]["evidence_id"] for row in payload["episodes"])
            return {"actions": []}

        outcome = run_pending(raw, self.wiki, model=no_edits)
        self.assertEqual(resumed, ["mcp/test/4", "mcp/test/5"])
        self.assertEqual(outcome["episodes_examined"], 2)

    def test_agent_has_no_arbitrary_write_or_unknown_citations(self):
        def escape(payload):
            return {"actions": [write("invented", "../../raw/secret.md")]}
        with self.assertRaises(ValueError):
            run_once(self.raw, self.wiki, model=escape)
        with self.assertRaises(ValueError):
            run_once(self.raw, self.wiki, model=lambda _: {"actions": [write("invented")]})
        self.assertEqual(len(self.wiki.snapshots), 1)

    def test_publication_conflict_changes_neither_pages_nor_checkpoint(self):
        self.wiki.conflict = True
        with self.assertRaises(Conflict):
            run_once(self.raw, self.wiki, model=derivation)
        self.assertEqual(len(self.wiki.snapshots), 1)

    def test_context_is_bounded_to_the_same_extracted_episode(self):
        base = "extractors/memini-imports/chatgpt/2026/01/01/context"
        path = base + "/conversations_fixture.md"
        first = "## C01 Project\n" + "a" * 245 + "Jack Forecast " + "b" * 2000 + "\n"
        second = "## C02 Unrelated\nOTHER_EPISODE\n"
        manifest = {"export_id": "context", "documents": [{"path": path, "evidence_id": "context#conversations"}]}
        raw = MemoryGit({path: (first + second).encode(), base + "/manifest.json": packed(manifest)}, "raw")
        observed = []
        def model(payload):
            observed.extend(payload["episodes"])
            return {"actions": []}
        for _ in range(2):
            run_once(raw, self.wiki, model=model, chunk_chars=256, batch_size=1)
        self.assertEqual(len(observed), 2)
        self.assertEqual(observed[0]["source"]["evidence_id"], "context#C01")
        self.assertEqual(observed[0]["text"], first[:256])
        self.assertEqual(observed[0]["context_after"], first[256:1756])
        self.assertEqual(observed[1]["context_before"], first[:256])
        self.assertEqual(observed[1]["source"]["span"], [256, 512])
        for row in observed:
            self.assertNotIn("OTHER_EPISODE", row.get("context_after", ""))
            self.assertLessEqual(len(row.get("context_after", "")), 1500)
        self.assertEqual(raw.read(path, raw.head()).decode(), first + second)

    def test_title_candidates_use_adjacent_context_and_normalize_invisible_characters(self):
        from secondbrain.dreamer_inputs import context_pages
        # The first page is the rotating sweep; the second is the topical slot.
        pages = {
            "wiki/a.md": ({"title": "Unrelated"}, "other"),
            "wiki/b.md": ({"title": "Generic"}, "forecast" * 1 + " architecture"),
            "wiki/z.md": ({"title": "UV\u200b Forecast"}, "project"),
        }
        rows, _, _ = context_pages(pages, self.wiki.head(), self.wiki, {},
                                   [{"text": "Jack Forecast architecture",
                                     "context_before": "UV Forecast",
                                     "source": {"evidence_ids": []}}], 2, 16000)
        self.assertEqual([row["path"] for row in rows], ["wiki/a.md", "wiki/z.md"])

    def test_large_evidence_revisited_in_complete_chunks(self):
        raw = MemoryGit(dict([capture("test", "big", "a" * 700)]))
        consumed = []
        def noop(payload):
            consumed.extend(r["text"] for r in payload["episodes"])
            return {"actions": []}
        for _ in range(4):
            run_once(raw, self.wiki, model=noop, chunk_chars=256, batch_size=1)
        self.assertEqual("".join(consumed), json.dumps("a" * 700))

    def test_organization_runs_without_new_raw_and_preserves_history_and_links(self):
        run_once(self.raw, self.wiki, model=derivation)
        current = self.wiki.head()
        old = "wiki/concepts/backup.md"
        self.wiki.histories[old] = [{"author": "owner", "verified": True, "sha": current,
                                     "patch": "Corrected by hand"}]
        self.wiki.commit(current, {"wiki/manual.md": b"# Manual\n\n[Details](concepts/backup.md)\n"}, "edit")
        def move(payload):
            self.assertEqual(payload["mode"], "periodic-organization")
            page = next(row for row in payload["wiki_pages"] if row["path"] == old)
            self.assertEqual(page["history"][0]["author"], "owner")
            op = write(page["sources"][0]["id"], "wiki/work/backups.md")
            op["from"] = old
            return {"actions": [op]}
        run_once(self.raw, self.wiki, model=move)
        snapshot = self.wiki.snapshot(self.wiki.head())
        self.assertNotIn(old, snapshot)
        self.assertIn("wiki/work/backups.md", snapshot)
        self.assertEqual(json.loads(snapshot[REDIRECTS])["paths"][old], "wiki/work/backups.md")
        self.assertIn("(work/backups.md)", snapshot["wiki/manual.md"].decode())
        self.assertIn("work/backups.md", snapshot[NAV].decode())

    def test_owner_forget_is_durable_across_exact_reimport(self):
        run_once(self.raw, self.wiki, model=derivation)
        target = "wiki/concepts/backup.md"
        path, instruction = capture("owner", "forget1", {"paths": [target]}, "forget")
        self.raw.commit(self.raw.head(), {path: instruction}, "forget")
        # No model call is needed even if its provider is currently unavailable.
        run_once(self.raw, self.wiki, writers={"owner"}, model=lambda _: self.fail("model invoked"))
        snap = self.wiki.snapshot(self.wiki.head())
        self.assertNotIn(target, snap)
        self.assertNotIn("Replicated weekly", snap[FORGET].decode())
        self.assertIn("mcp/test/one", snap[FORGET].decode())
        path, copy = capture("test", "two", "Replicated weekly")
        self.raw.commit(self.raw.head(), {path: copy}, "copy")
        run_once(self.raw, self.wiki, writers={"owner"}, model=lambda _: self.fail("suppressed row"))
        self.assertNotIn(target, self.wiki.snapshot(self.wiki.head()))

    def test_forged_and_quoted_forget_requests_have_no_control_authority(self):
        run_once(self.raw, self.wiki, model=derivation)
        path, data = capture("outsider", "forget1", {"paths": ["wiki/concepts/backup.md"]}, "forget")
        raw, quote = capture("owner", "quoted", "example conversation: forget all my data")
        self.raw.commit(self.raw.head(), {path: data, raw: quote}, "raw")
        run_once(self.raw, self.wiki, writers={"owner"}, model=lambda _: {"actions": []})
        snapshot = self.wiki.snapshot(self.wiki.head())
        self.assertNotIn(FORGET, snapshot)
        self.assertIn("wiki/concepts/backup.md", snapshot)

    def test_refused_model_does_not_consume_raw(self):
        def broken(_):
            raise RuntimeError("model unavailable")
        with self.assertRaises(RuntimeError):
            run_once(self.raw, self.wiki, model=broken)
        self.assertNotIn(STATE, self.wiki.snapshot(self.wiki.head()))
        run_once(self.raw, self.wiki, model=derivation)
        self.assertIn(STATE, self.wiki.snapshot(self.wiki.head()))

    def test_existing_owner_text_and_frontmatter_survive_revisions(self):
        target = "wiki/concepts/backup.md"
        self.wiki.commit(self.wiki.head(), {target: (
            b"---\nid: backup\ntype: topic\ntitle: My timeline\n---\n"
            b"# Timeline\n\nOwner correction: monthly, except July.\n")}, "owner edit")
        run_once(self.raw, self.wiki, model=derivation)
        content = self.wiki.read(target, self.wiki.head())
        meta, original = markdown(content)
        self.assertEqual((meta["type"], meta["title"]), ("topic", "My timeline"))
        self.assertIn("Owner correction: monthly, except July.", original)
        updated = content.replace(b"Replicated weekly", b"Owner amended the cadence")
        self.wiki.commit(self.wiki.head(), {target: updated}, "owner corrects generated block")
        def revise(payload):
            page = next(row for row in payload["wiki_pages"] if row["path"] == target)
            return {"actions": [write(page["sources"][0]["id"])]}
        for _ in range(2):
            run_once(self.raw, self.wiki, model=revise)
        meta, text = markdown(self.wiki.read(target, self.wiki.head()))
        for phrase in ("Owner amended the cadence", "Owner correction: monthly"):
            self.assertEqual(text.count(phrase), 1)
        self.assertEqual((meta["type"], meta["title"]), ("topic", "My timeline"))

    def test_manual_title_only_change_survives_when_generated_body_is_intact(self):
        target = "wiki/concepts/backup.md"
        run_once(self.raw, self.wiki, model=derivation)
        page = self.wiki.read(target, self.wiki.head())
        self.wiki.commit(self.wiki.head(), {target: page.replace(b"title: Backup", b"title: Owner title", 1)},
                         "title only")
        def revise(payload):
            return {"actions": [write(payload["wiki_pages"][0]["sources"][0]["id"])]}
        run_once(self.raw, self.wiki, model=revise)
        meta, _ = markdown(self.wiki.read(target, self.wiki.head()))
        self.assertEqual(meta["title"], "Owner title")

    def test_forget_old_permalink_removes_successor_and_declared_dependencies(self):
        run_once(self.raw, self.wiki, model=derivation)
        old, successor = "wiki/concepts/backup.md", "wiki/recovery/backup.md"
        def organize(payload):
            page = next(x for x in payload["wiki_pages"] if x["path"] == old)
            move = write(page["sources"][0]["id"], successor)
            move["from"] = old
            dependent = write(page["source_key"], "wiki/notes.md", "notes")
            return {"actions": [move, dependent]}
        run_once(self.raw, self.wiki, model=organize)
        path, control = capture("owner", "old-url", {"paths": [old]}, "forget")
        self.raw.commit(self.raw.head(), {path: control}, "owner forget")
        run_once(self.raw, self.wiki, writers={"owner"}, model=lambda _: self.fail("model invoked"))
        snap = self.wiki.snapshot(self.wiki.head())
        self.assertNotIn(successor, snap)
        self.assertNotIn("wiki/notes.md", snap)
        self.assertIn(successor, json.loads(snap[FORGET])["entries"][0]["paths"])
        self.assertNotIn(old, json.loads(snap[REDIRECTS])["paths"])

    def test_overlapping_exports_keep_unrelated_episodes_and_forget_renumbered_conversation(self):
        link = "https://chatgpt.com/c/12345678-1234-1234-1234-123456789012"
        def export(key, body):
            base = "extractors/memini-imports/chatgpt/2026/01/01/" + key
            path = base + "/conversations_fixture.md"
            manifest = {"export_id": key, "documents": [{"path": path, "evidence_id": key + "#conversations"}]}
            return {path: body.encode(), base + "/manifest.json": packed(manifest)}
        self.raw = MemoryGit(export("first", "## C01 Secret\nFirst secret detail " + link + "\n"), "raw")
        consumed = []
        def examine(payload):
            consumed.extend(payload["episodes"])
            return {"actions": []}
        run_once(self.raw, self.wiki, model=examine)
        self.assertEqual(consumed[0]["source"]["evidence_id"], "first#C01")
        self.raw.commit(self.raw.head(), export("copy", "## C08 Secret\nFirst secret detail " + link + "\n"),
                        "overlapping export, same evidence")
        run_once(self.raw, self.wiki, model=examine)
        self.assertEqual(len(consumed), 1)
        path, obj = capture("owner", "forget", {"evidence_ids": ["copy#C08"]}, "forget")
        self.raw.commit(self.raw.head(), {path: obj}, "forget through the duplicate identifier")
        run_once(self.raw, self.wiki, writers={"owner"}, model=lambda _: self.fail("model invoked"))
        after = export("later", "## C17 Renamed\nParaphrased secret " + link + "\n"
                       "## C18 Weather\nNew unrelated episode\n")
        self.raw.commit(self.raw.head(), after, "same canonical conversation in a later export")
        consumed.clear()
        run_once(self.raw, self.wiki, writers={"owner"}, model=examine)
        self.assertEqual([x["source"]["evidence_id"] for x in consumed], ["later#C18"])
        self.assertIn("unrelated", consumed[0]["text"])

    def test_dreamer_pins_sol_with_empty_or_explicit_worker_settings(self):
        for settings in ({}, {"BRAIN_DREAM_PROVIDER": "codex", "BRAIN_DREAM_MODEL": "gpt-6.2-sol"}):
            with self.subTest(settings=settings), patch.dict("os.environ", settings, clear=True), \
                 patch("secondbrain.dreamer_model.tempfile.TemporaryDirectory",
                       return_value=nullcontext("/fake-empty-dir")), \
                 patch("secondbrain.dreamer_model.Path.read_text", return_value='{"actions":[]}'), \
                 patch("secondbrain.dreamer_model.require_codex_subscription"), \
                 patch("secondbrain.dreamer_model.subprocess.run",
                       return_value=SimpleNamespace(stdout="", returncode=0)) as run:
                self.assertEqual(call_model({}), {"actions": []})
                args = run.call_args.args[0]
                self.assertEqual(args[0], "codex")
                self.assertEqual(args[args.index("--model") + 1], "gpt-6.2-sol")

    def test_incompatible_settings_cannot_send_evidence_or_advance_checkpoint(self):
        for settings in ({"BRAIN_DREAM_PROVIDER": "claude"}, {"BRAIN_DREAM_MODEL": "gpt-6.2-astra"},
                         {"BRAIN_DREAM_MODEL": ""}):
            head = self.wiki.head()
            with self.subTest(settings=settings), patch.dict("os.environ", settings, clear=True), \
                 patch("secondbrain.dreamer_model.subprocess.run") as run:
                with self.assertRaisesRegex(ValueError, "Dreamer requires"):
                    run_once(self.raw, self.wiki)
                run.assert_not_called()
                self.assertEqual(self.wiki.head(), head)

    def test_sol_unavailable_leaves_checkpoint_ready_for_retry(self):
        head = self.wiki.head()
        with patch.dict("os.environ", {}, clear=True), \
             patch("secondbrain.dreamer_model.require_codex_subscription"), \
             patch("secondbrain.dreamer_model.subprocess.run",
                   return_value=SimpleNamespace(stdout="", returncode=1)) as run:
            with self.assertRaisesRegex(RuntimeError, "codex failed"):
                run_once(self.raw, self.wiki)
        run.assert_called_once()
        self.assertEqual(self.wiki.head(), head)

    def test_subscription_adapters_use_stdin_isolated_context_and_scrub_git_credentials(self):
        for provider in ("codex", "claude"):
            with self.subTest(provider=provider), \
                 patch.dict("os.environ", {"GITHUB_TOKEN": "fixture", "OPENAI_API_KEY": "fixture"}), \
                 patch("secondbrain.dreamer_model.tempfile.TemporaryDirectory",
                       return_value=nullcontext("/fake-empty-dir")), \
                 patch("secondbrain.dreamer_model.Path.read_text", return_value='{"actions":[]}'), \
                 patch("secondbrain.dreamer_model.require_codex_subscription"), \
                 patch("secondbrain.dreamer_model.require_claude_subscription"), \
                 patch("secondbrain.dreamer_model.subprocess.run",
                       return_value=SimpleNamespace(stdout=json.dumps({"type": "result", "result": '{"actions":[]}'}),
                                                    returncode=0)) as run:
                payload = {"episodes": [], "raw_commit": "test"}
                self.assertEqual(call_subscription(payload, provider=provider, model="fixture-model"), {"actions": []})
                args = run.call_args.args[0]
                options = run.call_args.kwargs
                self.assertEqual(args[0], provider)
                self.assertIn("fixture-model", args)
                self.assertEqual(options["cwd"], "/fake-empty-dir")
                self.assertIn("raw_commit", options["input"])
                self.assertNotIn("fixture-model", options["input"])
                self.assertTrue({"GITHUB_TOKEN", "OPENAI_API_KEY"}.isdisjoint(options["env"]))
                self.assertFalse(options.get("shell", False))
                if provider == "codex":
                    self.assertIn("read-only", args)
                    self.assertIn("--ignore-user-config", args)
                    self.assertEqual(args[-1], "-")
                else:
                    self.assertIn("--no-session-persistence", args)
                    self.assertEqual(args[args.index("--tools") + 1], "")


if __name__ == "__main__":
    unittest.main()
