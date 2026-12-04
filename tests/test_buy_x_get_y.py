"""Tests for buy X get Y rules"""
import pytest
from engine.models import CartLine, CustomerContext, Rule, RuleTarget, BuyXGetYSpec
from engine.compiler import compile_ruleset
from engine.pricer import price_cart


def test_buy_2_get_1_free():
    """Test buy 2 get 1 free"""
    rules = [
        Rule(
            id="BUY2GET1",
            type="buy_x_get_y",
            priority=10,
            group=None,
            stackable=False,
            buy_x_get_y=BuyXGetYSpec(
                buy_target=RuleTarget(category="shirt"),
                buy_quantity=2,
                get_target=RuleTarget(category="cap"),
                get_quantity=1
            )
        )
    ]
    
    compiled = compile_ruleset(1, rules)
    
    # Cart: 2 shirts at $20 each, 1 cap at $10
    cart = [
        CartLine(line_id="L1", sku="shirt_a", category="shirt",
                quantity=2, price_minor=2000),
        CartLine(line_id="L2", sku="cap_a", category="cap",
                quantity=1, price_minor=1000)
    ]
    
    customer = CustomerContext(customer_id=None, channel="app", branch=None)
    result = price_cart(compiled, cart, customer)
    
    # Should save $10 (cap is free)
    # Total: 2*2000 + 1*1000 - 1000 = 4000
    assert result.discount_minor == 1000
    assert result.total_minor == 4000


def test_buy_x_get_y_multiple_applications():
    """Test buy X get Y can apply multiple times"""
    rules = [
        Rule(
            id="BUY1GET1",
            type="buy_x_get_y",
            priority=10,
            group=None,
            stackable=False,
            buy_x_get_y=BuyXGetYSpec(
                buy_target=RuleTarget(category="item"),
                buy_quantity=1,
                get_target=RuleTarget(category="item"),
                get_quantity=1
            )
        )
    ]
    
    compiled = compile_ruleset(1, rules)
    
    # Cart: 4 items at $10 each
    # Should apply twice: buy 1 get 1, buy 1 get 1
    cart = [
        CartLine(line_id="L1", sku="item_a", category="item",
                quantity=4, price_minor=1000)
    ]
    
    customer = CustomerContext(customer_id=None, channel="app", branch=None)
    result = price_cart(compiled, cart, customer)
    
    # Should save 2 items = $20
    assert result.discount_minor == 2000
    assert result.total_minor == 2000


def test_buy_x_get_y_insufficient_items():
    """Test buy X get Y when not enough items"""
    rules = [
        Rule(
            id="BUY3GET1",
            type="buy_x_get_y",
            priority=10,
            group=None,
            stackable=False,
            buy_x_get_y=BuyXGetYSpec(
                buy_target=RuleTarget(category="item"),
                buy_quantity=3,
                get_target=RuleTarget(category="item"),
                get_quantity=1
            )
        )
    ]
    
    compiled = compile_ruleset(1, rules)
    
    # Cart: only 2 items (need 3+1=4)
    cart = [
        CartLine(line_id="L1", sku="item_a", category="item",
                quantity=2, price_minor=1000)
    ]
    
    customer = CustomerContext(customer_id=None, channel="app", branch=None)
    result = price_cart(compiled, cart, customer)
    
    # Rule doesn't apply
    assert result.discount_minor == 0
    assert result.total_minor == 2000
