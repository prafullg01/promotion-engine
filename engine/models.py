"""Core data models for the pricing engine"""
from typing import Optional, Literal
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class CartLine:
    """A line in the shopping cart"""
    line_id: str
    sku: str
    category: str
    quantity: int
    price_minor: int  # Price per unit in minor units


@dataclass
class CustomerContext:
    """Customer information for promotion eligibility"""
    customer_id: Optional[str]
    channel: str  # "app" or "till"
    branch: Optional[str]
    visit_count_this_month: int = 0


@dataclass(frozen=True)
class RuleConditions:
    """Conditions for rule applicability"""
    channels: Optional[tuple[str, ...]] = None
    branches: Optional[tuple[str, ...]] = None
    nth_visit_in_month: Optional[int] = None
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None


@dataclass(frozen=True)
class RuleLimits:
    """Usage limits for a rule"""
    once_per_customer_days: Optional[int] = None


@dataclass(frozen=True)
class RuleTarget:
    """What items the rule applies to"""
    sku: Optional[str] = None
    category: Optional[str] = None
    skus: Optional[tuple[str, ...]] = None
    categories: Optional[tuple[str, ...]] = None


@dataclass(frozen=True)
class BuyXGetYSpec:
    """Buy X get Y specification"""
    buy_target: Optional[RuleTarget] = None
    buy_quantity: int = 1
    get_target: Optional[RuleTarget] = None
    get_quantity: int = 1


@dataclass(frozen=True)
class BundleSpec:
    """Bundle pricing specification"""
    items: tuple[tuple[str, int], ...] = ()  # tuple of (sku, quantity)


@dataclass(frozen=True, eq=True)
class Rule:
    """Promotion rule - immutable and hashable"""
    id: str
    type: Literal["percent_off", "fixed_off", "buy_x_get_y", "bundle_price", "order_threshold"]
    priority: int
    group: Optional[str]
    stackable: bool
    
    # Type-specific fields
    target: Optional[RuleTarget] = None
    percent_bp: Optional[int] = None
    fixed_minor: Optional[int] = None
    buy_x_get_y: Optional[BuyXGetYSpec] = None
    bundle: Optional[BundleSpec] = None
    min_spend_minor: Optional[int] = None
    
    conditions: RuleConditions = field(default_factory=RuleConditions)
    limits: RuleLimits = field(default_factory=RuleLimits)


@dataclass
class UnitAllocation:
    """Allocation of a cart unit to a promotion"""
    line_id: str
    unit_index: int
    rule_id: str
    saving_minor: int


@dataclass
class RejectedRule:
    """A rule that was considered but rejected"""
    rule_id: str
    reason: str


@dataclass
class PricingResult:
    """Result of pricing a cart"""
    total_minor: int
    gross_minor: int
    discount_minor: int
    applied_rules: list[UnitAllocation]
    rejected_rules: list[RejectedRule]
    line_discounts: dict[str, int]  # line_id -> total discount
    unit_nets: dict[tuple[str, int], int]  # (line_id, unit_index) -> net price
    ruleset_version: int
    trace: dict
    result_hash: str


@dataclass
class CompiledRuleSet:
    """Compiled and indexed rule set for fast evaluation"""
    version: int
    rules: list[Rule]
    rules_by_id: dict[str, Rule]
    rules_by_sku: dict[str, list[Rule]]
    rules_by_category: dict[str, list[Rule]]
    global_rules: list[Rule]
    exclusivity_groups: dict[str, list[Rule]]
