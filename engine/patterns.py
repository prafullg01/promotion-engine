"""Turn eligible item-level rules into "patterns": one concrete application of a rule.

A pattern says "take n units from line i (and m from line j ...), they get these
discounts". Non-stackable patterns consume their units; the search then picks a set
of patterns that never uses a unit twice (weighted set packing).

Units of one cart line are interchangeable (same SKU, same price), so patterns are
expressed as counts per line, not per unit. That collapses the symmetric choices
("which of the 3 identical shirts?") the search would otherwise branch on.

Stackable item rules never consume units. They are applied on top of whatever the
unit's net is after its non-stackable promotion (Stacker). A pattern's `delta` is the
total extra saving it brings *including* the stackable rules' change on its units,
so the search optimises the true item-level total.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Optional

from .money import percent_of, spread
from .rules import Rule

# Search-space bounds (documented in DESIGN.md). Enumeration order puts the most
# valuable combinations first, so a truncated list keeps the best candidates.
MAX_PATTERNS_PER_RULE = 120
MAX_ENUM_STEPS_PER_RULE = 5000


@dataclass(frozen=True)
class Line:
    line_id: str
    sku: str
    category: str
    qty: int
    price_minor: int


@dataclass(frozen=True)
class Pattern:
    rule: Rule
    counts: tuple[tuple[int, int], ...]      # (line index, units taken), sorted by line index
    units: tuple[tuple[int, int], ...]       # (line index, non-stackable discount) per unit
    delta: int                               # extra item-level saving vs. leaving the units alone

    @property
    def size(self) -> int:
        return len(self.units)


class Stacker:
    """Applies stackable item rules, in canonical order, to one unit's running net."""

    def __init__(self, lines: list[Line], stackables: list[Rule]):
        self._per_line = [
            [r for r in stackables if r.target.matches(l.sku, l.category)] for l in lines
        ]
        self._cache: dict[tuple[int, int], tuple[tuple[str, int], ...]] = {}

    def savings(self, line_idx: int, net: int) -> tuple[tuple[str, int], ...]:
        key = (line_idx, net)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        out = []
        for r in self._per_line[line_idx]:
            s = percent_of(net, r.percent_bp) if r.type == "percent_off" else min(r.amount_minor, net)
            if s > 0:
                out.append((r.id, s))
                net -= s
        res = tuple(out)
        self._cache[key] = res
        return res

    def total(self, line_idx: int, net: int) -> int:
        return sum(s for _, s in self.savings(line_idx, net))


def _multisets(lines: list[int], k: int, caps: dict[int, int]) -> Iterator[tuple[int, ...]]:
    """All multisets of size k over `lines` (in the given order), respecting caps.
    Does not modify `caps`."""
    used: dict[int, int] = {}

    def rec(k: int, start: int) -> Iterator[tuple[int, ...]]:
        if k == 0:
            yield ()
            return
        for pos in range(start, len(lines)):
            i = lines[pos]
            if used.get(i, 0) >= caps.get(i, 0):
                continue
            used[i] = used.get(i, 0) + 1
            for rest in rec(k - 1, pos):
                yield (i,) + rest
            used[i] -= 1

    return rec(k, 0)


