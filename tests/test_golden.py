"""The golden pack: every cart gives its expected total; the greedy-wrong ones too."""
import pytest

from harness.golden import check, load, run_engine

CASES = load()


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_golden_cart(case):
    assert check(case) == []


def test_pack_has_at_least_eight_greedy_traps():
    assert len(CASES) >= 40
    assert sum(c["greedy_wrong"] for c in CASES) >= 8


def test_pdf_trace_shape():
    case = next(c for c in CASES if c["name"] == "greedy_wrong_shirts_cap")
    trace = run_engine(case).trace
    assert trace["applied"] == [{"rule": "Y", "units": ["shirt#1", "shirt#2"], "saving": 1600}]
    assert trace["rejected"] == [{"rule": "X", "reason": "worse_total"}]
    assert trace["version"] == 1


def test_exclusive_rule_is_traced_with_its_winner():
    case = next(c for c in CASES if c["name"] == "exclusivity_group")
    assert {"rule": "P", "reason": "exclusive_with:Q"} in run_engine(case).trace["rejected"]
