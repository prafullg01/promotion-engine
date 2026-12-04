"""Tests for money handling"""
import pytest
from engine.money import spread_discount, apply_percent_bp, to_minor, from_minor


def test_spread_discount_equal_weights():
    """Test spread with equal weights: 1000 over [1000, 1000, 1000] -> [333, 333, 334]"""
    result = spread_discount(1000, [1000, 1000, 1000])
    assert result == [333, 333, 334]
    assert sum(result) == 1000


def test_spread_discount_unequal_weights():
    """Test spread with unequal weights"""
    result = spread_discount(1000, [2000, 1000, 1000])
    assert sum(result) == 1000
    # 2000 should get the most
    assert result[0] > result[1]
    assert result[0] > result[2]


def test_spread_discount_zero():
    """Test spread of zero discount"""
    result = spread_discount(0, [1000, 1000, 1000])
    assert result == [0, 0, 0]


def test_apply_percent_bp():
    """Test percentage application in basis points"""
    # 40% = 4000 bp
    assert apply_percent_bp(10000, 4000) == 4000
    # 15% = 1500 bp
    assert apply_percent_bp(10000, 1500) == 1500


def test_to_from_minor():
    """Test conversion to/from minor units"""
    assert to_minor(10.00) == 1000
    assert to_minor(12.34) == 1234
    assert from_minor(1234) == 12.34


@pytest.mark.parametrize("discount,weights", [
    (100, [50, 50]),
    (1000, [1000, 1000, 1000]),
    (500, [100, 200, 300]),
    (99, [33, 33, 33]),
])
def test_spread_always_sums_exactly(discount, weights):
    """Property: spread always sums to exactly the discount"""
    result = spread_discount(discount, weights)
    assert sum(result) == discount