class PatternBuilder:
    def __init__(self, lines: list[Line], stacker: Stacker):
        self.lines = lines
        self.stacker = stacker
        self.base = [stacker.total(i, l.price_minor) for i, l in enumerate(lines)]
        self.truncated = False
        self._by_sku: dict[str, list[int]] = {}
        self._by_cat: dict[str, list[int]] = {}
        for i, l in enumerate(lines):
            self._by_sku.setdefault(l.sku, []).append(i)
            self._by_cat.setdefault(l.category, []).append(i)

    # -- helpers ---------------------------------------------------------------
    def _matching(self, target) -> list[int]:
        if target.matches_all:
            return list(range(len(self.lines)))
        found = {i for s in target.skus for i in self._by_sku.get(s, ())}
        found.update(i for c in target.categories for i in self._by_cat.get(c, ()))
        return sorted(found)

    def _make(self, rule: Rule, units: list[tuple[int, int]]) -> Optional[Pattern]:
        delta = 0
        for i, d in units:
            price = self.lines[i].price_minor
            delta += d + self.stacker.total(i, price - d) - self.base[i]
        if delta <= 0:
            return None  # never better than leaving these units unpromoted
        counts: dict[int, int] = {}
        for i, _ in units:
            counts[i] = counts.get(i, 0) + 1
        return Pattern(rule, tuple(sorted(counts.items())), tuple(units), delta)

    # -- per rule type ---------------------------------------------------------
    def build(self, rule: Rule) -> list[Pattern]:
        if rule.type in ("percent_off", "fixed_off"):
            out = []
            for i in self._matching(rule.target):
                price = self.lines[i].price_minor
                d = percent_of(price, rule.percent_bp) if rule.type == "percent_off" \
                    else min(rule.amount_minor, price)
                p = self._make(rule, [(i, d)])
                if p:
                    out.append(p)
            return out
        if rule.type == "buy_x_get_y":
            return self._buy_x_get_y(rule)
        if rule.type == "bundle_price":
            return self._bundle(rule)
        return []

    def _buy_x_get_y(self, rule: Rule) -> list[Pattern]:
        price = lambda i: self.lines[i].price_minor  # noqa: E731
        # Most valuable free units first; cheapest buy units first (they cost the least
        # to give up), so truncation drops only the least useful combinations.
        get_lines = sorted(self._matching(rule.get_target), key=lambda i: (-price(i), i))
        buy_lines = sorted(self._matching(rule.buy_target), key=lambda i: (price(i), i))
        if not get_lines or not buy_lines:
            return []
        caps = {i: l.qty for i, l in enumerate(self.lines)}
        out, steps = [], 0
        for get_ms in _multisets(get_lines, rule.get_qty, caps):
            for i in get_ms:
                caps[i] -= 1
            max_get = max(price(i) for i in get_ms)
            for buy_ms in _multisets(buy_lines, rule.buy_qty, caps):
                steps += 1
                if steps > MAX_ENUM_STEPS_PER_RULE or len(out) >= MAX_PATTERNS_PER_RULE:
                    self.truncated = True
                    break
                # "Cheapest free": a unit that could have been the free one may not be
                # a paid buy unit while a dearer unit goes free.
                overlap = [price(i) for i in buy_ms
                           if rule.get_target.matches(self.lines[i].sku, self.lines[i].category)]
                if overlap and max_get > min(overlap):
                    continue
                units = [(i, 0) for i in buy_ms] + \
                        [(i, percent_of(price(i), rule.get_percent_bp)) for i in get_ms]
                p = self._make(rule, units)
                if p:
                    out.append(p)
            for i in get_ms:
                caps[i] += 1
            if self.truncated:
                break
        return out

    def _bundle(self, rule: Rule) -> list[Pattern]:
        price = lambda i: self.lines[i].price_minor  # noqa: E731
        per_item = [sorted(self._matching(it.target), key=lambda i: (-price(i), i)) for it in rule.items]
        if any(not c for c in per_item):
            return []
        caps = {i: l.qty for i, l in enumerate(self.lines)}
        out: list[Pattern] = []
        steps = 0

        def rec(k: int, chosen: list[int]) -> bool:
            nonlocal steps
            if k == len(rule.items):
                steps += 1
                if steps > MAX_ENUM_STEPS_PER_RULE or len(out) >= MAX_PATTERNS_PER_RULE:
                    self.truncated = True
                    return False
                normal = sum(price(i) for i in chosen)
                saving = normal - rule.price_minor
                if saving > 0:
                    parts = spread(saving, [price(i) for i in chosen])
                    p = self._make(rule, list(zip(chosen, parts)))
                    if p:
                        out.append(p)
                return True
            for ms in _multisets(per_item[k], rule.items[k].qty, caps):
                for i in ms:
                    caps[i] -= 1
                ok = rec(k + 1, chosen + list(ms))
                for i in ms:
                    caps[i] += 1
                if not ok:
                    return False
            return True

        rec(0, [])
        return out
