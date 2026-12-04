#!/usr/bin/env python3
"""
Demo script showing the promotion engine in action
Run this to see the system working end-to-end
"""
from engine.models import CartLine, CustomerContext
from engine.parser import parse_rules
from engine.compiler import compile_ruleset
from engine.pricer import price_cart


def demo():
    print("=" * 70)
    print("PROMOTION ENGINE DEMO")
    print("=" * 70)
    
    # 1. Define promotion rules
    print("\n1. CREATING PROMOTION RULES")
    print("-" * 70)
    
    rules_json = [
        {
            "id": "SUMMER20",
            "type": "percent_off",
            "priority": 10,
            "group": None,
            "stackable": True,
            "target": {"category": "clothing"},
            "percent_bp": 2000,  # 20%
            "conditions": {
                "channels": ["app", "till"]
            }
        },
        {
            "id": "SAVE5",
            "type": "fixed_off",
            "priority": 5,
            "group": None,
            "stackable": True,
            "fixed_minor": 500,  # $5 off per item
            "conditions": {
                "channels": ["app"]
            }
        }
    ]
    
    print(f"Created {len(rules_json)} promotion rules:")
    for rule in rules_json:
        print(f"  - {rule['id']}: {rule['type']}")
    
    # 2. Parse and compile rules
    print("\n2. PARSING AND COMPILING RULES")
    print("-" * 70)
    
    rules = parse_rules(rules_json)
    compiled = compile_ruleset(version=1, rules=rules)
    print(f"Compiled ruleset version {compiled.version}")
    print(f"  Rules indexed: {len(compiled.rules)}")
    print(f"  Global rules: {len(compiled.global_rules)}")
    
    # 3. Create a shopping cart
    print("\n3. CREATING SHOPPING CART")
    print("-" * 70)
    
    cart = [
        CartLine(
            line_id="L1",
            sku="SHIRT001",
            category="clothing",
            quantity=2,
            price_minor=3000  # $30 each
        ),
        CartLine(
            line_id="L2",
            sku="PANTS001",
            category="clothing",
            quantity=1,
            price_minor=5000  # $50
        )
    ]
    
    gross_total = sum(line.price_minor * line.quantity for line in cart)
    print(f"Cart items:")
    for line in cart:
        print(f"  - {line.sku}: {line.quantity} x ${line.price_minor/100:.2f} = ${line.price_minor * line.quantity / 100:.2f}")
    print(f"Gross total: ${gross_total/100:.2f}")
    
    # 4. Price the cart
    print("\n4. PRICING WITH PROMOTIONS")
    print("-" * 70)
    
    customer = CustomerContext(
        customer_id="CUST001",
        channel="app",
        branch=None
    )
    
    result = price_cart(compiled, cart, customer)
    
    print(f"Gross:    ${result.gross_minor/100:.2f}")
    print(f"Discount: ${result.discount_minor/100:.2f}")
    print(f"Total:    ${result.total_minor/100:.2f}")
    print(f"\nSavings:  ${result.discount_minor/100:.2f} ({100 * result.discount_minor / result.gross_minor:.1f}%)")
    
    # 5. Show applied promotions
    print("\n5. APPLIED PROMOTIONS")
    print("-" * 70)
    
    if result.applied_rules:
        rules_applied = {}
        for allocation in result.applied_rules:
            if allocation.rule_id not in rules_applied:
                rules_applied[allocation.rule_id] = 0
            rules_applied[allocation.rule_id] += allocation.saving_minor
        
        for rule_id, saving in rules_applied.items():
            print(f"  - {rule_id}: Saved ${saving/100:.2f}")
    else:
        print("  No promotions applied")
    
    # 6. Verify invariants
    print("\n6. VERIFYING INVARIANTS")
    print("-" * 70)
    
    # Check: line discounts sum to total discount
    line_sum = sum(result.line_discounts.values())
    check1 = line_sum == result.discount_minor
    print(f"  Line discounts sum: {'PASS' if check1 else 'FAIL'}")
    
    # Check: total = gross - discount
    check2 = result.total_minor == result.gross_minor - result.discount_minor
    print(f"  Total calculation: {'PASS' if check2 else 'FAIL'}")
    
    # Check: no negative nets
    check3 = all(net >= 0 for net in result.unit_nets.values())
    print(f"  No negative nets: {'PASS' if check3 else 'FAIL'}")
    
    if check1 and check2 and check3:
        print("\n  ALL INVARIANTS PASS ✓")
    
    # 7. Show determinism
    print("\n7. TESTING DETERMINISM")
    print("-" * 70)
    
    result2 = price_cart(compiled, cart, customer)
    is_deterministic = result.result_hash == result2.result_hash
    print(f"  Hash 1: {result.result_hash}")
    print(f"  Hash 2: {result2.result_hash}")
    print(f"  Deterministic: {'YES ✓' if is_deterministic else 'NO ✗'}")
    
    print("\n" + "=" * 70)
    print("DEMO COMPLETE")
    print("=" * 70)


if __name__ == '__main__':
    demo()
