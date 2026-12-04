"""Try to break the search: random adversarial rule sets, engine vs. brute force.

The oracle enumerates every packing of concrete units with no pruning. If the
engine's bound, symmetry breaking or transposition table ever cut the optimum, the
totals differ and Hypothesis shrinks the cart to a minimal counterexample.
"""
from datetime import datetime, timezone

from hypothesis import HealthCheck, given, settings

from engine.compiler import compile_ruleset
from engine.patterns import Line
from engine.pricer import PricingContext, price_cart
from engine.rules import parse_ruleset
from harness.oracle import oracle_total
from tests.strategies import carts, rulesets

CTX = PricingContext(as_of=datetime(2026, 8, 3, tzinfo=timezone.utc), customer_id="c1")


@settings(max_examples=600, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(rules_json=rulesets(), cart=carts())
def test_engine_matches_exhaustive_oracle(rules_json, cart):
    rules = parse_ruleset(rules_json)
    res = price_cart(compile_ruleset(1, rules), [Line(**l) for l in cart], CTX)
    assert res.trace["search"]["exhaustive"]
    assert res.total_minor == oracle_total(rules, cart, CTX)


@settings(max_examples=300, deadline=None)
@given(rules_json=rulesets(), cart=carts())
def test_money_invariants_hold_on_every_quote(rules_json, cart):
    res = price_cart(compile_ruleset(1, parse_ruleset(rules_json)), [Line(**l) for l in cart], CTX)
    assert res.total_minor == res.gross_minor - res.discount_minor
    assert sum(l.discount_minor for l in res.lines) == res.discount_minor
    assert sum(l.net_minor for l in res.lines) == res.total_minor
    for l in res.lines:
        assert sum(l.unit_net_minor) == l.net_minor
        assert all(0 <= n <= l.unit_price_minor for n in l.unit_net_minor)
    # Trace savings add up to the discount, and every order-level split sums exactly.
    assert sum(a["saving"] for a in res.trace["applied"]) == res.discount_minor
    for a in res.trace["applied"]:
        if a.get("level") == "order":
            assert sum(a["lines"].values()) == a["saving"]


@settings(max_examples=200, deadline=None)
@given(rules_json=rulesets(), cart=carts())
def test_exclusivity_and_unit_use(rules_json, cart):
    rules = parse_ruleset(rules_json)
    by_id = {r.id: r for r in rules}
    res = price_cart(compile_ruleset(1, rules), [Line(**l) for l in cart], CTX)
    groups = [by_id[a["rule"]].group for a in res.trace["applied"] if by_id[a["rule"]].group]
    assert len(groups) == len(set(groups)), "two rules of one exclusivity group applied"
    exclusive_units = [u for a in res.trace["applied"] if a.get("level") != "order"
                       and not by_id[a["rule"]].stackable for u in a["units"]]
    assert len(exclusive_units) == len(set(exclusive_units)), "a unit used by two non-stackable rules"


def test_regression_capped_search_is_not_dominated_by_more_saving():
    """Fuzz-found: under an order threshold, a path with LESS item saving can finish
    better, because it still has room for a pattern the other path cannot afford.
    The transposition table used to cut it (engine 3216, optimum 3206)."""
    rules_json = [
        {"id": "R0", "type": "percent_off", "target": {"skus": ["E"]}, "percent_bp": 500},
        {"id": "R1", "type": "percent_off", "percent_bp": 1000},
        {"id": "R2", "type": "bundle_price", "items": [{"target": {"skus": ["E"]}, "qty": 1}],
         "price_minor": 300},
        {"id": "R3", "type": "order_threshold", "min_subtotal_minor": 4000, "percent_bp": 2000},
        {"id": "R4", "type": "fixed_off", "target": {"skus": ["C"]}, "amount_minor": 200},
        {"id": "R5", "type": "percent_off", "target": {"skus": ["D"]}, "percent_bp": 3333},
        {"id": "R6", "type": "fixed_off", "amount_minor": 100},
    ]
    cart = [
        {"line_id": "L1", "sku": "D", "category": "y", "qty": 1, "price_minor": 250},
        {"line_id": "L2", "sku": "E", "category": "z", "qty": 1, "price_minor": 1000},
        {"line_id": "L3", "sku": "C", "category": "y", "qty": 3, "price_minor": 300},
        {"line_id": "L4", "sku": "A", "category": "x", "qty": 1, "price_minor": 1000},
        {"line_id": "L5", "sku": "B", "category": "x", "qty": 2, "price_minor": 1000},
    ]
    rules = parse_ruleset(rules_json)
    res = price_cart(compile_ruleset(1, rules), [Line(**l) for l in cart], CTX)
    assert res.total_minor == oracle_total(rules, cart, CTX) == 3206
