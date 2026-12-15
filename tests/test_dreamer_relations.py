"""Small, synthetic replays of cross-source reconciliation and typed navigation."""
import unittest

from secondbrain.dreamer import run_once
from secondbrain.dreamer_inputs import context_pages, evidence_units
from secondbrain.dreamer_policy import markdown, packed, render
from secondbrain.dreamer_publish import ProposalRejected, apply_actions
from secondbrain.wiki_index import parse_page
from test_dreamer import MemoryGit, capture


def note(pid, title, ctx="personal", **fields):
    return {"id": pid, "title": title, "type": "concept", "context": ctx, **fields}, "# " + title


class ReviewTests(unittest.TestCase):
    def test_explicit_parent_outweighs_other_pages_in_same_export(self):
        path = "extractors/chatgpt/daily/example/memories.md"
        text = ("### M32\n- source_reference: batch#C21 (summary)\n- related_conversations: batch#C22\n"
                "### M33\n- source_reference: other#C21\nC21 is mentioned here.\n"
                "### M34\n- source_reference: batch#C23bogus\n")
        raw = MemoryGit({path: text.encode(), path.replace("memories.md", "manifest.json"):
                         packed({"export_id": "batch"})})
        _, units = evidence_units(raw, raw.head(), raw.files(raw.head()), path)
        source = units[0][2]
        self.assertIn("batch#C21", source["evidence_ids"])
        self.assertNotIn("batch#C22", source["evidence_ids"])
        for _, _, entry in units[1:]:
            self.assertFalse(any("#C" in key for key in entry["evidence_ids"]))
        pages = {"wiki/a.md": note("a", "Other"), "wiki/b.md": note("b", "Summary", sources=[path]),
                 "wiki/z.md": note("z", "Old title", sources=[{"evidence_id": "batch#C21"}])}
        wiki = MemoryGit()
        rows, _, _ = context_pages(pages, wiki.head(), wiki, {}, [{"text":"Summary", "source":source}],
                                   2, 1000, candidate_lookup=lambda _: ["wiki/b.md"])
        self.assertEqual(rows[1]["id"], "z")

    def test_review_keeps_rotation_and_prefers_same_scope_title(self):
        wiki = MemoryGit()
        pages = {"wiki/a.md": note("a", "Station Notes"), "wiki/b.md": note("b", "station notes", "work"),
                 "wiki/c.md": note("c", "Unrelated"), "wiki/z.md": note("z", "Station  notes")}
        state = {}
        rows, _, _ = context_pages(pages, wiki.head(), wiki, state, [], 2, 600)
        self.assertEqual([r["id"] for r in rows], ["a","z"])
        self.assertEqual(state["cursor"], "wiki/a.md")
        self.assertEqual(rows[-1]["review_with"]["reason"], "same title")

    def test_idle_classification_keeps_rotation_and_respects_overrides(self):
        wiki = MemoryGit()
        pages = {
            "wiki/a.md": ({"classification": {}}, "reviewed"),
            "wiki/b.md": ({"classification": {}}, "reviewed"),
            "wiki/c.md": ({"dreamer_preserve_fields": ["classification"]}, "owner"),
            "wiki/d.md": ({"classification": {}}, "deliberately empty"),
            "wiki/e.md": ({"type": "index"}, "navigation"),
            "wiki/f.md": ({}, "x" * 101),
            "wiki/z.md": ({"type": "todo"}, "needs a domain"),
        }
        state = {}
        rows, _, _ = context_pages(pages, wiki.head(), wiki, state, [], 4, 100,
                                   candidate_lookup=lambda _: ["wiki/c.md", "wiki/d.md"])
        self.assertEqual([r["path"] for r in rows], ["wiki/a.md", "wiki/b.md", "wiki/z.md", "wiki/c.md"])
        self.assertEqual(state["cursor"], "wiki/b.md")
        self.assertTrue(rows[3]["classification_owner_managed"])

    def test_cross_language_project_suggestion_is_not_a_write(self):
        pages = {"wiki/a.md": note("a", "Previsioni per Aurora"),
                 "wiki/b.md": note("b", "Daily brief"),
                 "wiki/z.md": note("z", "Aurora survey plan", classification={"project":["aurora-survey"]})}
        wiki = MemoryGit()
        rows, _, _ = context_pages(pages, wiki.head(), wiki, {}, [], 2, 600)
        self.assertEqual(rows[-1]["review_with"], {"path":"wiki/a.md", "reason":"check project membership"})
        self.assertNotIn("classification", pages["wiki/a.md"][0])


