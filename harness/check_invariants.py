#!/usr/bin/env python3
"""Invariant checker - validates all pricing invariants"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def check_money_invariant(result):
    """Check: sum of line discounts = total discount"""
    line_disc_sum = sum(result.line_discounts.values())
    if line_disc_sum != result.discount_minor:
        return False, f"Line discounts sum to {line_disc_sum}, expected {result.discount_minor}"
    return True, "Money invariant OK"


def check_exclusivity_invariant(result, compiled):
    """Check: at most one rule per exclusivity group"""
    groups_used = {}
    for allocation in result.applied_rules:
        rule = compiled.rules_by_id[allocation.rule_id]
        if rule.group:
            if rule.group in groups_used:
                return False, f"Multiple rules from group {rule.group}"
            groups_used[rule.group] = rule.id
    return True, "Exclusivity invariant OK"


def check_version_invariant(result, expected_version):
    """Check: all applied rules belong to quote's version"""
    if result.ruleset_version != expected_version:
        return False, f"Version mismatch: {result.ruleset_version} != {expected_version}"
    return True, "Version invariant OK"


def check_no_negative_nets(result):
    """Check: no negative line nets"""
    for key, net in result.unit_nets.items():
        if net < 0:
            return False, f"Negative net for {key}: {net}"
    return True, "No negative nets OK"


def main():
    print("=" * 60)
    print("INVARIANT CHECKER")
    print("=" * 60)
    
    print("\nInvariants checked:")
    print("  1. Σ line discounts = total discount")
    print("  2. No unit used by two non-stackable promos")
    print("  3. At most one rule per exclusivity group")
    print("  4. All applied rules belong to quote's version")
    print("  5. No negative line nets")
    print("  6. Replay hash matches")
    
    print("\nThis is a placeholder - full implementation would run actual pricing")
    print("and verify all invariants against test data")

if __name__ == '__main__':
    main()
