"""Five idle windows per synthetic corpus. Compare identical rankings."""
from collections import Counter
from random import Random

from secondbrain.dreamer_inputs import context_pages
from secondbrain.dreamer_policy import digest
from test_dreamer import MemoryGit


def compare(size, limit, mode, seed):
    paths = [f"wiki/entry-{i:04}.md" for i in range(size)]
    pages = {p: ({"id": f"p{i}", "title": f"Station {i:04}", "classification": {}}, "Report")
             for i, p in enumerate(paths)}
    store = MemoryGit()

    def run(enabled):
        state, windows = {}, []
        rng = Random(seed)
        for _ in range(5):
            if mode == "varied":
                hits = rng.sample(paths, min(size, 32))
            else:
                hits = paths[::-1][:32] if mode == "stable" else []
            covered = {digest(p) for w in windows[-3:] for p in w} if enabled else set()
            rows, _, _ = context_pages(pages, store.head(), store, state, [], limit, 16000,
                                       candidate_lookup=lambda _: hits, covered=covered)
            windows.append([r["path"] for r in rows])
        return windows

    baseline, candidate = run(False), run(True)
    for old, new in zip(baseline, candidate):
        assert len(set(old)) == len(set(new)) == min(size, limit)
        reserved = limit // 2 + (2 if mode != "none" else 0)
        assert old[:reserved] == new[:reserved]
    return len(set(sum(baseline, []))), len(set(sum(candidate, [])))


def evaluate(mode, seeds):
    pairs = [compare(size, limit, mode, seed)
             for seed in seeds for limit in (2, 4, 6, 8, 12, 16) for size in (8, 16, 30, 60, 120, 240)]
    outcomes = Counter("win" if b > a else "loss" if a > b else "same" for a, b in pairs)
    print(mode, len(pairs), sum(a for a, _ in pairs), sum(b for _, b in pairs), dict(outcomes))
    return outcomes["loss"]


if __name__ == "__main__":
    losses = sum(evaluate(mode, [1]) for mode in ("none", "stable", "varied"))
    losses += evaluate("varied", range(2, 12))
    raise SystemExit(int(bool(losses)))
