"""End-to-end tests against the running stack (docker compose up).

    docker compose run --rm harness python -m pytest -m integration

Each test publishes its own rule set and uses fresh customer ids, so tests are
independent of each other and of earlier runs.
"""
import os
import uuid

import pytest

httpx = pytest.importorskip("httpx")
psycopg = pytest.importorskip("psycopg")

pytestmark = pytest.mark.integration

API = os.getenv("API_URL", "http://localhost:8080")
API1 = os.getenv("API1_URL", "http://localhost:8001")
API2 = os.getenv("API2_URL", "http://localhost:8002")
DB = os.getenv("DATABASE_URL", "postgresql://promo:promo@localhost:5434/promotions")


@pytest.fixture(scope="module")
def http():
    try:
        httpx.get(f"{API}/health", timeout=3).raise_for_status()
    except Exception:
        pytest.skip("stack not running")
    with httpx.Client(base_url=API, timeout=30) as c:
        yield c


def publish(http, rules) -> int:
    r = http.post("/rule-sets", json={"rules": rules, "note": "integration test"})
    assert r.status_code == 201, r.text
    v = r.json()["version"]
    assert http.post(f"/rule-sets/{v}/publish").status_code == 200
    return v


def quote(http, lines, customer=None, base=None):
    client = http if base is None else httpx.Client(base_url=base, timeout=30)
    r = client.post("/quotes", json={"lines": lines, "customer": customer or {}})
    assert r.status_code == 201, r.text
    return r.json()


def tag():
    return uuid.uuid4().hex[:8]


SHIRTS = [{"line_id": "shirt", "sku": "SH", "category": "shirt", "qty": 2, "price_minor": 2000},
          {"line_id": "cap", "sku": "CP", "category": "cap", "qty": 1, "price_minor": 1000}]
ONE = [{"line_id": "L1", "sku": "A", "category": "x", "qty": 1, "price_minor": 10000}]


def test_publish_is_atomic_and_replay_uses_the_quotes_version(http):
    t = tag()
    v1 = publish(http, [{"id": f"Y-{t}", "type": "percent_off", "target": {"categories": ["shirt"]}, "percent_bp": 4000}])
    q1 = quote(http, SHIRTS)
    assert q1["version"] == v1 and q1["total_minor"] == 3400
    # Both replicas switch together: the pointer is read per quote.
    v2 = publish(http, [{"id": f"Z-{t}", "type": "percent_off", "percent_bp": 1000}])
    for base in (API1, API2):
        q = quote(http, SHIRTS, base=base)
        assert q["version"] == v2 and q["total_minor"] == 4500
        assert all(a["rule"] == f"Z-{t}" for a in q["trace"]["applied"])
    replay = http.get(f"/quotes/{q1['quote_id']}/replay").json()
    assert replay["matches"] and replay["version"] == v1
    assert replay["replay"]["total_minor"] == 3400 and replay["trace"] == q1["trace"]


def test_order_is_idempotent_per_quote(http):
    publish(http, [{"id": f"P-{tag()}", "type": "percent_off", "percent_bp": 1000}])
    q = quote(http, ONE, {"customer_id": f"c-{tag()}"})
    a = http.post("/orders", json={"quote_id": q["quote_id"]})
    b = http.post("/orders", json={"quote_id": q["quote_id"]})
    assert (a.status_code, b.status_code) == (201, 200)
    assert a.json()["order_id"] == b.json()["order_id"]


def test_lost_claim_race_reprices_without_the_offer_and_says_why(http):
    rid = f"ONCE-{tag()}"
    publish(http, [{"id": rid, "type": "percent_off", "percent_bp": 2000, "limits": {"once_per_days": 30}}])
    cust = {"customer_id": f"c-{tag()}"}
    q1, q2 = quote(http, ONE, cust, base=API1), quote(http, ONE, cust, base=API2)
    assert q1["total_minor"] == q2["total_minor"] == 8000  # quoting is read-only: both see it
    o1 = httpx.post(f"{API1}/orders", json={"quote_id": q1["quote_id"]}).json()
    o2 = httpx.post(f"{API2}/orders", json={"quote_id": q2["quote_id"]}).json()
    assert o1["total_minor"] == 8000 and not o1["repriced"]
    assert o2["total_minor"] == 10000 and o2["repriced"] and o2["quote_id"] != q2["quote_id"]
    assert {"rule": rid, "reason": "customer_limit:claimed_by_concurrent_order"} in o2["trace"]["rejected"]


