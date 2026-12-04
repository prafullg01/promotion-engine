"""Parse rule JSON to Rule objects"""
from datetime import datetime
from typing import Optional
from .models import (
    Rule, RuleTarget, RuleConditions, RuleLimits,
    BuyXGetYSpec, BundleSpec
)


def parse_datetime(dt_str: Optional[str]) -> Optional[datetime]:
    """Parse ISO datetime string"""
    if not dt_str:
        return None
    return datetime.fromisoformat(dt_str)


def parse_target(target_dict: Optional[dict]) -> Optional[RuleTarget]:
    """Parse rule target from dict"""
    if not target_dict:
        return None
    
    skus = target_dict.get('skus')
    categories = target_dict.get('categories')
    
    return RuleTarget(
        sku=target_dict.get('sku'),
        category=target_dict.get('category'),
        skus=tuple(skus) if skus else None,
        categories=tuple(categories) if categories else None
    )


def parse_conditions(cond_dict: Optional[dict]) -> RuleConditions:
    """Parse rule conditions from dict"""
    if not cond_dict:
        return RuleConditions()
    
    channels = cond_dict.get('channels')
    branches = cond_dict.get('branches')
    
    return RuleConditions(
        channels=tuple(channels) if channels else None,
        branches=tuple(branches) if branches else None,
        nth_visit_in_month=cond_dict.get('nth_visit_in_month'),
        valid_from=parse_datetime(cond_dict.get('valid_from')),
        valid_to=parse_datetime(cond_dict.get('valid_to'))
    )


def parse_limits(limits_dict: Optional[dict]) -> RuleLimits:
    """Parse rule limits from dict"""
    if not limits_dict:
        return RuleLimits()
    
    return RuleLimits(
        once_per_customer_days=limits_dict.get('once_per_customer_days')
    )


def parse_buy_x_get_y(spec_dict: Optional[dict]) -> Optional[BuyXGetYSpec]:
    """Parse buy X get Y specification"""
    if not spec_dict:
        return None
    
    return BuyXGetYSpec(
        buy_target=parse_target(spec_dict.get('buy_target')),
        buy_quantity=spec_dict.get('buy_quantity', 1),
        get_target=parse_target(spec_dict.get('get_target')),
        get_quantity=spec_dict.get('get_quantity', 1)
    )


def parse_bundle(bundle_dict: Optional[dict]) -> Optional[BundleSpec]:
    """Parse bundle specification"""
    if not bundle_dict:
        return None
    
    items = bundle_dict.get('items', {})
    # Convert dict to tuple of tuples for immutability
    items_tuple = tuple(items.items()) if items else ()
    
    return BundleSpec(items=items_tuple)


def parse_rule(rule_dict: dict) -> Rule:
    """Parse a single rule from JSON dict to Rule object"""
    rule_type = rule_dict['type']
    
    # Validate type
    valid_types = ['percent_off', 'fixed_off', 'buy_x_get_y', 'bundle_price', 'order_threshold']
    if rule_type not in valid_types:
        raise ValueError(f"Invalid rule type: {rule_type}")
    
    return Rule(
        id=rule_dict['id'],
        type=rule_type,
        priority=rule_dict.get('priority', 10),
        group=rule_dict.get('group'),
        stackable=rule_dict.get('stackable', True),
        
        # Type-specific fields
        target=parse_target(rule_dict.get('target')),
        percent_bp=rule_dict.get('percent_bp'),
        fixed_minor=rule_dict.get('fixed_minor'),
        buy_x_get_y=parse_buy_x_get_y(rule_dict.get('buy_x_get_y')),
        bundle=parse_bundle(rule_dict.get('bundle')),
        min_spend_minor=rule_dict.get('min_spend_minor'),
        
        conditions=parse_conditions(rule_dict.get('conditions')),
        limits=parse_limits(rule_dict.get('limits'))
    )


def parse_rules(rules_json: list[dict]) -> list[Rule]:
    """Parse list of rule dicts to Rule objects"""
    return [parse_rule(r) for r in rules_json]


def validate_rule(rule: Rule) -> list[str]:
    """Validate a rule and return list of errors"""
    errors = []
    
    # Type-specific validation
    if rule.type == 'percent_off':
        if not rule.percent_bp or rule.percent_bp < 0 or rule.percent_bp > 10000:
            errors.append(f"{rule.id}: percent_bp must be between 0 and 10000")
    
    elif rule.type == 'fixed_off':
        if not rule.fixed_minor or rule.fixed_minor < 0:
            errors.append(f"{rule.id}: fixed_minor must be positive")
    
    elif rule.type == 'buy_x_get_y':
        if not rule.buy_x_get_y:
            errors.append(f"{rule.id}: buy_x_get_y spec required")
        elif rule.buy_x_get_y.buy_quantity < 1 or rule.buy_x_get_y.get_quantity < 1:
            errors.append(f"{rule.id}: buy/get quantities must be positive")
    
    elif rule.type == 'bundle_price':
        if not rule.bundle or not rule.bundle.items:
            errors.append(f"{rule.id}: bundle spec with items required")
    
    elif rule.type == 'order_threshold':
        if not rule.min_spend_minor or rule.min_spend_minor < 0:
            errors.append(f"{rule.id}: min_spend_minor required and must be positive")
    
    return errors


def validate_ruleset(rules: list[Rule]) -> list[str]:
    """Validate entire ruleset and return all errors"""
    all_errors = []
    
    # Validate each rule
    for rule in rules:
        all_errors.extend(validate_rule(rule))
    
    # Check for duplicate IDs
    ids = [r.id for r in rules]
    duplicates = [id for id in ids if ids.count(id) > 1]
    if duplicates:
        all_errors.append(f"Duplicate rule IDs: {set(duplicates)}")
    
    return all_errors
