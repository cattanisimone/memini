"""Exercise the experimental scorer and both existing local retrieval modes."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

spec = spec_from_file_location("evidence_coverage", Path(__file__).resolve().parents[1] /
                              "benchmarks/evidence_coverage.py")
coverage = module_from_spec(spec)
sys.modules[spec.name] = coverage
spec.loader.exec_module(coverage)


def hit(path, excerpt, anchor="section"):
    return dict(path=path, excerpt=excerpt, anchor=anchor)


def test_coverage_requires_every_marker_on_the_expected_page():
    case = coverage.Case("test", {}, "test", (("a", "red label"), ("b", "blue box")))
    hits = [hit("a", "RED LABEL"), hit("c", "blue box"), hit("b", "blue"), hit("b", "box")]
    result = coverage.score(hits, case)
    assert result["any_page"] == [1, 1, 1]
    assert result["all_evidence"] == [0, 0, 0]
    assert coverage.score(hits + [hit("b", "blue box")], case)["all_evidence"] == [0, 0, 1]
    assert not coverage.covered(hits, ())


def test_byte_budget_keeps_original_order_and_separators_without_split_unicode():
    hits = [hit("a", "café"), hit("b", "蓝箱")]
    assert [h["excerpt"] for h in coverage.prefix(hits, 4)] == ["caf"]
    assert [h["excerpt"] for h in coverage.prefix(hits, 6)] == ["café"]
    assert [h["excerpt"] for h in coverage.prefix(hits, 9)] == ["café", "蓝"]
    assert [h["excerpt"] for h in coverage.prefix(hits, 12)] == ["café", "蓝箱"]
    assert not coverage.prefix(hits, 0)


def test_violation_is_independent_of_budget_and_required_evidence():
    case = coverage.Case("test", {}, "test", (("a", "correct"),), ("retired",))
    result = coverage.score([hit("a", "correct"), hit("b", "x" * 1000 + "RETired")], case)
    assert result["budgeted"] == [1, 1]
    assert result["violation"] == 1 and result["joint"] == 0
    assert coverage.score([], coverage.Case("empty", {}, "test"))["abstained"] == 1
    assert coverage.score([hit("a", "wrong")] * 5 + [hit("a", "correct")], case)["all_evidence"] == [0, 0, 0]


def test_refill_preserves_grouped_order_capacity_and_distinct_chunks():
    first, second = hit("a", "one"), hit("b", "two")
    extra = hit("a", "three")  # another chunk under the same heading
    assert coverage.refill([first, second], [first, extra, second], 3) == [first, second, extra]
    assert coverage.refill([first, second], [extra], 2) == [first, second]
    assert coverage.refill([], [first, first], 5) == [first]
    assert coverage.refill([first], [extra], 0) == []


def test_local_retrieval_refill_and_policy_controls():
    results = coverage.measure()
    summary = coverage.summarize(results)
    # Do not freeze known baseline failures: future rankers may recover these.
    for case in results["page"]:
        assert all(new >= old for old, new in zip(results["page"][case]["all_evidence"],
                                                  results["refill"][case]["all_evidence"]))
    assert results["refill"]["two-sections"]["all_evidence"][-1] == 1
    assert results["refill"]["crowding"]["all_evidence"][-1] == 1
    for metrics in summary.values():
        assert metrics["violations"] == 0
        assert metrics["abstentions"] == 1
        assert metrics["unsupported_page_hits"] == 1 and metrics["unsupported_complete"] == 0
    assert summary["refill"]["all_evidence"][-1] == 6
