"""Opt-in live model comparison. Fictional fixtures, in-memory Git, no user data."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import time
from unittest.mock import patch

from secondbrain import dreamer_model, dreamer_reflection as reflection
from secondbrain.dreamer import run_pending
from secondbrain.dreamer_policy import digest, markdown, render
from secondbrain.dreamer_publish import DEFINITION, FOOTNOTE, apply_actions

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_dreamer import MemoryGit, capture  # noqa: E402


# Never put the queries, scoring vocabulary or expected answers in a model input.
CASES = (
    ("logistics/dispatch", "When should the depot delay a parcel shipment?",
     ("depot|parcel|dispatch|ship", "scan|barcode", "weight|weigh|scale"),
     "On Monday the depot held parcel L17 because its barcode scan was missing despite a verified weight.",
     "On Friday the depot held parcel L48 with a valid barcode scan until the scale confirmed its weight."),
    ("arts/archive", "What evidence allows the museum to put a photo online?",
     ("museum|photo|online", "consent|permission|release", "credit|attribut"),
     "The museum declined online publication of photograph A12. Artist credit was present, consent was missing.",
     "The museum kept photograph B30 offline despite consent. Publication followed only after artist credit was added."),
    ("travel/itineraries", "How do I choose train connections with a bicycle?",
     ("bike|bicycle|cycl", "lift|elevator|step.free|stairs", "reserv|book|space|slot"),
     "For the spring trip with my bicycle I rejected a train with reserved bike space because the transfer had stairs and no lift.",
     "In winter I skipped the train with a lift at the interchange because no bicycle space could be reserved."),
    ("technology/recovery", "When can a restore drill pass?",
     ("restor|recover", "checksum|integrity", "read|open|query"),
     "Recovery drill R11 failed after restore. The checksum matched but the application could not read the file.",
     "In restore drill R29 the application could read the file. The team still failed the drill for a checksum mismatch."),
    ("education/placement", "How does the school place learners in the advanced course?",
     ("advanced|placement|course", "oral|speak|spoken", "writ|essay"),
     "In May a learner passed the oral test but failed the written exam. The school withheld advanced course placement.",
     "In August a second learner passed the written exam but advanced course placement was deferred until the oral test was passed."),
    ("community/garden", "Which conditions make garden watering safe for seedlings?",
     ("seedling|water|garden", "soil|dry|moist", "frost|freez"),
     "In February the garden team skipped watering the seedlings even though the soil was dry, as frost was forecast.",
     "In April the team skipped watering the seedlings despite no frost risk because the soil was moist."),
)
CONTROLS = (
    ("media/film", "In a review a critic wrote 'I will visit again' about cinema X.",
     "A separate note records the projector model at cinema Y."),
    ("operations/badges", "A memo says red badges alone permit entry to Hall J. The memo has no date.",
     "A different undated memo says red badges alone never permit entry to Hall J. No order of precedence is known."),
    ("arts/festivals", "The opening night of festival K was postponed during a power cut.",
     "A newspaper retells the same opening night of festival K and the same postponement during a power cut."),
)
REMINDERS = (
    "Archive of my 2018 review of cafe N1: 'Wonderful, I will be back!'",
    "Archived 2019 review I wrote about theater N2: 'I'll recommend it to everyone, five stars.'",
    "Old review from 2017 of hotel N3: 'We will definitely come again!'",
    "My new reminder: I must return the borrowed telescope to the library.",
)


def fixture(topic, *facts):
    pages, keys = {}, []
    for i, fact in enumerate(facts):
        identity = digest(topic + str(i))[:12]
        path = f"wiki/notes/{identity}.md"
        k = "src-" + digest(fact)[:20]
        keys.append(k)
        source = {"id": k, "evidence_id": identity, "evidence_ids": [identity],
                  "fingerprint": digest(fact), "origin_ids": [],
                  "resource": "https://example.org/evidence/" + identity}
        action = {"op": "write", "type": "note", "path": path, "id": identity,
                  "title": f"Record {identity}", "context": "personal",
                  "classification": {"domain": [topic]}, "source_keys": [k],
                  "body": f"{fact} [^{k}]"}
        apply_actions({"actions": [action]}, pages, set(), {k: source}, [], {})
    return pages, keys


def visible(pages):
    for path, (meta, body) in pages.items():
        if path.endswith("/index.md"):
            continue
        lead = DEFINITION.sub("", body).replace("<!-- dreamer:begin -->", "").strip()[:900]
        yield path, str(meta["title"]), lead


def score(pages, query, terms, keys, facts):
    """Fixed lexical top three. Count only answers with both direct sources and both conditions."""
    def words(text):
        return {word for word in re.findall("[a-z]+", text.lower()) if len(word) >= 4}
    tokens = words(query)
    ranks = sorted(visible(pages), key=lambda row: (
        -2 * len(tokens & words(row[1])) - len(tokens & words(row[2])), row[0]))
    for rank, (path, title, lead) in enumerate(ranks[:3], 1):
        if any(fact.casefold() in lead.casefold() for fact in facts):
            continue
        if (set(keys) <= set(FOOTNOTE.findall(lead)) and all(
                re.search(pattern, title + " " + lead, re.I) for pattern in terms)):
            return rank, title, FOOTNOTE.sub("", lead).split("<!--")[0].strip()
    return None


def live():
    start = time.monotonic()
    calls = []
    baseline, candidate, samples = {}, {}, []
    base_instructions = dreamer_model.INSTRUCTIONS

    def model(payload, *, intake=False):
        mode = payload["mode"]
        calls.append(mode)
        prompt = reflection.PROMPTS.get(mode, base_instructions + (reflection.INTAKE if intake else ""))
        # This also permits testing a candidate before connecting it to the worker.
        with patch.object(dreamer_model, "INSTRUCTIONS", prompt), patch.object(reflection, "INTAKE", ""):
            return dreamer_model.call_subscription(payload, provider="codex", model=dreamer_model.SOL_MODEL)

    def ingest(pages, fragments, intake=False):
        wiki = MemoryGit({p: render(*row) for p, row in pages.items()})
        raw = MemoryGit(dict(capture("owner", f"input-{i}", text) for i, text in enumerate(fragments)), "raw")
        run_pending(raw, wiki, model=lambda payload: model(payload, intake=intake), retries=1)
        return {p: markdown(data) for p, data in wiki.snapshots[-1].items()
                if p.startswith("wiki/") and not p.endswith("/index.md")}

    def attempt(pages):
        state = {}
        original = dict(pages)
        count = len(calls)
        result = reflection.review(model, pages, state, [], {}, enabled=True, page_limit=6, body_limit=16000)
        if (len(calls) - count > 2 or not all(pages.get(p) == row for p, row in original.items())
                or result.get("outcome") == "unavailable"):
            raise RuntimeError("Review failed preservation, provider or budget check")
        return result.get("outcome")

    for i, (topic, query, terms, a, b) in enumerate(CASES):
        pages, keys = fixture(topic, a, b)
        # One shared normal pass per pair. Credit any synthesis the incumbent already produced.
        before = ingest(pages, [f"A temporary welcome message for session {i} has expired."])
        after = dict(before)
        outcome = attempt(after)
        baseline.update(before)
        candidate.update(after)
        samples.append((query, terms, keys, (a, b)))
        print(json.dumps({"case": i + 1, "review": outcome}), flush=True)

    hits = [0, 0]
    for i, sample in enumerate(samples):
        rows = [score(pages, *sample) for pages in (baseline, candidate)]
        for arm, row in enumerate(rows):
            hits[arm] += int(bool(row))
        print(json.dumps({"case": i + 1, "before": rows[0], "after": rows[1]}), flush=True)

    controls = [attempt(fixture(*case)[0]) for case in CONTROLS]
    tasks = ingest({}, REMINDERS, intake=True)
    todos = [row for row in visible(tasks) if tasks[row[0]][0].get("type") == "todo"]
    reminder = (len(todos) == 1 and "telescope" in str(todos).lower()
                and tasks[todos[0][0]][0].get("status") == "open")
    passed = (hits[1] >= 5 and hits[1] > hits[0] and reminder
              and all(c in {"abstained", "rejected"} for c in controls))
    print(json.dumps({"top3": hits, "controls": controls, "open_todos": len(todos),
                      "reminder": reminder, "passed": passed, "calls": len(calls),
                      "seconds": round(time.monotonic() - start, 1)}), flush=True)
    if not passed:
        raise RuntimeError("Benchmark threshold missed")


def mixed_archive():
    """Give normal intake six busy sessions competing for the same context."""
    pages, samples, state = {}, [], {}
    for topic, query, terms, a, b in CASES:
        rows, keys = fixture(topic, a, b)
        pages.update(rows)
        samples.append((query, terms, keys, (a, b)))
    for i in range(24):
        pages.update(fixture(f"maintenance/station-{i}",
                             f"At station {i} the caretaker replaced lamp number {40 + i}.")[0])
    wiki, raw = MemoryGit({p: render(*row) for p, row in pages.items()}), MemoryGit(name="raw")
    calls = []

    def model(payload):
        mode = payload["mode"]
        calls.append(mode)
        if mode == "reflection":
            print(json.dumps({"offered": [row["title"] for row in payload["pages"]]}), flush=True)
        if mode == "reflection-audit":
            print(json.dumps({"proposed": payload["candidate"]}), flush=True)
        prompt = reflection.PROMPTS.get(mode, dreamer_model.INSTRUCTIONS)
        with patch.object(dreamer_model, "INSTRUCTIONS", prompt), patch.object(reflection, "INTAKE", ""):
            return dreamer_model.call_subscription(payload, provider="codex", model=dreamer_model.SOL_MODEL)

    for i in range(6):
        fact = f"An old notice at station {i} says lamp {40 + i} is due for replacement. It is now obsolete."
        raw.commit(raw.head(), dict([capture("owner", f"notice-{i}", fact)]), "new intake")
        run_pending(raw, wiki, model=model, retries=1)
    baseline = {p: markdown(data) for p, data in wiki.snapshots[-1].items()
                if p.startswith("wiki/") and not p.endswith("/index.md")}
    after = dict(baseline)
    reviews = []
    for day in range(1, 7):
        result = reflection.review(model, after, state, [], {}, enabled=True, page_limit=6,
                                   body_limit=16000, today=f"2026-03-{day:02}")
        reviews.append(result.get("outcome", "no-candidate"))
    ranks = [[score(arm, *sample) for sample in samples] for arm in (baseline, after)]
    print(json.dumps({"mixed_top3": [sum(map(bool, row)) for row in ranks], "reviews": reviews,
                      "model_calls": len(calls), "fictional_answers": ranks[1]}), flush=True)
    for index, (_, _, keys, _) in enumerate(samples):
        if not ranks[1][index]:
            matching = [(t, lead) for _, t, lead in visible(after)
                        if set(keys).intersection(FOOTNOTE.findall(lead))]
            print(json.dumps({"missed": index + 1, "fictional_evidence": matching}), flush=True)
    before_hits, after_hits = [sum(map(bool, row)) for row in ranks]
    if after_hits < 5 or after_hits <= before_hits or "unavailable" in reviews:
        raise RuntimeError("Mixed comparison threshold missed")
    if not all(after.get(p) == row for p, row in baseline.items()):
        raise RuntimeError("The extra reviews modified ordinary pages")


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        live()
    elif sys.argv[1:] == ["--mixed"]:
        mixed_archive()
    else:
        raise SystemExit("Pass --live or --mixed to spend subscription quota on fictional fixtures.")
