#!/usr/bin/env python3
"""Quick system test - verify basic functionality"""
import sys
from engine.models import CartLine, CustomerContext, Rule, RuleTarget
from engine.compiler import compile_ruleset
from engine.pricer import price_cart
from engine.money import spread_discount


def test_money_spread():
    """Test exact spread: 1000 over [1000,1000,1000] = [333,333,334]"""
    result = spread_discount(1000, [1000, 1000, 1000])
    assert result == [333, 333, 334], f"Expected [333,333,334], got {result}"
    assert sum(result) == 1000
    print("[OK] Money spread: OK")


def test_simple_pricing():
    """Test simple percent off pricing"""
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
        CartLine(
            line_id="L1",
            sku="shirt_a",
            category="shirt",
            quantity=1,
            price_minor=10000
        )
    ]
    
    customer = CustomerContext(
        customer_id=None,
        channel="app",
        branch=None
    )
    
    result = price_cart(compiled, cart, customer)
    
    # 10000 - 20% = 8000
    assert result.total_minor == 8000, f"Expected 8000, got {result.total_minor}"
    assert result.discount_minor == 2000
    print("[OK] Simple pricing: OK")


def test_determinism():
    """Test pricing is deterministic"""
    rules = [
        Rule(
            id="R1",
            type="percent_off",
            priority=10,
            group=None,
            stackable=True,
            percent_bp=1500
        )
    ]
    
    compiled = compile_ruleset(1, rules)
    
    cart = [
        CartLine(line_id="L1", sku="item_a", category="general",
                quantity=1, price_minor=10000)
    ]
    
    customer = CustomerContext(customer_id=None, channel="app", branch=None)
    
    hashes = []
    for _ in range(10):
        result = price_cart(compiled, cart, customer)
        hashes.append(result.result_hash)
    
    assert len(set(hashes)) == 1, "Pricing not deterministic!"
    print("[OK] Determinism: OK")


def test_money_invariant():
    """Test line discounts sum to total"""
    rules = [
        Rule(
            id="R1",
            type="percent_off",
            priority=10,
            group=None,
            stackable=True,
            percent_bp=1000
        )
    ]
    
    compiled = compile_ruleset(1, rules)
    
    cart = [
        CartLine(line_id="L1", sku="a", category="general", quantity=2, price_minor=1000),
        CartLine(line_id="L2", sku="b", category="general", quantity=1, price_minor=500)
    ]
    
    customer = CustomerContext(customer_id=None, channel="app", branch=None)
    result = price_cart(compiled, cart, customer)
    
    line_sum = sum(result.line_discounts.values())
    assert line_sum == result.discount_minor, \
        f"Line sum {line_sum} != total discount {result.discount_minor}"
    print("[OK] Money invariant: OK")


def main():
    print("=" * 60)
    print("SYSTEM TEST")
    print("=" * 60)
    print()
    
    try:
        test_money_spread()
        test_simple_pricing()
        test_determinism()
        test_money_invariant()
        
        print()
        print("=" * 60)
        print("ALL TESTS PASSED")
        print("=" * 60)
        return 0
    
    except AssertionError as e:
        print(f"\n[FAIL] TEST FAILED: {e}")
        return 1
    except Exception as e:
        print(f"\n[ERROR] ERROR: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == '__main__':
    sys.exit(main())
