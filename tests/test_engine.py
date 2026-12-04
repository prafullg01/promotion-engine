"""Engine behaviour beyond the golden pack: determinism, budget, index, validation."""
import random
from datetime import datetime, timezone

import pytest
from hypothesis import given, settings

from engine.compiler import compile_ruleset
from engine.patterns import Line
from engine.pricer import PricingContext, price_cart
from engine.rules import RuleError, parse_ruleset
from harness import gen
from harness.oracle import oracle_total
from tests.strategies import carts, rulesets

CTX = PricingContext(as_of=datetime(2026, 8, 3, tzinfo=timezone.utc), customer_id="c1")


def lines(raw):
    return [Line(**l) for l in raw]


@pytest.fixture(scope="module")
def big():
    return compile_ruleset(7, parse_ruleset(gen.ruleset("A")))


def test_same_cart_1000_times_same_total_trace_and_hash(big):
    cart = lines(gen.cart(random.Random(3)))
    first = price_cart(big, cart, CTX)
    for _ in range(999):
        again = price_cart(big, cart, CTX)
        assert (again.total_minor, again.trace, again.result_hash) == \
               (first.total_minor, first.trace, first.result_hash)


def test_trace_records_version_and_only_that_versions_rules(big):
    res = price_cart(big, lines(gen.cart(random.Random(4))), CTX)
    assert res.trace["version"] == 7
    ids = [a["rule"] for a in res.trace["applied"]] + [r["rule"] for r in res.trace["rejected"]]
    assert ids and all(i.startswith("A-") for i in ids)


def test_index_only_evaluates_relevant_rules(big):
    cart = [{"line_id": "L1", "sku": "sku0001", "category": "cat01", "qty": 1, "price_minor": 999}]
    res = price_cart(big, lines(cart), CTX)
    considered = len(res.trace["applied"]) + len(res.trace["rejected"])
    assert considered < 60, f"index let {considered} of 500 rules through for a 1-line cart"


@settings(max_examples=300, deadline=None)
@given(rules_json=rulesets(max_rules=6), cart=carts(max_lines=4, max_units=7))
def test_budget_cut_result_is_valid_and_its_reported_gap_is_honest(rules_json, cart):
    """With almost no budget the answer is still a valid price, and the true optimum is
    within the reported max_missed_saving (i.e. the dual bound is admissible)."""
    rules = [r for r in parse_ruleset(rules_json) if not r.is_order_level]
    res = price_cart(compile_ruleset(1, rules), lines(cart), CTX, node_budget=1)
    assert sum(l.net_minor for l in res.lines) == res.total_minor
    gap = res.trace["search"]["max_missed_saving"]
    assert gap >= 0
    optimum = oracle_total(rules, cart, CTX)
    assert optimum <= res.total_minor <= optimum + gap
    if res.trace["search"]["exhaustive"]:
        assert res.total_minor == optimum


def test_budget_exhaustion_is_reported_with_a_gap():
    adversarial = compile_ruleset(1, parse_ruleset(gen.ruleset("ADV", profile="adversarial")))
    res = price_cart(adversarial, lines(gen.cart(random.Random(1))), CTX, node_budget=50)
    assert res.trace["search"]["exhaustive"] is False
    assert res.trace["search"]["max_missed_saving"] > 0


def test_unit_nets_support_partial_returns():
    rules = parse_ruleset([{"id": "TEN", "type": "order_threshold", "min_subtotal_minor": 0, "amount_minor": 1000}])
    cart = [{"line_id": f"L{i}", "sku": f"S{i}", "category": "x", "qty": 1, "price_minor": 1000} for i in (1, 2, 3)]
    res = price_cart(compile_ruleset(1, rules), lines(cart), CTX)
    l3 = next(l for l in res.lines if l.line_id == "L3")
    assert l3.discount_minor == 334
    assert res.discount_minor - l3.discount_minor == 666  # discount the customer keeps


def test_once_per_days_needs_a_customer():
    rules = parse_ruleset([{"id": "ONCE", "type": "percent_off", "percent_bp": 1000, "limits": {"once_per_days": 30}}])
    anon = PricingContext(as_of=CTX.as_of, customer_id=None)
    res = price_cart(compile_ruleset(1, rules), lines([{"line_id": "L", "sku": "A", "category": "x", "qty": 1,
                                                          "price_minor": 1000}]), anon)
    assert res.total_minor == 1000
    assert res.trace["rejected"] == [{"rule": "ONCE", "reason": "customer_limit:requires_customer_id"}]


def test_excluded_rule_reason_is_traced():
    rules = parse_ruleset([{"id": "ONCE", "type": "percent_off", "percent_bp": 1000, "limits": {"once_per_days": 30}}])
    ctx = PricingContext(as_of=CTX.as_of, customer_id="c", excluded={"ONCE": "customer_limit:claimed_by_concurrent_order"})
    res = price_cart(compile_ruleset(1, rules), lines([{"line_id": "L", "sku": "A", "category": "x", "qty": 1,
                                                          "price_minor": 1000}]), ctx)
    assert res.trace["rejected"] == [{"rule": "ONCE", "reason": "customer_limit:claimed_by_concurrent_order"}]


@pytest.mark.parametrize("bad, msg", [
    ({"id": "X", "type": "percent_off", "percent_bp": 0}, "percent_bp"),
    ({"id": "X", "type": "percent_off", "percent_bp": 20000}, "percent_bp"),
    ({"id": "X", "type": "nope"}, "unknown type"),
    ({"id": "X", "type": "fixed_off", "amount_minor": 1.5}, "integer"),
    ({"id": "X", "type": "order_threshold", "min_subtotal_minor": 10, "amount_minor": 5, "percent_bp": 5}, "exactly one"),
    ({"id": "X", "type": "percent_off", "percent_bp": 100, "stackable": True, "group": "g"}, "stackable"),
    ({"id": "X", "type": "bundle_price", "items": [], "price_minor": 100}, "bundle"),
    ({"id": "X", "type": "buy_x_get_y", "buy": {"qty": 0}, "get": {"qty": 1}}, "qty"),
])
def test_invalid_rules_are_rejected(bad, msg):
    with pytest.raises(RuleError, match=msg):
        parse_ruleset([bad])


def test_duplicate_rule_ids_rejected():
    r = {"id": "X", "type": "percent_off", "percent_bp": 100}
    with pytest.raises(RuleError, match="duplicate"):
        parse_ruleset([r, r])


def test_cart_validation():
    c = compile_ruleset(1, [])
    with pytest.raises(ValueError):
        price_cart(c, [], CTX)
    dup = [Line("L", "A", "x", 1, 100), Line("L", "B", "x", 1, 100)]
    with pytest.raises(ValueError, match="duplicate"):
        price_cart(c, dup, CTX)


def test_validity_window_and_channel():
    rules = parse_ruleset([
        {"id": "LATER", "type": "percent_off", "percent_bp": 1000,
         "conditions": {"valid_from": "2027-01-01T00:00:00+00:00"}},
        {"id": "TILL", "type": "percent_off", "percent_bp": 1000, "conditions": {"channels": ["till"]}},
    ])
    res = price_cart(compile_ruleset(1, rules), [Line("L", "A", "x", 1, 1000)], CTX)
    assert {r["rule"]: r["reason"] for r in res.trace["rejected"]} == {
        "LATER": "inactive:not_started", "TILL": "condition_failed:channel"}
