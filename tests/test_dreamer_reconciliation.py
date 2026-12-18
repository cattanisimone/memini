"""Small fixed adversarial cases. Measure selection separately from model judgment."""
import unittest
from secondbrain.dreamer import run_pending
from secondbrain.dreamer_inputs import context_pages
from secondbrain.dreamer_policy import markdown, render
from secondbrain.dreamer_publish import apply_actions, navigation, ProposalRejected
from test_dreamer import MemoryGit, capture, write


def page(pid, title, ctx="general", **meta):
    return dict(id=pid, title=title, type="concept", context=ctx, **meta), "# " + title


def choices(pages, rows=()):
    wiki = MemoryGit()
    chosen, _, _ = context_pages(pages, wiki.head(), wiki, {}, rows, 2, 1000,
                                  candidate_lookup=lambda _: ["wiki/b.md"])
    return chosen[-1]


class Reconciliation(unittest.TestCase):
    def test_title_over_batch_noise(self):
        pages = {"wiki/a.md": page("a", "Rotation"), "wiki/b.md": page("b", "Unrelated", sources=["batch"]),
                 "wiki/z.md": page("z", "Radio schedule")}
        row = dict(text="The Radio schedule is fixed.", source={"evidence_ids": ["batch", "batch#C2"]})
        self.assertEqual(choices(pages, [row])["id"], "z")

    def test_reordered_title_under_pressure(self):
        tags = {"project": ["aurora"]}
        pages = {"wiki/a.md": page("a", "Aurora winter radio schedule", classification=tags),
                 "wiki/b.md": page("b", "Radio repairs"),
                 "wiki/z.md": page("z", "Winter radio schedule · Aurora", classification=tags)}
        self.assertEqual(choices(pages)["review_with"]["path"], "wiki/a.md")

    def test_project_overview_is_seen(self):
        tags = {"project": ["aurora"]}
        pages = {"wiki/a.md": page("a", "Radio schedule", classification=tags),
                 "wiki/b.md": page("b", "Ice shelf"),
                 "wiki/projects/aurora.md": page("z", "Aurora", classification=tags)}
        self.assertEqual(choices(pages)["review_with"]["reason"], "check project link")

    def test_collision_outside_window_retries_on_canonical_page(self):
        target = "wiki/z.md"
        pages = {"wiki/"+k+".md": render(*page(k, k)) for k in ("a","b")}
        pages[target] = render(*page("z", "Back\u200bup"))
        wiki = MemoryGit(pages)
        raw = MemoryGit(dict([capture("test", "one", "Replicated weekly")]), "raw")
        attempts = []
        def propose(payload):
            offered = [r["id"] for r in payload["wiki_pages"] if r["editable"]]
            attempts.append(offered)
            key = payload["episodes"][0]["source"]["id"]
            action = write(key, target, "z") if "z" in offered else write(key)
            return {"actions": [action]}
        run_pending(raw, wiki, page_limit=2, model=propose)
        self.assertEqual(attempts, [["a","b"], ["a","z"]])
        self.assertNotIn("wiki/concepts/backup.md", wiki.files(wiki.head()))
        self.assertIn("weekly", markdown(wiki.read(target, wiki.head()))[1])

    def test_same_proposal_cannot_introduce_twins(self):
        with self.assertRaises(ProposalRejected):
            apply_actions({"actions": [write("s"), write("s", "wiki/b.md", "b")]},
                          {}, set(), {"s":{"id":"s","resource":"url"}}, [], {})

    def test_separate_contexts_survive(self):
        pages = {"wiki/a.md": page("a", "Backup", "work")}
        apply_actions({"actions":[write("s")]}, pages, set(), {"s":{"id":"s","resource":"url"}}, [], {})
        self.assertEqual(len(pages), 2)

    def test_different_scopes_are_never_pairs(self):
        pages = {"wiki/a.md":page("a","Station log"), "wiki/b.md":page("b","Station log","work")}
        self.assertNotIn("review_with", choices(pages))

    def test_no_silent_retirement_of_unique_evidence(self):
        pages = {"wiki/a.md": page("a","Same", sources=[{"id":"s","resource":"urn:source"}]),
                 "wiki/b.md": page("b","Same")}
        with self.assertRaises(ProposalRejected):
            apply_actions({"actions":[dict(op="retire",path="wiki/a.md",replacement="wiki/b.md")]},
                          pages, set(pages), {}, [], {})

    def test_new_unresolved_link_is_rejected(self):
        action = write("s")
        action["body"] += "\n[More](missing.md)"
        with self.assertRaises(ProposalRejected) as caught:
            apply_actions({"actions":[action]}, {}, set(), {"s":{"id":"s","resource":"url"}}, [], {})
        self.assertEqual(caught.exception.rule, "missing_link_target")

    def test_different_titles_with_overlapping_prose_are_only_review_hints(self):
        tags = {"project": ["aurora"]}
        fact = "A research station tested radio reception during winter storms near sheltered islands."
        pages = {"wiki/a.md": ({"id": "a", "title": "Polar forecast", "classification": tags}, fact),
                 "wiki/b.md": page("b", "Unrelated"),
                 "wiki/z.md": ({"id": "z", "title": "Polar field trial", "classification": tags}, fact + " New details.")}
        self.assertEqual(choices(pages)["review_with"]["reason"], "check overlapping evidence")
        self.assertEqual(len(pages), 3)
        pages["wiki/z.md"] = (pages["wiki/z.md"][0], "[^archive]: " + fact)
        self.assertNotIn("review_with", choices(pages))

    def test_move_preserves_a_broken_manual_link(self):
        old, new = "wiki/concepts/backup.md", "wiki/archive/backup.md"
        pages = {old: ({"id": "backup"}, "[Legacy](missing.md#summary)")}
        action = {**write("s", new), "from": old}
        apply_actions({"actions": [action]}, pages, {old}, {"s": {"id": "s", "resource": "urn:s"}}, [], {})
        self.assertIn("[Legacy](missing.md#summary)", pages[new][1])

    def test_move_does_not_exempt_another_new_broken_link(self):
        old, new = "wiki/concepts/backup.md", "wiki/archive/backup.md"
        pages = {old: ({"id": "backup"}, "[Legacy](missing.md)")}
        action = {**write("s", new), "from": old}
        action["body"] += "\n[New](other.md)"
        with self.assertRaises(ProposalRejected) as caught:
            apply_actions({"actions": [action]}, pages, {old}, {"s": {"id": "s", "resource": "urn:s"}}, [], {})
        self.assertEqual(caught.exception.feedback["target"], "wiki/archive/other.md")

    def test_overviews_use_existing_inbound_links_and_keep_the_catalog(self):
        hub = "wiki/projects/coast.md"
        pages = {hub: ({"id": "coast", "title": "Coast", "type": "project"}, ""),
                 "wiki/index.md": ({"type": "index"}, "# Notes\n\nKeep this.")}
        for i in range(3):
            pages[f"wiki/{i}.md"] = page(str(i), f"Radio {i}", semantic_links={"coast": "related_to"})
        meta, body = navigation(pages)
        self.assertIn("Keep this.", body)
        self.assertIn("## Project overviews\n\n- [Coast](projects/coast.md)", body)
        self.assertEqual(body.count("](projects/coast.md)"), 1)
        self.assertEqual(body.count("](0.md)"), 1)
        pages["wiki/index.md"] = meta, body
        self.assertEqual(navigation(pages)[1], body)
        pages["wiki/2.md"][0]["context"] = "work"
        self.assertNotIn("## Project overviews", navigation(pages)[1])

    def test_merge_keeps_both_sources_and_redirect(self):
        first, second = {"id":"a","resource":"urn:a"}, {"id":"b","resource":"urn:b"}
        pages = {"wiki/a.md": page("a", "Same", sources=[first]),
                 "wiki/b.md": page("b", "Same", sources=[first, second])}
        redirects = {}
        apply_actions({"actions":[dict(op="retire",path="wiki/a.md",replacement="wiki/b.md")]},
                      pages, set(pages), {}, [], redirects)
        self.assertEqual(redirects, {"wiki/a.md":"wiki/b.md"})
        self.assertEqual(pages["wiki/b.md"][0]["sources"], [first, second])

    def test_reworded_title_without_project(self):
        pages = {"wiki/a.md": page("a", "Radio in the winter shelter"),
                 "wiki/b.md": page("b", "Ice shelf"),
                 "wiki/z.md": page("z", "Winter shelter radio")}
        self.assertEqual(choices(pages)["review_with"]["reason"], "check reordered title")

    def test_rename_cannot_reintroduce_duplicate(self):
        pages = {"wiki/a.md": page("a", "Backup"), "wiki/b.md": page("b", "Copy", dreamer_fields={"title":"Copy"})}
        action = write("s", "wiki/b.md", "b")
        with self.assertRaises(ProposalRejected):
            apply_actions({"actions":[action]}, pages, set(pages), {"s":{"id":"s","resource":"url"}}, [], {})
