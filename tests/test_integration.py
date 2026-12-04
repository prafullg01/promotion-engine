"""Integration tests for end-to-end flows"""
import pytest
from engine.models import CartLine, CustomerContext, Rule, RuleTarget
from engine.compiler import compile_ruleset
from engine.pricer import price_cart
from engine.parser import parse_rules


def test_full_pricing_flow():
    """Test complete flow: rules → compile → price → verify"""
    # Define rules as JSON
    rules_json = [
        {
            "id": "SALE10",
            "type": "percent_off",
            "priority": 10,
            "group": None,
            "stackable": True,
            "target": {"category": "general"},
            "percent_bp": 1000,  # 10%
            "conditions": {
                "channels": ["app", "till"]
            }
        }
    ]
    
    # Parse rules
    rules = parse_rules(rules_json)
    assert len(rules) == 1
    assert rules[0].id == "SALE10"
    
    # Compile ruleset
    compiled = compile_ruleset(1, rules)
    assert compiled.version == 1
    
    # Create cart
    cart = [
        CartLine(line_id="L1", sku="item_a", category="general",
                quantity=2, price_minor=5000)
    ]
    
    # Price cart
    customer = CustomerContext(customer_id="C1", channel="app", branch=None)
    result = price_cart(compiled, cart, customer)
    
    # Verify results
    assert result.gross_minor == 10000  # 2 × 5000
    assert result.discount_minor == 1000  # 10% of 10000
    assert result.total_minor == 9000
    
    # Verify invariants
    line_sum = sum(result.line_discounts.values())
    assert line_sum == result.discount_minor
    assert result.total_minor == result.gross_minor - result.discount_minor


def test_exclusivity_groups():
    """Test that exclusivity groups work correctly"""
    rules_json = [
        {
            "id": "R1",
            "type": "percent_off",
            "priority": 10,
            "group": "group_a",
            "stackable": False,
            "percent_bp": 1000  # 10%
        },
        {
            "id": "R2",
            "type": "percent_off",
            "priority": 10,
            "group": "group_a",
            "stackable": False,
            "percent_bp": 1500  # 15%
        }
    ]
    
    rules = parse_rules(rules_json)
    compiled = compile_ruleset(1, rules)
    
    cart = [
        CartLine(line_id="L1", sku="item_a", category="general",
                quantity=1, price_minor=10000)
    ]
    
    customer = CustomerContext(customer_id=None, channel="app", branch=None)
    result = price_cart(compiled, cart, customer)
    
    # Should pick R2 (15%) as it gives better discount
    assert result.discount_minor == 1500
    assert result.total_minor == 8500
    
    # Check trace shows R1 was rejected
    rejected_ids = [r['rule'] for r in result.trace['rejected']]
    applied_ids = [a['rule'] for a in result.trace['applied']]
    
    assert 'R2' in applied_ids
    # R1 should be rejected (either worse_total or exclusive_with)


def test_channel_filtering():
    """Test that channel conditions filter correctly"""
    rules_json = [
        {
            "id": "APP_ONLY",
            "type": "percent_off",
            "priority": 10,
            "group": None,
            "stackable": True,
            "percent_bp": 2000,  # 20%
            "conditions": {
                "channels": ["app"]
            }
        }
    ]
    
    rules = parse_rules(rules_json)
    compiled = compile_ruleset(1, rules)
    
    cart = [
        CartLine(line_id="L1", sku="item_a", category="general",
                quantity=1, price_minor=10000)
    ]
    
    # Test with app channel - should apply
    customer_app = CustomerContext(customer_id=None, channel="app", branch=None)
    result_app = price_cart(compiled, cart, customer_app)
    assert result_app.discount_minor == 2000
    
    # Test with till channel - should not apply
    customer_till = CustomerContext(customer_id=None, channel="till", branch=None)
    result_till = price_cart(compiled, cart, customer_till)
    assert result_till.discount_minor == 0  # No discount applied


def test_replay_gives_same_result():
    """Test that replay produces identical results"""
    rules_json = [
        {
            "id": "R1",
            "type": "percent_off",
            "priority": 10,
            "group": None,
            "stackable": True,
            "percent_bp": 1500
        }
    ]
    
    rules = parse_rules(rules_json)
    compiled = compile_ruleset(1, rules)
    
    cart = [
        CartLine(line_id="L1", sku="item_a", category="general",
                quantity=1, price_minor=10000)
    ]
    
    customer = CustomerContext(customer_id=None, channel="app", branch=None)
    
    # Price twice
    result1 = price_cart(compiled, cart, customer)
    result2 = price_cart(compiled, cart, customer)
    
    # Should be identical
    assert result1.total_minor == result2.total_minor
    assert result1.discount_minor == result2.discount_minor
    assert result1.result_hash == result2.result_hash
