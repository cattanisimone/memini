"""Run the same paired checks in ordinary pytest discovery and in the local CLI."""
import os
from copy import deepcopy
from pathlib import Path

import pytest

from memory_cases import POSITIONS, decision_page
from memory_replay import BASELINE, compare, measure, read, summary


def test_memory_replay():
    expected, actual = read(BASELINE), measure()
    table = summary(expected, actual)
    print(table)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a", encoding="utf-8") as stream:
            stream.write(table)
    _, losses = compare(expected, actual)
    assert not losses, "Regressed cases: " + ", ".join(losses)


def test_paired_comparison_disallows_offsetting_a_loss_with_a_gain():
    old = {"suite": "example", "checks": {"metric": {"a": True, "b": False}}, "counts": {}}
    new = dict(old, checks={"metric": {"a": False, "b": True}})
    assert compare(old, new) == (["metric/b"], ["metric/a"])
    assert compare(old, old) == ([], [])


@pytest.mark.parametrize("change", ["fingerprint", "denominator", "resource", "missing-result"])
def test_incomparable_samples_fail_closed(change):
    before = read(BASELINE)
    after = deepcopy(before)
    if change == "fingerprint":
        after["suite"] = "different"
    elif change == "denominator":
        del after["checks"]["origins"]["explicit"]
    elif change == "resource":
        del after["counts"]["generation.calls"]
    else:
        after["checks"]["origins"]["explicit"] = None
    with pytest.raises(ValueError):
        compare(before, after)


@pytest.mark.parametrize("offset", POSITIONS.values())
def test_fixture_positions(offset):
    page, rule, _ = decision_page(offset)
    assert page.index(rule) == offset
