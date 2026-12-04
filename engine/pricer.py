"""Price a cart. Pure function: no database, no clock, no randomness.

Everything that varies between calls (time, customer state, rules already claimed)
is passed in through PricingContext. That is what makes /quotes/{id}/replay exact:
the quote stores the context, and replaying it under the same rule-set version runs
the same function on the same input.

Stacking model (see DESIGN.md):
  1. Non-stackable item rules (percent/fixed off, buy X get Y, bundle) consume units;
     each unit is used by at most one of them. The packing search chooses which.
  2. Stackable item rules (percent/fixed off) then apply to every matching unit, on
     the unit's net after step 1, in (priority desc, id asc) order.
  3. Order-level rules (spend thresholds) apply to the subtotal after steps 1-2.
     The threshold is tested on that subtotal. A non-stackable order rule cannot
     combine with other order rules; stackable ones compound in canonical order.
  An exclusivity group allows at most one of its rules per quote, across all levels.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from itertools import combinations
from typing import Optional

from .compiler import CompiledRuleSet
from .money import percent_of, spread
from .patterns import Line, PatternBuilder, Stacker
from .rules import Rule
from .search import PackingSearch

ENGINE_VERSION = "2.0.0"
DEFAULT_NODE_BUDGET = 5_000
MAX_ORDER_SUBSETS = 64


@dataclass(frozen=True)
class PricingContext:
    as_of: datetime
    customer_id: Optional[str] = None
    channel: str = "app"
    branch: Optional[str] = None
    visit_number: int = 1                       # this is the customer's Nth visit this month
    claimed_rule_ids: frozenset[str] = frozenset()  # once-per-N-days rules already used
    excluded: dict[str, str] = field(default_factory=dict)  # rule id -> reason (e.g. lost claim race)


@dataclass(frozen=True)
class LineResult:
    line_id: str
    qty: int
    unit_price_minor: int
    gross_minor: int
    discount_minor: int
    net_minor: int
    unit_net_minor: tuple[int, ...]


@dataclass(frozen=True)
class PricingResult:
    version: int
    gross_minor: int
    discount_minor: int
    total_minor: int
    lines: tuple[LineResult, ...]
    applied_rule_ids: tuple[str, ...]
    trace: dict
    result_hash: str

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "gross_minor": self.gross_minor,
            "discount_minor": self.discount_minor,
            "total_minor": self.total_minor,
            "lines": [l.__dict__ | {"unit_net_minor": list(l.unit_net_minor)} for l in self.lines],
            "applied_rule_ids": list(self.applied_rule_ids),
            "trace": self.trace,
            "result_hash": self.result_hash,
        }


def _validate_lines(lines: list[Line]) -> None:
    if not lines:
        raise ValueError("cart is empty")
    seen = set()
    for l in lines:
        if l.line_id in seen:
            raise ValueError(f"duplicate line_id {l.line_id}")
        seen.add(l.line_id)
        if l.qty < 1 or l.price_minor < 0:
            raise ValueError(f"line {l.line_id}: qty must be >= 1 and price >= 0")


def _ineligible_reason(r: Rule, ctx: PricingContext) -> Optional[str]:
    if r.id in ctx.excluded:
        return ctx.excluded[r.id]
    c = r.conditions
    if c.channels and ctx.channel not in c.channels:
        return "condition_failed:channel"
    if c.branches and ctx.branch not in c.branches:
        return "condition_failed:branch"
    if c.valid_from and ctx.as_of < c.valid_from:
        return "inactive:not_started"
    if c.valid_to and ctx.as_of >= c.valid_to:
        return "inactive:expired"
    if c.nth_visit is not None and ctx.visit_number != c.nth_visit:
        return f"condition_failed:nth_visit (visit {ctx.visit_number}, needs {c.nth_visit})"
    if r.once_per_days is not None:
        if ctx.customer_id is None:
            return "customer_limit:requires_customer_id"
        if r.id in ctx.claimed_rule_ids:
            return f"customer_limit:once_per_{r.once_per_days}_days"
    return None


def _order_subsets(order_rules: list[Rule]) -> list[tuple[Rule, ...]]:
    """Feasible combinations of order-level rules: none; any single non-stackable; or a
    group-respecting set of stackables. Bounded by MAX_ORDER_SUBSETS."""
    out: list[tuple[Rule, ...]] = [()]
    out += [(r,) for r in order_rules if not r.stackable]
    stack = [r for r in order_rules if r.stackable]
    for k in range(1, len(stack) + 1):
        for combo in combinations(stack, k):
            groups = [r.group for r in combo if r.group]
            if len(groups) == len(set(groups)):
                out.append(combo)
            if len(out) >= MAX_ORDER_SUBSETS:
                return out
    return out


def _order_discounts(subset: tuple[Rule, ...], net: int) -> list[tuple[Rule, int]]:
    out = []
    for r in sorted(subset, key=lambda r: r.sort_key):
        s = percent_of(net, r.percent_bp) if r.percent_bp else min(r.amount_minor, net)
        out.append((r, s))
        net -= s
    return out


def price_cart(
    compiled: CompiledRuleSet,
    lines: list[Line],
    ctx: PricingContext,
    node_budget: int = DEFAULT_NODE_BUDGET,
) -> PricingResult:
    _validate_lines(lines)
    gross = sum(l.qty * l.price_minor for l in lines)

    # 1. Candidate selection through the index, then eligibility.
    candidates = compiled.candidates({l.sku for l in lines}, {l.category for l in lines})
    rejected: dict[str, str] = {}
    eligible: list[Rule] = []
    for r in candidates:
        reason = _ineligible_reason(r, ctx)
        if reason:
            rejected[r.id] = reason
        else:
            eligible.append(r)
    order_rules = [r for r in eligible if r.is_order_level]
    stackables = [r for r in eligible if not r.is_order_level and r.stackable]
    exclusives = [r for r in eligible if not r.is_order_level and not r.stackable]

    # 2. Patterns for exclusive item rules, priced with stackables on top.
    stacker = Stacker(lines, stackables)
    builder = PatternBuilder(lines, stacker)
    patterns_by_rule = {r.id: builder.build(r) for r in exclusives}
    all_patterns = [p for ps in patterns_by_rule.values() for p in ps]
    search = PackingSearch([l.qty for l in lines], all_patterns)
    base_net = gross - sum(builder.base[i] * l.qty for i, l in enumerate(lines))

    # 3. Outer loop over order-rule combinations; one capped packing per distinct
    #    (threshold, blocked groups). Minimising the item-level net subject to
    #    net >= threshold is optimal because order discounts never grow as net shrinks
    #    faster than net itself (percent: (1-p)*net, fixed: net - a).
    #    The unconstrained optimum is solved first. If it already fits a subset's cap
    #    and uses none of its blocked groups, it is optimal for that subset too (it is
    #    the best of a superset of solutions), so most subsets need no extra search.
    nodes_left = node_budget
    exhaustive = not builder.truncated
    free = search.solve(None, frozenset(), nodes_left)
    nodes_left -= free.nodes
    exhaustive = exhaustive and free.exhaustive
    solved: dict[tuple, object] = {(None, frozenset()): free}
    best = None
    for subset in _order_subsets(order_rules):
        threshold = max((r.min_subtotal_minor for r in subset), default=0)
        if threshold > base_net:
            continue
        cap = base_net - threshold if threshold > 0 else None
        blocked = frozenset(r.group for r in subset if r.group)
        key = (cap, blocked)
        if key not in solved:
            if (cap is None or free.saving <= cap) and not free.uses_group(blocked):
                solved[key] = free
            else:
                # Same argument one level down: the cheap uncapped solve for this
                # blocked set is optimal under the cap whenever it already fits.
                if (None, blocked) not in solved:
                    packing = search.solve(None, blocked, max(nodes_left, 1))
                    nodes_left -= packing.nodes
                    exhaustive = exhaustive and packing.exhaustive
                    solved[(None, blocked)] = packing
                packing = solved[(None, blocked)]
                if cap is not None and packing.saving > cap:
                    packing = search.solve(cap, blocked, max(nodes_left, 1))
                    nodes_left -= packing.nodes
                    exhaustive = exhaustive and packing.exhaustive
                solved[key] = packing
        packing = solved[key]
        item_net = base_net - packing.saving
        order_disc = _order_discounts(subset, item_net)
        total = item_net - sum(s for _, s in order_disc)
        tie = tuple(sorted(list(packing.tie_key) + [r.sort_key for r, s in order_disc if s > 0]))
        if best is None or (total, tie) < (best[0], best[1]):
            best = (total, tie, packing, [(r, s) for r, s in order_disc if s > 0])
    if best is None:  # unreachable: the empty subset is always feasible
        raise AssertionError("no feasible order-rule subset")
    total, _, packing, order_disc = best

    # 4. Allocate to concrete units, deterministically.
    unit_disc: list[list[int]] = [[0] * l.qty for l in lines]
    unit_rule_labels: dict[str, list[str]] = {}
    unit_rule_saving: dict[str, int] = {}
    next_unit = [0] * len(lines)
    for p in sorted(packing.patterns, key=lambda p: (p.rule.sort_key, p.counts, p.units)):
        for i, d in p.units:
            u = next_unit[i]
            next_unit[i] += 1
            unit_disc[i][u] = d
            unit_rule_labels.setdefault(p.rule.id, []).append(f"{lines[i].line_id}#{u + 1}")
            unit_rule_saving[p.rule.id] = unit_rule_saving.get(p.rule.id, 0) + d
    unit_net: list[list[int]] = []
    for i, l in enumerate(lines):
        nets = []
        for u in range(l.qty):
            net = l.price_minor - unit_disc[i][u]
            for rid, s in stacker.savings(i, net):
                unit_rule_labels.setdefault(rid, []).append(f"{l.line_id}#{u + 1}")
                unit_rule_saving[rid] = unit_rule_saving.get(rid, 0) + s
                net -= s
            nets.append(net)
        unit_net.append(nets)
    if sum(map(sum, unit_net)) != base_net - packing.saving:
        raise AssertionError("allocation does not match search result")

    order_trace = []
    for r, s in order_disc:
        line_nets = [sum(n) for n in unit_net]
        per_line = spread(s, line_nets)
        for i, part in enumerate(per_line):
            for u, piece in enumerate(spread(part, unit_net[i])):
                unit_net[i][u] -= piece
        order_trace.append({
            "rule": r.id, "level": "order", "saving": s,
            "lines": {lines[i].line_id: part for i, part in enumerate(per_line) if part},
        })

    line_results = tuple(
        LineResult(
            line_id=l.line_id, qty=l.qty, unit_price_minor=l.price_minor,
            gross_minor=l.qty * l.price_minor,
            discount_minor=l.qty * l.price_minor - sum(unit_net[i]),
            net_minor=sum(unit_net[i]), unit_net_minor=tuple(unit_net[i]),
        )
        for i, l in enumerate(lines)
    )
    if sum(lr.net_minor for lr in line_results) != total:
        raise AssertionError("line nets do not sum to total")

    # 5. Trace: applied with units and savings; every other candidate with a reason.
    applied_ids = set(unit_rule_saving) | {r.id for r, _ in order_disc}
    owners = {compiled.by_id[rid].group: rid for rid in applied_ids if compiled.by_id[rid].group}
    item_net_final = base_net - packing.saving
    for r in eligible:
        if r.id in applied_ids:
            continue
        if r.group and r.group in owners:
            rejected[r.id] = f"exclusive_with:{owners[r.group]}"
        elif r.is_order_level and r.min_subtotal_minor > item_net_final:
            rejected[r.id] = f"threshold_not_met:{item_net_final}<{r.min_subtotal_minor}"
        elif not r.is_order_level and (r.stackable or not patterns_by_rule.get(r.id)):
            rejected[r.id] = "no_qualifying_items"
        else:
            rejected[r.id] = "worse_total"
    applied = [
        {"rule": rid, "units": unit_rule_labels[rid], "saving": unit_rule_saving[rid]}
        for rid in unit_rule_saving
    ] + order_trace
    applied.sort(key=lambda a: compiled.by_id[a["rule"]].sort_key)
    trace = {
        "version": compiled.version,
        "applied": applied,
        "rejected": [{"rule": rid, "reason": rejected[rid]}
                     for rid in sorted(rejected, key=lambda x: compiled.by_id[x].sort_key)],
        "search": {"patterns": len(all_patterns), "nodes": node_budget - nodes_left,
                   "exhaustive": exhaustive,
                   # 0 when proven optimal; otherwise a proven ceiling on how much more
                   # item-level saving any packing could have found.
                   "max_missed_saving": packing.upper_bound - packing.saving},
    }
    body = {"total_minor": total, "lines": [lr.__dict__ for lr in line_results], "trace": trace}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=list).encode()).hexdigest()
    return PricingResult(
        version=compiled.version,
        gross_minor=gross,
        discount_minor=gross - total,
        total_minor=total,
        lines=line_results,
        applied_rule_ids=tuple(a["rule"] for a in applied),
        trace=trace,
        result_hash=digest,
    )
