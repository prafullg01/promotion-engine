"""Compile a rule set into an immutable, indexed object kept in memory per version.

Pricing never reads rules from the database: a replica compiles a version once and
caches it forever (published versions are immutable). The inverted index maps each
SKU and category to the rules that could touch it, so a 30-line cart against 500
rules only evaluates the handful that mention its SKUs/categories.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .rules import Rule, Target


def _keys(rule: Rule) -> list[Target]:
    if rule.type in ("percent_off", "fixed_off"):
        return [rule.target]
    if rule.type == "buy_x_get_y":
        # Only the buy side needs indexing: no buy units, no pattern.
        return [rule.buy_target]
    if rule.type == "bundle_price":
        # Every item is required, so indexing on the first item is a sound filter.
        return [rule.items[0].target]
    return []  # order-level rules apply to every cart


@dataclass(frozen=True)
class CompiledRuleSet:
    version: int
    rules: tuple[Rule, ...]
    by_id: dict[str, Rule]
    by_sku: dict[str, tuple[Rule, ...]]
    by_category: dict[str, tuple[Rule, ...]]
    always: tuple[Rule, ...]  # order-level rules and item rules with an empty target

    def candidates(self, skus: Iterable[str], categories: Iterable[str]) -> list[Rule]:
        """Rules that could apply to a cart with these SKUs/categories, canonical order."""
        found: dict[str, Rule] = {r.id: r for r in self.always}
        for s in skus:
            for r in self.by_sku.get(s, ()):
                found[r.id] = r
        for c in categories:
            for r in self.by_category.get(c, ()):
                found[r.id] = r
        return sorted(found.values(), key=lambda r: r.sort_key)


def compile_ruleset(version: int, rules: list[Rule]) -> CompiledRuleSet:
    by_sku: dict[str, list[Rule]] = {}
    by_cat: dict[str, list[Rule]] = {}
    always: list[Rule] = []
    for r in sorted(rules, key=lambda r: r.sort_key):
        targets = _keys(r)
        if not targets or any(t.matches_all for t in targets):
            always.append(r)
            continue
        for t in targets:
            for s in t.skus:
                by_sku.setdefault(s, []).append(r)
            for c in t.categories:
                by_cat.setdefault(c, []).append(r)
    return CompiledRuleSet(
        version=version,
        rules=tuple(sorted(rules, key=lambda r: r.sort_key)),
        by_id={r.id: r for r in rules},
        by_sku={k: tuple(v) for k, v in by_sku.items()},
        by_category={k: tuple(v) for k, v in by_cat.items()},
        always=tuple(always),
    )
