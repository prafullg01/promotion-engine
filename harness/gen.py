"""Deterministic data generator: catalog, 500-rule sets and 30-line carts.

Every rule id carries a tag (e.g. "A-0042") naming the rule set it belongs to, so
the load test can prove that no quote mixes rules from two versions.
"""
from __future__ import annotations

import random

CATEGORIES = [f"cat{i:02d}" for i in range(40)]
SKUS = [(f"sku{i:04d}", CATEGORIES[i % len(CATEGORIES)]) for i in range(2000)]
PRICES = [199, 250, 499, 799, 999, 1250, 1499, 1999, 2499, 3999]


def ruleset(tag: str, n: int = 500, seed: int = 7, profile: str = "realistic") -> list[dict]:
    """profile="realistic": multi-unit offers name specific SKUs (meal deals, "buy 2
    of these 4 lines"), as real promotion calendars do. profile="adversarial": they
    span whole categories, so a 30-line cart becomes one large coupled search."""
    rnd = random.Random(f"{tag}:{seed}:{profile}")
    wide = profile == "adversarial"
    rules = []
    for i in range(n):
        rid = f"{tag}-{i:04d}"
        kind = rnd.choices(
            ["percent_off", "fixed_off", "buy_x_get_y", "bundle_price", "order_threshold"],
            weights=[45, 20, 15, 15, 5])[0]
        r: dict = {"id": rid, "type": kind, "priority": rnd.randint(0, 9)}
        sku, cat = rnd.choice(SKUS)
        target = {"skus": [s for s, _ in rnd.sample(SKUS, rnd.randint(1, 30))]} if rnd.random() < 0.6 \
            else {"categories": [cat]}
        if kind == "percent_off":
            r |= {"target": target, "percent_bp": rnd.choice([500, 1000, 1500, 2000, 2500, 3000])}
            if rnd.random() < 0.15:
                r["stackable"] = True
        elif kind == "fixed_off":
            r |= {"target": target, "amount_minor": rnd.choice([50, 100, 150, 200, 300])}
        elif kind == "buy_x_get_y":
            pool = {"categories": [cat]} if wide else {"skus": [s for s, _ in rnd.sample(SKUS, rnd.randint(1, 6))]}
            r |= {"buy": {"target": pool, "qty": rnd.choice([1, 2, 3])},
                  "get": {"target": pool, "qty": 1, "percent_bp": rnd.choice([5000, 10000])}}
        elif kind == "bundle_price":
            picks = rnd.sample(SKUS, 2 if wide else rnd.randint(2, 3))
            r |= {"items": [{"target": {"categories": [c]} if wide else {"skus": [s]}, "qty": 1}
                            for s, c in picks],
                  "price_minor": rnd.choice([999, 1499, 1999, 2999])}
        else:
            r |= {"min_subtotal_minor": rnd.choice([5000, 10000, 20000]),
                  "amount_minor": rnd.choice([500, 1000, 1500])}
        if not r.get("stackable") and rnd.random() < 0.3:
            r["group"] = f"grp{rnd.randint(0, 19)}"
        if rnd.random() < 0.1:
            r["conditions"] = {"channels": [rnd.choice(["app", "till"])]}
        rules.append(r)
    return rules


def cart(rnd: random.Random, n_lines: int = 30) -> list[dict]:
    return [{"line_id": f"L{i + 1}", "sku": sku, "category": cat, "qty": rnd.randint(1, 3),
             "price_minor": rnd.choice(PRICES)}
            for i, (sku, cat) in enumerate(rnd.sample(SKUS, n_lines))]
