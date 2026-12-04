"""Exact-sum spreading: unit examples plus property-based tests (Level 3)."""
import pytest
from hypothesis import given, strategies as st

from engine.money import percent_of, spread


def test_pdf_example_333_333_334():
    assert spread(1000, [1000, 1000, 1000]) == [333, 333, 334]


def test_partial_return_refund():
    # Customer returns the line that carried 334 of a 1000 discount on three 1000 lines.
    parts = spread(1000, [1000, 1000, 1000])
    refund_paid_for_line = 1000 - parts[2]
    assert refund_paid_for_line == 666


def test_zero_weights_split_evenly():
    assert spread(5, [0, 0]) == [2, 3]


def test_rejects_negative_and_empty():
    with pytest.raises(ValueError):
        spread(-1, [1])
    with pytest.raises(ValueError):
        spread(1, [])
    assert spread(0, []) == []


def test_percent_rounds_down():
    assert percent_of(999, 3333) == 332
    assert percent_of(1, 5000) == 0


weights = st.lists(st.integers(min_value=0, max_value=10**7), min_size=1, max_size=40)


@given(total=st.integers(min_value=0, max_value=10**9), w=weights)
def test_spread_sums_exactly(total, w):
    assert sum(spread(total, w)) == total


@given(total=st.integers(min_value=0, max_value=10**9), w=weights)
def test_each_part_is_floor_or_ceil_of_its_share(total, w):
    parts = spread(total, w)
    W = sum(w) or len(w)
    ws = w if sum(w) else [1] * len(w)
    for part, x in zip(parts, ws):
        exact_floor = total * x // W
        assert exact_floor <= part <= exact_floor + 1


@given(total=st.integers(min_value=0, max_value=10**6), w=weights)
def test_spread_is_deterministic_and_non_negative(total, w):
    a = spread(total, w)
    assert a == spread(total, list(w))
    assert all(p >= 0 for p in a)


@given(total=st.integers(min_value=0, max_value=10**6), n=st.integers(min_value=1, max_value=20))
def test_equal_weights_give_leftover_cents_to_last_lines(total, n):
    parts = spread(total, [100] * n)
    base = total // n
    extra = total - base * n
    assert parts == [base] * (n - extra) + [base + 1] * extra


@given(total=st.integers(min_value=0, max_value=10**6), w=weights)
def test_monotone_in_weight(total, w):
    # A line with a larger weight never receives less than a line with a smaller one.
    parts = spread(total, w)
    for i in range(len(w)):
        for j in range(len(w)):
            if w[i] > w[j]:
                assert parts[i] >= parts[j]
