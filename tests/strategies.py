"""Hypothesis strategies for random carts and adversarial rule sets."""
from hypothesis import strategies as st

SKUS = {"A": "x", "B": "x", "C": "y", "D": "y", "E": "z"}


def targets():
    return st.one_of(
        st.just({}),
        st.sampled_from(sorted(SKUS)).map(lambda s: {"skus": [s]}),
        st.sampled_from(["x", "y", "z"]).map(lambda c: {"categories": [c]}),
    )


prices = st.sampled_from([100, 250, 300, 399, 500, 999, 1000, 1500, 2000])


@st.composite
def carts(draw, max_lines=4, max_units=7):
    skus = draw(st.lists(st.sampled_from(sorted(SKUS)), min_size=1, max_size=max_lines, unique=True))
    lines, units = [], 0
    for i, s in enumerate(skus):
        q = draw(st.integers(min_value=1, max_value=max(1, min(3, max_units - units - (len(skus) - i - 1)))))
        units += q
        lines.append({"line_id": f"L{i + 1}", "sku": s, "category": SKUS[s], "qty": q,
                      "price_minor": draw(prices)})
    return lines


@st.composite
def rule(draw, rid):
    kind = draw(st.sampled_from(["percent_off", "fixed_off", "buy_x_get_y", "bundle_price", "order_threshold"]))
    group = draw(st.sampled_from([None, None, "g1", "g2"]))
    r = {"id": rid, "type": kind, "priority": draw(st.integers(min_value=0, max_value=3))}
    if kind in ("percent_off", "fixed_off"):
        r["target"] = draw(targets())
        if kind == "percent_off":
            r["percent_bp"] = draw(st.sampled_from([500, 1000, 2500, 3333, 4000, 5000]))
        else:
            r["amount_minor"] = draw(st.sampled_from([50, 100, 200, 400]))
        if draw(st.booleans()) and group is None:
            r["stackable"] = True
    elif kind == "buy_x_get_y":
        r["buy"] = {"target": draw(targets()), "qty": draw(st.integers(min_value=1, max_value=2))}
        r["get"] = {"target": draw(targets()), "qty": 1,
                    "percent_bp": draw(st.sampled_from([5000, 10000]))}
    elif kind == "bundle_price":
        n = draw(st.integers(min_value=1, max_value=2))
        r["items"] = [{"target": draw(targets()), "qty": draw(st.integers(min_value=1, max_value=2))}
                      for _ in range(n)]
        r["price_minor"] = draw(st.sampled_from([300, 600, 900, 1500, 2500]))
    else:
        r["min_subtotal_minor"] = draw(st.sampled_from([0, 500, 1000, 2000, 4000]))
        if draw(st.booleans()):
            r["percent_bp"] = draw(st.sampled_from([500, 1000, 2000]))
        else:
            r["amount_minor"] = draw(st.sampled_from([100, 300, 700]))
        r["stackable"] = draw(st.booleans())
    if group:
        r["group"] = group
    return r


@st.composite
def rulesets(draw, max_rules=5):
    n = draw(st.integers(min_value=1, max_value=max_rules))
    return [draw(rule(f"R{i}")) for i in range(n)]
