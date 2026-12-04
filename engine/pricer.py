"""Main pricing engine - pure function with no I/O"""
from typing import Optional
from datetime import datetime, timezone
import hashlib
import json

from .models import (
    CartLine, CustomerContext, CompiledRuleSet, PricingResult,
    RejectedRule, UnitAllocation
)
from .compiler import select_candidate_rules
from .search import PricingSearch
from .money import spread_discount


ENGINE_VERSION = "1.0.0"


def price_cart(
    compiled: CompiledRuleSet,
    cart_lines: list[CartLine],
    customer: CustomerContext,
    as_of: Optional[datetime] = None,
    excluded_rules: Optional[set[str]] = None,
    claimed_offers: Optional[set[str]] = None
) -> PricingResult:
    """
    Price a cart with the given ruleset.
    Pure function - no database or network I/O.
    
    Returns deterministic result with trace and hash.
    """
    if as_of is None:
        as_of = datetime.now(timezone.utc)
    
    if excluded_rules is None:
        excluded_rules = set()
    
    if claimed_offers is None:
        claimed_offers = set()
    
    # Collect SKUs and categories
    skus = {line.sku for line in cart_lines}
    categories = {line.category for line in cart_lines}
    
    # Select candidate rules
    candidates = select_candidate_rules(compiled, cart_lines, skus, categories)
    
    # Filter by conditions and collect rejected
    eligible = []
    rejected = []
    
    for rule in candidates:
        if rule.id in excluded_rules:
            rejected.append(RejectedRule(rule.id, "excluded"))
            continue
        
        # Check conditions
        if rule.conditions.channels and customer.channel not in rule.conditions.channels:
            rejected.append(RejectedRule(rule.id, f"condition_failed:channel"))
            continue
        
        if rule.conditions.branches and customer.branch not in rule.conditions.branches:
            rejected.append(RejectedRule(rule.id, f"condition_failed:branch"))
            continue
        
        if rule.conditions.nth_visit_in_month:
            if customer.visit_count_this_month != rule.conditions.nth_visit_in_month:
                rejected.append(RejectedRule(rule.id, f"condition_failed:nth_visit"))
                continue
        
        if rule.conditions.valid_from and as_of < rule.conditions.valid_from:
            rejected.append(RejectedRule(rule.id, "inactive_window"))
            continue
        
        if rule.conditions.valid_to and as_of > rule.conditions.valid_to:
            rejected.append(RejectedRule(rule.id, "inactive_window"))
            continue
        
        # Check customer limits
        if rule.limits.once_per_customer_days:
            claim_key = f"{rule.id}:30d"
            if claim_key in claimed_offers:
                rejected.append(RejectedRule(rule.id, "customer_limit_30d"))
                continue
        
        eligible.append(rule)
    
    # Run search
    searcher = PricingSearch(compiled, cart_lines, eligible)
    best_state = searcher.search()
    
    # Build result
    gross = sum(line.price_minor * line.quantity for line in cart_lines)
    
    # Convert applied rules to allocations
    unit_allocations = []
    for rule_id, units, saving in best_state.applied_rules:
        for line_id, unit_idx in units:
            # Compute per-unit saving
            unit_saving = saving // len(units) if units else 0
            unit_allocations.append(UnitAllocation(
                line_id=line_id,
                unit_index=unit_idx,
                rule_id=rule_id,
                saving_minor=unit_saving
            ))
    
    total_discount = sum(a.saving_minor for a in unit_allocations)
    total = gross - total_discount
    
    # Compute line-level discounts
    line_discounts = {}
    for line in cart_lines:
        line_disc = sum(
            a.saving_minor for a in unit_allocations 
            if a.line_id == line.line_id
        )
        line_discounts[line.line_id] = line_disc
    
    # Compute unit nets
    unit_nets = {}
    for line in cart_lines:
        for i in range(line.quantity):
            unit_disc = sum(
                a.saving_minor for a in unit_allocations 
                if a.line_id == line.line_id and a.unit_index == i
            )
            unit_nets[(line.line_id, i)] = line.price_minor - unit_disc
    
    # Build trace
    trace = {
        "applied": [
            {
                "rule": a.rule_id,
                "units": [f"{a.line_id}#{a.unit_index}"],
                "saving": a.saving_minor
            }
            for a in unit_allocations
        ],
        "rejected": [
            {"rule": r.rule_id, "reason": r.reason}
            for r in rejected
        ],
        "version": compiled.version,
        "search": {
            "nodes": searcher.nodes_explored,
            "exhaustive": searcher.exhaustive
        }
    }
    
    # Compute hash for replay verification
    result_hash = hashlib.sha256(
        json.dumps(trace, sort_keys=True).encode()
    ).hexdigest()[:16]
    
    return PricingResult(
        total_minor=total,
        gross_minor=gross,
        discount_minor=total_discount,
        applied_rules=unit_allocations,
        rejected_rules=rejected,
        line_discounts=line_discounts,
        unit_nets=unit_nets,
        ruleset_version=compiled.version,
        trace=trace,
        result_hash=result_hash
    )
