"""Branch-and-bound search for optimal promotion combination"""
from typing import Optional
from dataclasses import dataclass
from .models import Rule, CompiledRuleSet, CartLine
from .money import apply_percent_bp
import hashlib


@dataclass
class SearchState:
    """State during B&B search"""
    group_choices: dict[str, Optional[str]]  # group -> chosen rule_id or None
    bundle_counts: dict[str, int]  # bundle rule_id -> count
    total_minor: int
    units_consumed: set[tuple[str, int]]  # (line_id, unit_index)
    applied_rules: list[tuple[str, list[tuple[str, int]], int]]  # (rule_id, units, saving)


class PricingSearch:
    """Branch-and-bound search for best promotion combination"""
    
    def __init__(self, 
                 compiled: CompiledRuleSet,
                 cart_lines: list[CartLine],
                 candidates: list[Rule],
                 node_budget: int = 10000):
        self.compiled = compiled
        self.cart_lines = cart_lines
        self.candidates = candidates
        self.node_budget = node_budget
        self.nodes_explored = 0
        self.exhaustive = True
        
        # Build unit pool
        self.units = []  # list of (line_id, unit_index, sku, category, price_minor)
        for line in cart_lines:
            for i in range(line.quantity):
                self.units.append((line.line_id, i, line.sku, line.category, line.price_minor))
        
        self.gross_total = sum(u[4] for u in self.units)
        
        # Separate candidates by type
        self.non_stackable_groups = {}
        self.stackable_rules = []
        self.non_stackable_no_group = []  # Non-stackable but no group
        
        for rule in candidates:
            if not rule.stackable:
                if rule.group:
                    if rule.group not in self.non_stackable_groups:
                        self.non_stackable_groups[rule.group] = []
                    self.non_stackable_groups[rule.group].append(rule)
                else:
                    # Non-stackable but no group - treat each as its own group
                    self.non_stackable_no_group.append(rule)
            elif rule.stackable:
                self.stackable_rules.append(rule)
        
        self.best_state: Optional[SearchState] = None
        self.best_total = self.gross_total
    
    def search(self) -> SearchState:
        """Run branch-and-bound search"""
        # Seed with greedy solution
        greedy = self._greedy_solution()
        self.best_state = greedy
        self.best_total = greedy.total_minor
        
        # Branch on exclusivity groups
        group_names = sorted(self.non_stackable_groups.keys())
        
        # Add non-stackable no-group rules as individual "groups"
        for rule in self.non_stackable_no_group:
            group_names.append(f"_nogr_{rule.id}")
        
        initial_state = SearchState(
            group_choices={},
            bundle_counts={},
            total_minor=self.gross_total,
            units_consumed=set(),
            applied_rules=[]
        )
        
        self._branch(initial_state, group_names, 0)
        
        return self.best_state
    
    def _greedy_solution(self) -> SearchState:
        """Greedy solution as initial incumbent"""
        state = SearchState(
            group_choices={},
            bundle_counts={},
            total_minor=self.gross_total,
            units_consumed=set(),
            applied_rules=[]
        )
        
        # For each group, pick the rule with max standalone saving
        for group, rules in self.non_stackable_groups.items():
            best_rule = None
            best_saving = 0
            
            for rule in rules:
                saving = self._estimate_rule_saving(rule, state.units_consumed)
                if saving > best_saving:
                    best_saving = saving
                    best_rule = rule
            
            if best_rule:
                state.group_choices[group] = best_rule.id
        
        # For no-group rules, greedily include if they have positive saving
        for rule in self.non_stackable_no_group:
            saving = self._estimate_rule_saving(rule, state.units_consumed)
            if saving > 0:
                state.group_choices[f"_nogr_{rule.id}"] = rule.id
        
        # Evaluate this combination
        state = self._evaluate_leaf(state)
        return state
    
    def _branch(self, state: SearchState, groups: list[str], group_idx: int):
        """Recursively branch on group choices"""
        self.nodes_explored += 1
        
        if self.nodes_explored > self.node_budget:
            self.exhaustive = False
            return
        
        if group_idx >= len(groups):
            # Leaf node - evaluate
            final_state = self._evaluate_leaf(state)
            if final_state.total_minor < self.best_total or \
               (final_state.total_minor == self.best_total and self._is_better_tie(final_state)):
                self.best_total = final_state.total_minor
                self.best_state = final_state
            return
        
        group = groups[group_idx]
        
        # Check if this is a real group or a no-group rule
        if group.startswith("_nogr_"):
            rule_id = group.replace("_nogr_", "")
            # Binary choice: use this rule or not
            choices = [None, rule_id]
        else:
            rules = self.non_stackable_groups[group]
            # Branch: try each rule in this group, plus None
            choices = [None] + [r.id for r in rules]
        
        for choice in choices:
            new_state = SearchState(
                group_choices={**state.group_choices, group: choice},
                bundle_counts=state.bundle_counts.copy(),
                total_minor=state.total_minor,
                units_consumed=state.units_consumed.copy(),
                applied_rules=state.applied_rules.copy()
            )
            
            # Prune: compute optimistic bound
            bound = self._compute_bound(new_state, groups, group_idx + 1)
            if bound >= self.best_total:
                continue  # Prune this branch
            
            self._branch(new_state, groups, group_idx + 1)
    
    def _compute_bound(self, state: SearchState, groups: list[str], next_idx: int) -> int:
        """Compute optimistic lower bound (admissible heuristic)"""
        # Current total minus maximum possible savings from undecided groups
        max_additional_saving = 0
        
        for i in range(next_idx, len(groups)):
            group = groups[i]
            group_max = 0
            
            if group.startswith("_nogr_"):
                # No-group rule
                rule_id = group.replace("_nogr_", "")
                rule = self.compiled.rules_by_id.get(rule_id)
                if rule:
                    saving = self._estimate_rule_saving(rule, state.units_consumed)
                    group_max = saving
            else:
                # Regular group
                for rule in self.non_stackable_groups.get(group, []):
                    saving = self._estimate_rule_saving(rule, state.units_consumed)
                    group_max = max(group_max, saving)
            
            max_additional_saving += group_max
        
        return state.total_minor - max_additional_saving
    
    def _estimate_rule_saving(self, rule: Rule, consumed: set) -> int:
        """Estimate maximum saving from a rule (optimistic)"""
        if rule.type == "percent_off":
            available_value = sum(
                u[4] for u in self.units 
                if (u[0], u[1]) not in consumed and self._matches_target(u, rule.target)
            )
            return apply_percent_bp(available_value, rule.percent_bp or 0)
        
        elif rule.type == "fixed_off":
            available_units = [
                u for u in self.units 
                if (u[0], u[1]) not in consumed and self._matches_target(u, rule.target)
            ]
            return sum(min(rule.fixed_minor or 0, u[4]) for u in available_units)
        
        elif rule.type == "buy_x_get_y" and rule.buy_x_get_y:
            # Estimate saving for buy_x_get_y
            buy_units = [
                u for u in self.units
                if (u[0], u[1]) not in consumed and self._matches_target(u, rule.buy_x_get_y.buy_target)
            ]
            get_units = [
                u for u in self.units
                if (u[0], u[1]) not in consumed and self._matches_target(u, rule.buy_x_get_y.get_target)
            ]
            
            buy_qty = rule.buy_x_get_y.buy_quantity
            get_qty = rule.buy_x_get_y.get_quantity
            times = min(len(buy_units) // buy_qty, len(get_units) // get_qty) if get_qty > 0 else 0
            
            if times > 0:
                # Estimate saving as the value of the cheapest get units
                get_units_sorted = sorted(get_units[:get_qty * times], key=lambda u: u[4])
                return sum(u[4] for u in get_units_sorted[:get_qty * times])
            
            return 0
        
        # For other rules, return 0 (conservative)
        return 0
    
    def _evaluate_leaf(self, state: SearchState) -> SearchState:
        """Evaluate a complete assignment of groups"""
        # Apply chosen group rules to units
        consumed = set()
        applied = []
        
        # Apply non-stackable rules
        for group, rule_id in sorted(state.group_choices.items()):
            if not rule_id:
                continue
                
            rule = self.compiled.rules_by_id.get(rule_id)
            if not rule:
                continue
                
            units_used, saving = self._apply_rule(rule, consumed)
            if units_used:
                consumed.update(units_used)
                applied.append((rule_id, list(units_used), saving))
        
        # Apply per-unit stackable rules to remaining units
        for unit in self.units:
            if (unit[0], unit[1]) in consumed:
                continue
            
            best_saving = 0
            best_rule = None
            
            for rule in self.stackable_rules:
                if rule.type in ["percent_off", "fixed_off"]:
                    if self._matches_target(unit, rule.target):
                        if rule.type == "percent_off":
                            saving = apply_percent_bp(unit[4], rule.percent_bp or 0)
                        else:
                            saving = min(rule.fixed_minor or 0, unit[4])
                        
                        if saving > best_saving:
                            best_saving = saving
                            best_rule = rule
            
            if best_rule:
                consumed.add((unit[0], unit[1]))
                applied.append((best_rule.id, [(unit[0], unit[1])], best_saving))
        
        total_saving = sum(a[2] for a in applied)
        final_total = self.gross_total - total_saving
        
        return SearchState(
            group_choices=state.group_choices,
            bundle_counts=state.bundle_counts,
            total_minor=final_total,
            units_consumed=consumed,
            applied_rules=applied
        )
    
    def _apply_rule(self, rule: Rule, consumed: set) -> tuple[list, int]:
        """Apply a rule and return (units_used, saving)"""
        units_used = []
        saving = 0
        
        if rule.type == "percent_off":
            for unit in self.units:
                if (unit[0], unit[1]) not in consumed and self._matches_target(unit, rule.target):
                    unit_saving = apply_percent_bp(unit[4], rule.percent_bp or 0)
                    units_used.append((unit[0], unit[1]))
                    saving += unit_saving
        
        elif rule.type == "fixed_off":
            for unit in self.units:
                if (unit[0], unit[1]) not in consumed and self._matches_target(unit, rule.target):
                    unit_saving = min(rule.fixed_minor or 0, unit[4])
                    units_used.append((unit[0], unit[1]))
                    saving += unit_saving
        
        elif rule.type == "buy_x_get_y":
            if not rule.buy_x_get_y:
                return units_used, saving
            
            # Find units matching buy target
            buy_units = [
                u for u in self.units
                if (u[0], u[1]) not in consumed and self._matches_target(u, rule.buy_x_get_y.buy_target)
            ]
            
            # Find units matching get target
            get_units = [
                u for u in self.units
                if (u[0], u[1]) not in consumed and self._matches_target(u, rule.buy_x_get_y.get_target)
            ]
            
            buy_qty = rule.buy_x_get_y.buy_quantity
            get_qty = rule.buy_x_get_y.get_quantity
            
            # How many times can we apply this?
            times = min(len(buy_units) // buy_qty, len(get_units) // get_qty) if get_qty > 0 else 0
            
            if times > 0:
                # Use buy units
                for i in range(buy_qty * times):
                    units_used.append((buy_units[i][0], buy_units[i][1]))
                
                # Get cheapest get units free
                get_units_sorted = sorted(get_units[:get_qty * times], key=lambda u: u[4])
                for unit in get_units_sorted[:get_qty * times]:
                    units_used.append((unit[0], unit[1]))
                    saving += unit[4]  # Full price saving
        
        elif rule.type == "bundle_price":
            if not rule.bundle or not rule.bundle.items:
                return units_used, saving
            
            # Check if we have all required items
            bundle_items = dict(rule.bundle.items)
            available_by_sku = {}
            
            for unit in self.units:
                if (unit[0], unit[1]) not in consumed:
                    sku = unit[2]
                    if sku not in available_by_sku:
                        available_by_sku[sku] = []
                    available_by_sku[sku].append(unit)
            
            # Can we form the bundle?
            can_apply = all(
                sku in available_by_sku and len(available_by_sku[sku]) >= qty
                for sku, qty in bundle_items.items()
            )
            
            if can_apply and rule.fixed_minor:
                # Calculate normal price
                normal_price = 0
                for sku, qty in bundle_items.items():
                    for i in range(qty):
                        unit = available_by_sku[sku][i]
                        units_used.append((unit[0], unit[1]))
                        normal_price += unit[4]
                
                # Saving is difference
                bundle_price = rule.fixed_minor
                if normal_price > bundle_price:
                    saving = normal_price - bundle_price
        
        elif rule.type == "order_threshold":
            # Order-level rules handled separately in evaluate_leaf
            pass
        
        return units_used, saving
    
    def _matches_target(self, unit: tuple, target) -> bool:
        """Check if unit matches rule target"""
        if not target:
            return True
        
        line_id, unit_idx, sku, category, price = unit
        
        if target.sku and sku == target.sku:
            return True
        if target.skus and sku in target.skus:
            return True
        if target.category and category == target.category:
            return True
        if target.categories and category in target.categories:
            return True
        
        return False
    
    def _is_better_tie(self, state: SearchState) -> bool:
        """Tie-breaker: lexicographically smaller applied rule list"""
        if not self.best_state:
            return True
        
        # Compare (-priority, rule_id) tuples
        current_keys = sorted([
            (-self.compiled.rules_by_id[r[0]].priority, r[0])
            for r in state.applied_rules
        ])
        best_keys = sorted([
            (-self.compiled.rules_by_id[r[0]].priority, r[0])
            for r in self.best_state.applied_rules
        ])
        
        return current_keys < best_keys
