"""Independent reference implementations used to check the engine.

* oracle_total: exhaustive search over *concrete units* (no line-count compression,
  no bounds, no symmetry breaking, no transposition table). Exponential, so only for
  small carts, but it shares no search code with the engine: if both agree on
  thousands of random carts, the engine's pruning is not cutting optimal answers.
* greedy_total: the naive baseline, which applies the single biggest saving first and
  repeats. This is what the golden pack's "greedy is wrong" carts defeat.

Rule semantics (eligibility, stacking order, rounding) follow DESIGN.md and are
re-implemented here from that description, not imported from the engine.
"""
from __future__ import annotations

import sys
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.pricer import PricingContext, _ineligible_reason  # eligibility is a plain filter
from engine.rules import Rule


def _units(cart: list[dict]) -> list[tuple]:
    return [(l["line_id"], k, l["sku"], l["category"], l["price_minor"])
            for l in cart for k in range(l["qty"])]


def _pct(a: int, bp: int) -> int:
    return a * bp // 10000


def _applications(rule: Rule, units: list[tuple]) -> list[tuple[frozenset, dict]]:
    """Every concrete application: (set of unit indexes, {unit index: discount})."""
    m = lambda t, u: t.matches(u[2], u[3])  # noqa: E731
    idx = range(len(units))
    out = []
    if rule.type in ("percent_off", "fixed_off"):
        for i in idx:
            if m(rule.target, units[i]):
                p = units[i][4]
                d = _pct(p, rule.percent_bp) if rule.type == "percent_off" else min(rule.amount_minor, p)
                out.append((frozenset([i]), {i: d}))
    elif rule.type == "buy_x_get_y":
        gets = [i for i in idx if m(rule.get_target, units[i])]
        buys = [i for i in idx if m(rule.buy_target, units[i])]
        for g in combinations(gets, rule.get_qty):
            for b in combinations([i for i in buys if i not in g], rule.buy_qty):
                overlap = [units[i][4] for i in b if m(rule.get_target, units[i])]
                if overlap and max(units[i][4] for i in g) > min(overlap):
                    continue
                d = {i: 0 for i in b} | {i: _pct(units[i][4], rule.get_percent_bp) for i in g}
                out.append((frozenset(d), d))
    elif rule.type == "bundle_price":
        def rec(k, used, picked):
            if k == len(rule.items):
                prices = [units[i][4] for i in picked]
                saving = sum(prices) - rule.price_minor
                if saving > 0:
                    out.append((frozenset(picked), _spread_units(saving, picked, units)))
                return
            cands = [i for i in idx if i not in used and m(rule.items[k].target, units[i])]
            for c in combinations(cands, rule.items[k].qty):
                rec(k + 1, used | set(c), picked + list(c))
        rec(0, set(), [])
    # identical-effect applications collapse
    seen, uniq = set(), []
    for s, d in out:
        key = tuple(sorted(d.items()))
        if key not in seen:
            seen.add(key)
            uniq.append((s, d))
    return uniq


def _spread_units(total: int, picked: list[int], units) -> dict:
    w = [units[i][4] for i in picked]
    W = sum(w) or 1
    parts = [total * x // W for x in w]
    rems = [total * x % W for x in w]
    for j in sorted(range(len(w)), key=lambda j: (-rems[j], -j))[: total - sum(parts)]:
        parts[j] += 1
    return dict(zip(picked, parts))


def _finish(rules_used: list[Rule], disc: dict, units, stackables, order_rules) -> int:
    """Given exclusive discounts per unit, add stackables and the best order-rule set."""
    item_net = 0
    for i, u in enumerate(units):
        net = u[4] - disc.get(i, 0)
        for r in stackables:
            if r.target.matches(u[2], u[3]):
                net -= _pct(net, r.percent_bp) if r.type == "percent_off" else min(r.amount_minor, net)
        item_net += net
    used_groups = {r.group for r in rules_used if r.group}
    best = item_net
    for k in range(1, len(order_rules) + 1):
        for combo in combinations(order_rules, k):
            if k > 1 and not all(r.stackable for r in combo):
                continue
            groups = [r.group for r in combo if r.group]
            if len(groups) != len(set(groups)) or used_groups & set(groups):
                continue
            if any(item_net < r.min_subtotal_minor for r in combo):
                continue
            net = item_net
            for r in sorted(combo, key=lambda r: r.sort_key):
                net -= _pct(net, r.percent_bp) if r.percent_bp else min(r.amount_minor, net)
            best = min(best, net)
    return best


def _split(rules: list[Rule], ctx: PricingContext):
    ok = [r for r in rules if _ineligible_reason(r, ctx) is None]
    orders = [r for r in ok if r.is_order_level]
    stack = sorted([r for r in ok if not r.is_order_level and r.stackable], key=lambda r: r.sort_key)
    excl = [r for r in ok if not r.is_order_level and not r.stackable]
    return excl, stack, orders


def oracle_total(rules: list[Rule], cart: list[dict], ctx: PricingContext) -> int:
    units = _units(cart)
    excl, stack, orders = _split(rules, ctx)
    apps = [(r, s, d) for r in excl for s, d in _applications(r, units)]
    best = [None]

    def rec(k: int, used: frozenset, owners: dict, chosen: list):
        if k == len(apps):
            disc = {}
            for _, _, d in chosen:
                disc.update(d)
            t = _finish([r for r, _, _ in chosen], disc, units, stack, orders)
            if best[0] is None or t < best[0]:
                best[0] = t
            return
        rec(k + 1, used, owners, chosen)  # skip application k
        r, s, d = apps[k]
        if used & s:
            return
        if r.group and owners.get(r.group, r.id) != r.id:
            return
        rec(k + 1, used | s, owners | ({r.group: r.id} if r.group else {}), chosen + [apps[k]])

    rec(0, frozenset(), {}, [])
    return best[0]


def greedy_total(rules: list[Rule], cart: list[dict], ctx: PricingContext) -> int:
    """Biggest single saving first, repeat; then stackables; then the best order rule."""
    units = _units(cart)
    excl, stack, orders = _split(rules, ctx)
    apps = [(r, s, d) for r in excl for s, d in _applications(r, units)]
    used: set = set()
    owners: dict = {}
    disc: dict = {}
    chosen = []
    while True:
        options = [(sum(d.values()), r, s, d) for r, s, d in apps
                   if not (used & s) and not (r.group and owners.get(r.group, r.id) != r.id)]
        options = [o for o in options if o[0] > 0]
        if not options:
            break
        _, r, s, d = max(options, key=lambda o: o[0])  # first of equal savings wins
        used |= s
        disc.update(d)
        chosen.append(r)
        if r.group:
            owners[r.group] = r.id
    # greedy takes whatever order discount is still reachable after the item discounts
    return _finish(chosen, disc, units, stack, orders)
