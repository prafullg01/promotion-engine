"""Compile and index rules for fast evaluation"""
from typing import Optional
from collections import defaultdict
from .models import Rule, CompiledRuleSet, RuleTarget


def compile_ruleset(version: int, rules: list[Rule]) -> CompiledRuleSet:
    """
    Compile and index rules for fast lookup.
    Rules are indexed by SKU, category, and stored globally.
    """
    rules_by_id = {r.id: r for r in rules}
    rules_by_sku = defaultdict(list)
    rules_by_category = defaultdict(list)
    global_rules = []
    exclusivity_groups = defaultdict(list)
    
    for rule in rules:
        # Index by exclusivity group
        if rule.group:
            exclusivity_groups[rule.group].append(rule)
        
        # Index by target
        if rule.type in ["percent_off", "fixed_off"]:
            if rule.target:
                if rule.target.sku:
                    rules_by_sku[rule.target.sku].append(rule)
                elif rule.target.skus:
                    for sku in rule.target.skus:
                        rules_by_sku[sku].append(rule)
                elif rule.target.category:
                    rules_by_category[rule.target.category].append(rule)
                elif rule.target.categories:
                    for cat in rule.target.categories:
                        rules_by_category[cat].append(rule)
                else:
                    global_rules.append(rule)
            else:
                global_rules.append(rule)
        
        elif rule.type == "buy_x_get_y":
            # Index by buy target
            if rule.buy_x_get_y and rule.buy_x_get_y.buy_target:
                target = rule.buy_x_get_y.buy_target
                if target.sku:
                    rules_by_sku[target.sku].append(rule)
                elif target.category:
                    rules_by_category[target.category].append(rule)
                else:
                    global_rules.append(rule)
            else:
                global_rules.append(rule)
        
        elif rule.type == "bundle_price":
            # Bundle rules need to check all SKUs
            if rule.bundle:
                for sku in rule.bundle.items.keys():
                    rules_by_sku[sku].append(rule)
            else:
                global_rules.append(rule)
        
        elif rule.type == "order_threshold":
            global_rules.append(rule)
    
    return CompiledRuleSet(
        version=version,
        rules=rules,
        rules_by_id=rules_by_id,
        rules_by_sku=dict(rules_by_sku),
        rules_by_category=dict(rules_by_category),
        global_rules=global_rules,
        exclusivity_groups=dict(exclusivity_groups)
    )


def select_candidate_rules(
    compiled: CompiledRuleSet,
    cart_lines: list,
    skus: set[str],
    categories: set[str]
) -> list[Rule]:
    """
    Select candidate rules that might apply to this cart.
    Uses indexes to narrow down from 500 rules to ~10-30.
    """
    candidates = set()
    
    # Add global rules
    candidates.update(compiled.global_rules)
    
    # Add rules matching SKUs
    for sku in skus:
        if sku in compiled.rules_by_sku:
            candidates.update(compiled.rules_by_sku[sku])
    
    # Add rules matching categories
    for category in categories:
        if category in compiled.rules_by_category:
            candidates.update(compiled.rules_by_category[category])
    
    # Sort by (priority desc, id asc) for determinism
    return sorted(candidates, key=lambda r: (-r.priority, r.id))