class RelationTests(unittest.TestCase):
    def setUp(self):
        self.pages = {"wiki/a.md": note("a","Survey, Day 3"),
                      "wiki/b.md": note("b","Survey plan"),
                      "wiki/c.md": note("c","Work plan","work")}
        self.action = {"op":"relate","path":"wiki/a.md","id":"a","relations":{"b":"instance_of"}}

    def publish(self, *actions):
        apply_actions({"actions":list(actions)}, self.pages, set(self.pages), {}, [], {})

    def test_repeat_is_idempotent_and_does_not_change_content_or_dependencies(self):
        original = self.pages["wiki/a.md"][1]
        self.publish(self.action)
        self.publish(self.action)
        meta, body = self.pages["wiki/a.md"]
        self.assertEqual(body,original)
        page = parse_page("wiki/a.md", render(meta,body))
        self.assertEqual(page["relations"], {"b":"instance_of"})
        self.assertEqual(page["depends_on"], [])

    def test_reject_invalid_unsupported_or_out_of_scope(self):
        for links in ({"a":"part_of"}, {"c":"part_of"}, {"b":"suggested"}, {"missing":"part_of"}, [], {}):
            with self.subTest(links=links), self.assertRaises(ProposalRejected):
                self.publish({**self.action, "relations": links})
        with self.assertRaises(ProposalRejected):
            apply_actions({"actions":[self.action]}, self.pages, {"wiki/a.md"}, {}, [], {})

    def test_target_merge_repoints_and_drops_self_links(self):
        self.pages["wiki/b.md"] = ({"id":"b","context":"personal"},"")
        self.pages["wiki/d.md"] = note("d","Canonical")
        self.publish(self.action)
        self.publish({"op":"retire","path":"wiki/b.md","replacement":"wiki/d.md"})
        self.assertEqual(self.pages["wiki/a.md"][0]["semantic_links"], {"d":"instance_of"})
        self.pages["wiki/d.md"] = ({"id":"d","context":"personal"},"")
        self.publish({"op":"retire","path":"wiki/d.md","replacement":"wiki/a.md"})
        self.assertFalse(self.pages["wiki/a.md"][0]["semantic_links"])

    def test_forget_prunes_link_without_erasing_neighbor_or_calling_model(self):
        self.publish(self.action)
        wiki = MemoryGit({p:render(*page) for p,page in self.pages.items()})
        raw = MemoryGit(dict([capture("owner","forget",{"page_ids":["b"]},"forget")]), "raw")
        run_once(raw, wiki, writers={"owner"}, model=lambda _: self.fail("unexpected model"))
        self.assertNotIn("wiki/b.md", wiki.files(wiki.head()))
        meta, body = markdown(wiki.read("wiki/a.md", wiki.head()))
        self.assertFalse(meta.get("semantic_links"))
        self.assertIn("Day 3", body)

    def test_write_and_target_created_in_same_proposal(self):
        def create(pid):
            return {"op":"write", "path":f"wiki/{pid}.md", "id":pid, "type":"concept",
                    "title":pid, "context":"personal","source_keys":["s"],"body":"Detail [^s]"}
        event = {**create("event"), "relations":{"program":"instance_of"}}
        pages = {}
        apply_actions({"actions":[event,create("program")]},pages,set(),
                      {"s":{"id":"s","resource":"https://example.org/source"}},[],{})
        self.assertEqual(pages["wiki/event.md"][0]["semantic_links"], {"program":"instance_of"})

    def test_merge_transfers_outbound_links_but_drops_loops(self):
        self.pages["wiki/b.md"] = ({"id":"b","context":"personal",
                                    "semantic_links":{"a":"related_to","d":"part_of"}},"")
        self.pages["wiki/d.md"] = note("d","Canonical")
        self.publish({"op":"retire","path":"wiki/b.md","replacement":"wiki/d.md"})
        self.assertEqual(self.pages["wiki/d.md"][0]["semantic_links"], {"a":"related_to"})
