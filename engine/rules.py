"""Rule model: JSON <-> immutable dataclasses, plus validation.

A rule set is data, never code: marketing publishes JSON, the engine compiles it.

Rule JSON (all money in minor units, all percentages in basis points, 10000 = 100%):

  {"id": "Y", "type": "percent_off", "target": {"categories": ["shirt"]}, "percent_bp": 4000}
  {"id": "F", "type": "fixed_off",   "target": {"skus": ["cap-1"]}, "amount_minor": 200}
  {"id": "X", "type": "buy_x_get_y",
       "buy": {"target": {"categories": ["shirt"]}, "qty": 2},
       "get": {"target": {"categories": ["cap"]},   "qty": 1, "percent_bp": 10000}}
  {"id": "B", "type": "bundle_price",
       "items": [{"target": {"skus": ["burger"]}, "qty": 1}, {"target": {"skus": ["fries"]}, "qty": 1}],
       "price_minor": 800}
  {"id": "T", "type": "order_threshold", "min_subtotal_minor": 5000, "amount_minor": 500}

Common optional fields:
  priority (int, default 0)      higher wins ties
  group (str)                    exclusivity group: at most one rule of a group applies per quote
  stackable (bool, default false) see DESIGN.md "Stacking model"
  conditions: {channels, branches, nth_visit, valid_from, valid_to}
  limits:     {once_per_days}    e.g. 30 -> once per customer per 30 days

An omitted or empty target matches every item.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

ITEM_TYPES = ("percent_off", "fixed_off", "buy_x_get_y", "bundle_price")
ORDER_TYPES = ("order_threshold",)
RULE_TYPES = ITEM_TYPES + ORDER_TYPES


class RuleError(ValueError):
    """Raised for an invalid rule definition."""


@dataclass(frozen=True)
class Target:
    skus: frozenset[str] = frozenset()
    categories: frozenset[str] = frozenset()

    @property
    def matches_all(self) -> bool:
        return not self.skus and not self.categories

    def matches(self, sku: str, category: str) -> bool:
        return self.matches_all or sku in self.skus or category in self.categories


@dataclass(frozen=True)
class BundleItem:
    target: Target
    qty: int


@dataclass(frozen=True)
class Conditions:
    channels: frozenset[str] = frozenset()
    branches: frozenset[str] = frozenset()
    nth_visit: Optional[int] = None
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None


@dataclass(frozen=True)
class Rule:
    id: str
    type: str
    priority: int = 0
    group: Optional[str] = None
    stackable: bool = False
    # percent_off / fixed_off
    target: Target = Target()
    percent_bp: int = 0
    amount_minor: int = 0
    # buy_x_get_y
    buy_target: Target = Target()
    buy_qty: int = 0
    get_target: Target = Target()
    get_qty: int = 0
    get_percent_bp: int = 10000
    # bundle_price
    items: tuple[BundleItem, ...] = ()
    price_minor: int = 0
    # order_threshold
    min_subtotal_minor: int = 0
    # applicability
    conditions: Conditions = Conditions()
    once_per_days: Optional[int] = None

    @property
    def is_order_level(self) -> bool:
        return self.type in ORDER_TYPES

    @property
    def sort_key(self) -> tuple[int, str]:
        """Canonical order: higher priority first, then lower id."""
        return (-self.priority, self.id)


# --------------------------------------------------------------------------- parsing

def _int(d: dict, key: str, default: int = 0) -> int:
    v = d.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int):
        raise RuleError(f"{key} must be an integer, got {v!r}")
    return v


def _strs(v: Any, key: str) -> frozenset[str]:
    if v is None:
        return frozenset()
    if isinstance(v, str):
        return frozenset([v])
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise RuleError(f"{key} must be a list of strings")
    return frozenset(v)


def parse_target(d: Optional[dict]) -> Target:
    if not d:
        return Target()
    if not isinstance(d, dict):
        raise RuleError("target must be an object")
    skus = _strs(d.get("skus"), "skus") | _strs(d.get("sku"), "sku")
    cats = _strs(d.get("categories"), "categories") | _strs(d.get("category"), "category")
    return Target(skus=skus, categories=cats)


def _parse_dt(v: Optional[str]) -> Optional[datetime]:
    if v is None:
        return None
    try:
        dt = datetime.fromisoformat(v)
    except (TypeError, ValueError) as exc:
        raise RuleError(f"bad datetime {v!r}") from exc
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_rule(d: dict) -> Rule:
    if not isinstance(d, dict):
        raise RuleError("rule must be an object")
    rid = d.get("id")
    if not isinstance(rid, str) or not rid:
        raise RuleError("rule id must be a non-empty string")
    rtype = d.get("type")
    if rtype not in RULE_TYPES:
        raise RuleError(f"{rid}: unknown type {rtype!r}")
    try:
        cond = d.get("conditions") or {}
        limits = d.get("limits") or {}
        buy = d.get("buy") or {}
        get = d.get("get") or {}
        group = d.get("group")
        if group is not None and not isinstance(group, str):
            raise RuleError("group must be a string")
        stackable = d.get("stackable", False)
        if not isinstance(stackable, bool):
            raise RuleError("stackable must be a boolean")
        nth = cond.get("nth_visit")
        once = limits.get("once_per_days")
        rule = Rule(
            id=rid,
            type=rtype,
            priority=_int(d, "priority"),
            group=group,
            stackable=stackable,
            target=parse_target(d.get("target")),
            percent_bp=_int(d, "percent_bp"),
            amount_minor=_int(d, "amount_minor"),
            buy_target=parse_target(buy.get("target")),
            buy_qty=_int(buy, "qty"),
            get_target=parse_target(get.get("target")),
            get_qty=_int(get, "qty"),
            get_percent_bp=_int(get, "percent_bp", 10000),
            items=tuple(BundleItem(parse_target(i.get("target")), _int(i, "qty", 1))
                        for i in (d.get("items") or [])),
            price_minor=_int(d, "price_minor"),
            min_subtotal_minor=_int(d, "min_subtotal_minor"),
            conditions=Conditions(
                channels=_strs(cond.get("channels"), "channels"),
                branches=_strs(cond.get("branches"), "branches"),
                nth_visit=_int(cond, "nth_visit") if nth is not None else None,
                valid_from=_parse_dt(cond.get("valid_from")),
                valid_to=_parse_dt(cond.get("valid_to")),
            ),
            once_per_days=_int(limits, "once_per_days") if once is not None else None,
        )
    except RuleError as exc:
        raise RuleError(f"{rid}: {exc}") from None
    errors = validate_rule(rule)
    if errors:
        raise RuleError("; ".join(errors))
    return rule


def validate_rule(r: Rule) -> list[str]:
    e: list[str] = []
    pct_ok = 0 < r.percent_bp <= 10000
    if r.type == "percent_off" and not pct_ok:
        e.append(f"{r.id}: percent_bp must be in 1..10000")
    if r.type == "fixed_off" and r.amount_minor <= 0:
        e.append(f"{r.id}: amount_minor must be positive")
    if r.type == "buy_x_get_y":
        if r.buy_qty < 1 or r.get_qty < 1:
            e.append(f"{r.id}: buy.qty and get.qty must be >= 1")
        if not 0 < r.get_percent_bp <= 10000:
            e.append(f"{r.id}: get.percent_bp must be in 1..10000")
    if r.type == "bundle_price":
        if not r.items or any(i.qty < 1 for i in r.items):
            e.append(f"{r.id}: bundle needs items with qty >= 1")
        if r.price_minor < 0:
            e.append(f"{r.id}: price_minor must be >= 0")
    if r.type == "order_threshold":
        if r.min_subtotal_minor < 0:
            e.append(f"{r.id}: min_subtotal_minor must be >= 0")
        if (r.percent_bp > 0) == (r.amount_minor > 0):
            e.append(f"{r.id}: give exactly one of percent_bp or amount_minor")
        if r.percent_bp and not pct_ok:
            e.append(f"{r.id}: percent_bp must be in 1..10000")
    if r.stackable and r.group and not r.is_order_level:
        # A stackable item promotion combines with everything by definition; letting it
        # also sit in an exclusivity group would make "stackable" mean two things.
        e.append(f"{r.id}: a stackable item-level rule cannot belong to an exclusivity group")
    if r.stackable and r.type in ("buy_x_get_y", "bundle_price"):
        e.append(f"{r.id}: {r.type} consumes units and cannot be stackable")
    if r.conditions.nth_visit is not None and r.conditions.nth_visit < 1:
        e.append(f"{r.id}: nth_visit must be >= 1")
    if r.once_per_days is not None and r.once_per_days < 1:
        e.append(f"{r.id}: once_per_days must be >= 1")
    return e


def parse_ruleset(rules_json: list[dict]) -> list[Rule]:
    """Parse and validate a whole rule set; raises RuleError listing every problem."""
    if not isinstance(rules_json, list):
        raise RuleError("rules must be a list")
    rules, errors, seen = [], [], set()
    for d in rules_json:
        try:
            r = parse_rule(d)
        except RuleError as exc:
            errors.append(str(exc))
            continue
        if r.id in seen:
            errors.append(f"duplicate rule id {r.id}")
        seen.add(r.id)
        rules.append(r)
    if errors:
        raise RuleError("; ".join(errors))
    return rules