def test_cancel_releases_and_confirm_locks_for_30_days(http):
    rid = f"ONCE-{tag()}"
    publish(http, [{"id": rid, "type": "percent_off", "percent_bp": 2000, "limits": {"once_per_days": 30}}])
    cust = {"customer_id": f"c-{tag()}"}
    o = http.post("/orders", json={"quote_id": quote(http, ONE, cust)["quote_id"]}).json()
    held = quote(http, ONE, cust)  # a pending order holds the offer
    assert held["total_minor"] == 10000
    assert http.post(f"/orders/{o['order_id']}/cancel").json()["status"] == "CANCELLED"
    q = quote(http, ONE, cust)
    assert q["total_minor"] == 8000  # released
    o = http.post("/orders", json={"quote_id": q["quote_id"]}).json()
    c = http.post(f"/orders/{o['order_id']}/confirm")
    assert c.status_code == 200 and c.json()["claims"][0]["state"] == "CONFIRMED"
    assert http.post(f"/orders/{o['order_id']}/confirm").status_code == 200  # idempotent
    later = quote(http, ONE, cust)
    assert later["total_minor"] == 10000
    assert {"rule": rid, "reason": "customer_limit:once_per_30_days"} in later["trace"]["rejected"]


def test_abandoned_order_hold_expires_by_itself(http):
    rid = f"ONCE-{tag()}"
    publish(http, [{"id": rid, "type": "percent_off", "percent_bp": 2000, "limits": {"once_per_days": 30}}])
    cust = {"customer_id": f"c-{tag()}"}
    abandoned = http.post("/orders", json={"quote_id": quote(http, ONE, cust)["quote_id"]}).json()
    with psycopg.connect(DB, autocommit=True) as conn:  # fast-forward the clock for this order only
        conn.execute("UPDATE orders SET hold_expires_at = now() - interval '1 second' WHERE id = %s",
                     (abandoned["order_id"],))
        conn.execute("UPDATE offer_claims SET expires_at = now() - interval '1 second' WHERE order_id = %s",
                     (abandoned["order_id"],))
    q = quote(http, ONE, cust)
    assert q["total_minor"] == 8000  # free again, no API call needed
    fresh = http.post("/orders", json={"quote_id": q["quote_id"]}).json()
    assert fresh["total_minor"] == 8000
    late = http.post(f"/orders/{abandoned['order_id']}/confirm")
    assert late.status_code == 409 and late.json()["error"] == "order_expired"
    assert http.post(f"/orders/{fresh['order_id']}/confirm").status_code == 200


def test_partial_return_refunds_allocated_net(http):
    publish(http, [{"id": f"TEN-{tag()}", "type": "order_threshold", "min_subtotal_minor": 0, "amount_minor": 1000}])
    lines = [{"line_id": f"L{i}", "sku": f"S{i}", "category": "x", "qty": 1, "price_minor": 1000} for i in (1, 2, 3)]
    q = quote(http, lines, {"customer_id": f"c-{tag()}"})
    assert [l["discount_minor"] for l in q["lines"]] == [333, 333, 334]
    o = http.post("/orders", json={"quote_id": q["quote_id"]}).json()
    http.post(f"/orders/{o['order_id']}/confirm").raise_for_status()
    r = http.post(f"/orders/{o['order_id']}/returns", json={"line_id": "L3", "qty": 1})
    assert r.json()["refund_minor"] == 666
    again = http.post(f"/orders/{o['order_id']}/returns", json={"line_id": "L3", "qty": 1})
    assert again.status_code == 409  # no double refund


def test_nth_visit_counts_confirmed_orders_this_month(http):
    publish(http, [{"id": f"V3-{tag()}", "type": "percent_off", "percent_bp": 5000, "conditions": {"nth_visit": 3}}])
    cust = {"customer_id": f"c-{tag()}"}
    totals = []
    for _ in range(4):
        q = quote(http, ONE, cust)
        totals.append(q["total_minor"])
        o = http.post("/orders", json={"quote_id": q["quote_id"]}).json()
        http.post(f"/orders/{o['order_id']}/confirm").raise_for_status()
    assert totals == [10000, 10000, 5000, 10000]


def test_simulation_reprices_past_quotes_under_a_draft(http):
    t = tag()
    publish(http, [{"id": f"BASE-{t}", "type": "percent_off", "percent_bp": 1000}])
    for _ in range(3):
        quote(http, ONE)
    draft = http.post("/rule-sets", json={"rules": [{"id": f"DRAFT-{t}", "type": "percent_off", "percent_bp": 3000}]}).json()
    sim = http.post(f"/rule-sets/{draft['version']}/simulate", json={}).json()
    assert sim["quotes"] >= 3 and sim["rule_usage"].get(f"DRAFT-{t}", 0) >= 3
    assert sim["delta_minor"] == sim["simulated_total_minor"] - sim["original_total_minor"]


def test_invalid_rule_set_is_rejected_with_reasons(http):
    r = http.post("/rule-sets", json={"rules": [{"id": "X", "type": "percent_off", "percent_bp": 0}]})
    assert r.status_code == 422 and "percent_bp" in r.text


def test_bad_cart_is_422(http):
    r = http.post("/quotes", json={"lines": [ONE[0], ONE[0]]})
    assert r.status_code == 422
