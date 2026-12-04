"""Tests for pricing search"""
import pytest
from engine.models import CartLine, Rule, RuleTarget, CustomerContext
from engine.compiler import compile_ruleset
from engine.pricer import price_cart


def test_simple_percent_off():
    """Test simple percent off rule"""
    rules = [
        Rule(
            id="R1",
            type="percent_off",
            priority=10,
            group=None,
            stackable=True,
            target=RuleTarget(category="shirt"),
            percent_bp=2000  # 20%
        )
    ]
    
    compiled = compile_ruleset(1, rules)
    
    cart = [
        CartLine(line_id="L1", sku="shirt_a", category="shirt", 
                quantity=1, price_minor=10000)
    ]
    
    customer = CustomerContext(
        customer_id=None,
        channel="app",
        branch=None
    )
    
    result = price_cart(compiled, cart, customer)
    
    # 10000 - 20% = 8000
    assert result.total_minor == 8000
    assert result.discount_minor == 2000


def test_determinism():
    """Test that pricing is deterministic"""
    rules = [
        Rule(
            id="R1",
            type="percent_off",
            priority=10,
            group="G1",
            stackable=False,
            percent_bp=1000  # 10%
        ),
        Rule(
            id="R2",
            type="percent_off",
            priority=10,
            group="G1",
            stackable=False,
            percent_bp=1500  # 15%
        )
    ]
    
    compiled = compile_ruleset(1, rules)
    
    cart = [
        CartLine(line_id="L1", sku="item_a", category="general",
                quantity=1, price_minor=10000)
    ]
    
    customer = CustomerContext(customer_id=None, channel="app", branch=None)
    
    # Run 10 times
    hashes = []
    for _ in range(10):
        result = price_cart(compiled, cart, customer)
        hashes.append(result.result_hash)
    
    # All hashes should be identical
    assert len(set(hashes)) == 1


def test_money_invariant():
    """Test that line discounts sum to total discount"""
    rules = [
        Rule(
            id="R1",
            type="percent_off",
            priority=10,
            group=None,
            stackable=True,
            percent_bp=1000  # 10%
        )
    ]
    
    compiled = compile_ruleset(1, rules)
    
    cart = [
        CartLine(line_id="L1", sku="a", category="general", quantity=2, price_minor=1000),
        CartLine(line_id="L2", sku="b", category="general", quantity=1, price_minor=500)
    ]
    
    customer = CustomerContext(customer_id=None, channel="app", branch=None)
    result = price_cart(compiled, cart, customer)
    
    # Check invariant
    line_sum = sum(result.line_discounts.values())
    assert line_sum == result.discount_minor
    
    # Check total
    assert result.total_minor == result.gross_minor - result.discount_minor
