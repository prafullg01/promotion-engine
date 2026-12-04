#!/usr/bin/env python3
"""Run the golden pack through the engine, the brute-force oracle and the greedy baseline.

    python -m harness.golden            # prints a table, exits 1 on any mismatch
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.compiler import compile_ruleset
from engine.patterns import Line
from engine.pricer import PricingContext, PricingResult, price_cart
from engine.rules import parse_ruleset
from harness.oracle import greedy_total, oracle_total

GOLDEN = Path(__file__).with_name("golden") / "carts.json"
AS_OF = datetime(2026, 8, 3, 12, 0, tzinfo=timezone.utc)
ORACLE_MAX_UNITS = 10


def load() -> list[dict]:
    return json.loads(GOLDEN.read_text())


def context(case: dict) -> PricingContext:
    cx = dict(case.get("context", {}))
    cx["claimed_rule_ids"] = frozenset(cx.get("claimed_rule_ids", []))
    return PricingContext(as_of=AS_OF, **cx)


def lines(case: dict) -> list[Line]:
    return [Line(**l) for l in case["cart"]]


def run_engine(case: dict) -> PricingResult:
    return price_cart(compile_ruleset(1, parse_ruleset(case["rules"])), lines(case), context(case))


def check(case: dict) -> list[str]:
    """Return a list of problems with this case (empty = pass)."""
    problems = []
    rules = parse_ruleset(case["rules"])
    ctx = context(case)
    res = run_engine(case)
    exp = case["expected_total_minor"]
    if res.total_minor != exp:
        problems.append(f"engine total {res.total_minor} != {exp}")
    if sum(l["qty"] for l in case["cart"]) <= ORACLE_MAX_UNITS:
        o = oracle_total(rules, case["cart"], ctx)
        if o != exp:
            problems.append(f"oracle total {o} != {exp} (golden value suspect)")
    g = greedy_total(rules, case["cart"], ctx)
    if (g != exp) != case["greedy_wrong"]:
        problems.append(f"greedy total {g}: greedy_wrong flag is stale")
    if "expected_applied" in case and sorted(res.applied_rule_ids) != sorted(case["expected_applied"]):
        problems.append(f"applied {list(res.applied_rule_ids)} != {case['expected_applied']}")
    if "expected_line_discounts" in case:
        got = {l.line_id: l.discount_minor for l in res.lines}
        if got != case["expected_line_discounts"]:
            problems.append(f"line discounts {got} != {case['expected_line_discounts']}")
    return problems


def main() -> int:
    cases = load()
    failed = 0
    greedy_wrong = 0
    for case in cases:
        rules = parse_ruleset(case["rules"])
        g = greedy_total(rules, case["cart"], context(case))
        greedy_wrong += g != case["expected_total_minor"]
        problems = check(case)
        failed += bool(problems)
        mark = "FAIL" if problems else "ok  "
        print(f"{mark} {case['name']:<34} expected {case['expected_total_minor']:>6}  greedy {g:>6}"
              + ("".join(f"\n       - {p}" for p in problems)))
    print(f"\n{len(cases) - failed}/{len(cases)} golden carts correct; "
          f"greedy baseline wrong on {greedy_wrong}/{len(cases)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
